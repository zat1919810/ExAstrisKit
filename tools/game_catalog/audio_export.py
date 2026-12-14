"""Read the Android Wwise media inventory and decode selected tracks to PCM WAV."""

from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import Path, PurePosixPath
import struct
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from exports import slug
from model_export import Output, encoded
from story_binary import Reader


PREFIX = "assets/Audio/GeneratedSoundBanks/Android/"
INFO = PREFIX + "SoundbanksInfo.json"
VOICE_TABLE = "assets/Excel/externalvoiceTable.bytes"
VOICE_TABLE_XOR = bytes.fromhex("6f86f96b")
LANGUAGES = ("SFX", "Chinese", "Japanese")
MEDIA_KEYS = ("IncludedMemoryFiles", "ReferencedStreamedFiles")


def normalized(path):
    return path.replace("\\", "/")


def chunk_directory(raw, start):
    r = Reader(raw, start)
    while r.remaining():
        tag, size = r.get("4sI")
        offset = r.pos
        yield tag, offset, r.take(size)


def bank_directory(raw, bank_id):
    blocks = {}
    for tag, offset, content in chunk_directory(raw, 0):
        if tag in blocks:
            raise ValueError(f"duplicate BNK chunk {tag!r}")
        blocks[tag] = offset, content
    version, actual_id, language_id = Reader(blocks[b"BKHD"][1]).get("3I")
    if version != 140 or actual_id != bank_id:
        raise ValueError(f"unexpected BNK version or ID {version}/{actual_id}")
    media = {}
    if b"DIDX" in blocks:
        data_start, data = blocks[b"DATA"]
        for media_id, offset, size in struct.iter_unpack("<3I", blocks[b"DIDX"][1]):
            item = data[offset:offset + size]
            if media_id in media or len(item) != size or item[:4] != b"RIFF" or item[8:12] != b"WAVE":
                raise ValueError(f"invalid DIDX entry {media_id}")
            full_size = 8 + struct.unpack_from("<I", item, 4)[0]
            if size > full_size:
                raise ValueError(f"DIDX entry {media_id} exceeds RIFF length")
            media[media_id] = dict(offset=data_start + offset, bytes=size, full_bytes=full_size,
                                   storage="embedded" if size == full_size else "prefetch")
    events, actions, types = {}, {}, {}
    if b"HIRC" in blocks:
        r = Reader(blocks[b"HIRC"][1])
        for _ in range(r.count(9)):
            kind, size = r.get("BI")
            data = Reader(r.take(size))
            obj_id = data.get("I")[0]
            if obj_id in types:
                raise ValueError(f"duplicate HIRC ID {obj_id}")
            types[obj_id] = kind
            if kind == 4:
                count = data.get("B")[0]
                events[obj_id] = list(data.get(f"{count}I"))
                data.end()
            elif kind == 3:
                code, target = data.get("HI")
                actions[obj_id] = dict(id=obj_id, code=code, target=target,
                                       raw_hex=bytes(data.data[4:]).hex())
        r.end()
    return language_id, media, {
        event: [dict(actions[action], target_hirc_type=types.get(actions[action]["target"]))
                for action in sequence] for event, sequence in events.items()
    }


def external_voice_rows(apk):
    with apk.open(VOICE_TABLE) as stream:
        outer = Reader(stream.read())
    magic, size = outer.get("4sI")
    if magic != b"EVLC" or size != outer.remaining():
        raise ValueError("invalid ExternalVoice table header")
    raw = bytes(value ^ VOICE_TABLE_XOR[i % 4] for i, value in enumerate(outer.take(size)))
    r = Reader(raw)
    strings = []
    for _ in range(r.count()):
        length = r.get("H")[0]
        strings.append(bytes(r.take(length)).decode("utf-8"))
        r.align()
    previous_id = 0
    for _ in range(r.count(32)):
        row_id, speaker, name, _, event_hash, event, cn, jp = r.get("6I2f")
        if row_id <= previous_id or max(speaker, name, event) >= len(strings):
            raise ValueError(f"invalid ExternalVoice row ID {row_id}")
        previous_id = row_id
        yield row_id, dict(name=strings[name], speaker=strings[speaker], event=strings[event] if event else "",
                           table_event_hash=event_hash, duration=dict(Chinese=cn, Japanese=jp))
    r.end()


class SoundBanks:
    def __init__(self, apk):
        self.apk = apk
        self.members = {item.filename[len(PREFIX):].casefold(): item for item in apk.infolist()
                        if item.filename.startswith(PREFIX) and not item.is_dir()}
        info = json.loads(apk.read(INFO))["SoundBanksInfo"]
        if info["Platform"] != "Android" or int(info["SoundbankVersion"]) != 140:
            raise ValueError("expected Android SoundBanksInfo for Wwise bank version 140")
        self.media, self.banks, self.events = {}, {}, {}
        self.events_by_id = defaultdict(list)
        self.issues = []
        for path, item in sorted(self.members.items()):
            if path.endswith(".wem"):
                original = item.filename[len(PREFIX):]
                name = PurePosixPath(original).stem
                language = original.split("/", 1)[0]
                self.media[f"stream:{original}"] = dict(
                    storage="stream", member=item.filename, bytes=item.file_size, name=name,
                    id=int(name) if name.isdecimal() else None, language=language if language in LANGUAGES else "SFX")
        for record in info.get("StreamedFiles", []):
            if self.stream_key(record) is None:
                self.issues.append(dict(reason="streamed_media_missing", media=record))
        for bank in sorted(info["SoundBanks"], key=lambda b: b["Path"].casefold()):
            self.read_bank(bank)
        if {p for p in self.members if p.endswith(".bnk")} != {p.casefold() for p in self.banks}:
            raise ValueError("BNK inventory differs from SoundBanksInfo")
        self.link_posts()
        self.voices = {}
        if VOICE_TABLE in apk.namelist():
            self.link_external_voices()

    def stream_key(self, record):
        media_id = int(record["Id"])
        language = record["Language"]
        short_name = PurePosixPath(normalized(record["ShortName"])).stem
        directory = "" if language == "SFX" else language + "/"
        candidates = [f"{directory}{media_id}.wem", normalized(record["Path"])]
        if language in ("Chinese", "Japanese"):
            folder = "cn" if language == "Chinese" else "jp"
            candidates.extend((f"{directory}{folder}/{short_name}.wem", f"{directory}{short_name}.wem"))
        item = next((self.members[p.casefold()] for p in candidates if p.casefold() in self.members), None)
        if item is None:
            return None
        key = f"stream:{item.filename[len(PREFIX):]}"
        track = self.media[key]
        if track["language"] != language or track["id"] not in (None, media_id):
            raise ValueError(f"conflicting stream mapping for {key}")
        track.update(id=media_id, name=short_name)
        return key

    def read_bank(self, bank):
        path = normalized(bank["Path"])
        if path in self.banks:
            raise ValueError(f"duplicate SoundBanksInfo bank {path}")
        item = self.members[path.casefold()]
        bank_id, language = int(bank["Id"]), bank["Language"]
        language_id, directory, hirc = bank_directory(self.apk.read(item), bank_id)
        event_info = bank.get("IncludedEvents", [])
        event_ids = {int(event["Id"]) for event in event_info}
        if len(event_ids) != len(event_info) or event_ids != hirc.keys():
            raise ValueError(f"HIRC Event IDs differ from SoundBanksInfo for {path}")
        in_bank = {}
        for media_id, entry in directory.items():
            key = f"bank:{path}#{media_id}"
            self.media[key] = dict(entry, id=media_id, bank=path, language=language, member=item.filename,
                                   name=str(media_id))
            if entry["storage"] == "prefetch":
                root_wem = self.members.get(f"{media_id}.wem")
                stream = f"stream:{root_wem.filename[len(PREFIX):]}" if root_wem else None
                if stream and self.media[stream]["bytes"] == entry["full_bytes"]:
                    self.media[key]["full_stream"] = stream
                else:
                    self.issues.append(dict(reason="prefetch_stream_missing", bank=path, media_id=media_id))
            in_bank[media_id] = key
        record = dict(id=bank_id, name=bank["ShortName"], language=language, language_id=language_id,
                      member=item.filename, media=list(in_bank.values()), events=[])
        self.banks[path] = record
        for event in event_info:
            event_id = int(event["Id"])
            key = f"{path}#{event_id}"
            links = []
            for field in MEDIA_KEYS:
                for media in event.get(field, []):
                    media_id = int(media["Id"])
                    prefetch = None
                    if field == "IncludedMemoryFiles":
                        source = in_bank.get(media_id)
                        if source:
                            self.media[source].update(language=media["Language"],
                                                      name=PurePosixPath(normalized(media["ShortName"])).stem)
                            if self.media[source]["storage"] == "prefetch":
                                prefetch, source = source, self.media[source].get("full_stream")
                    else:
                        source = self.stream_key(media)
                        candidate = in_bank.get(media_id)
                        if candidate and self.media[candidate]["storage"] == "prefetch":
                            prefetch = candidate
                    if source is None:
                        self.issues.append(dict(reason="event_media_missing", event=key, field=field, media=media))
                    links.append(dict(field=field, id=media_id, language=media["Language"],
                                      media=source, prefetch=prefetch, short_name=media["ShortName"],
                                      generated_path=media["Path"]))
            self.events[key] = dict(id=event_id, name=event["Name"], bank=path, actions=hirc[event_id], media=links,
                                    metadata={k: v for k, v in event.items() if k not in MEDIA_KEYS})
            self.events_by_id[event_id].append(key)
            record["events"].append(key)

    def link_posts(self):
        for event in self.events.values():
            bank = event["bank"]
            language = self.banks[bank]["language"]
            posts = []
            for post in event["metadata"].get("ActionPostEvent", []):
                event_id = int(post["Id"])
                choices = self.events_by_id[event_id]
                local = [key for key in choices if self.events[key]["bank"] == bank]
                same_language = [key for key in choices if self.banks[self.events[key]["bank"]]["language"] == language]
                neutral = [key for key in choices if self.banks[self.events[key]["bank"]]["language"] == "SFX"]
                posts.append(dict(id=event_id, name=post["Name"], candidates=local or same_language or neutral))
            if posts:
                event["posted_events"] = posts

    def link_external_voices(self):
        events = defaultdict(list)
        for key, event in self.events.items():
            language = self.banks[event["bank"]]["language"]
            events[event["name"].casefold(), language].append(key)
        for row_id, row in external_voice_rows(self.apk):
            matches = []
            media = {}
            for language, directory in (("Chinese", "cn"), ("Japanese", "jp")):
                member = f"{language}/{directory}/{row['name']}.wem"
                item = self.members.get(member.casefold())
                source = f"stream:{item.filename[len(PREFIX):]}" if item else None
                media[language] = source
                name = row["event"].casefold()
                keys = events[name, language] or events[name, "SFX"]
                if source:
                    for key in keys:
                        self.events[key]["media"].append(dict(field="ExternalVoiceTable", id=None, language=language,
                                                              media=source, prefetch=None, voice_row=row_id))
                matches.extend(keys)
            self.voices[row_id] = dict(row, media=media, events=sorted(set(matches)))

    def select(self, args):
        bank_keys = {key for key, bank in self.banks.items() if not args.language or bank["language"] == args.language}
        if args.bank:
            query = normalized(args.bank).casefold()
            bank_keys = {key for key in bank_keys if query in (key.casefold(), self.banks[key]["name"].casefold(),
                                                              str(self.banks[key]["id"]))}
        event_keys = {key for bank in bank_keys for key in self.banks[bank]["events"]}
        if args.event:
            query = args.event.casefold()
            event_keys = {key for key in event_keys if query in (self.events[key]["name"].casefold(),
                                                               str(self.events[key]["id"]))}
        if args.media:
            query = normalized(args.media).casefold()
            media_keys = {key for key, track in self.media.items() if (not args.language or track["language"] == args.language)
                          and (query in (track["name"].casefold(), key.casefold(),
                                         track["member"][len(PREFIX):].casefold())
                               or (track["id"] is not None and query == str(track["id"])))}
            event_keys = {key for key in event_keys if any(link["media"] in media_keys or link["prefetch"] in media_keys
                                                          for link in self.events[key]["media"])}
            bank_keys = {self.events[key]["bank"] for key in event_keys} | {
                self.media[key]["bank"] for key in media_keys if "bank" in self.media[key]}
            found = media_keys
        elif args.event:
            found = event_keys
            media_keys, bank_keys = set(), set()
        elif args.bank:
            found = bank_keys
            media_keys = {key for bank in bank_keys for key in self.banks[bank]["media"]}
        else:
            media_keys = {key for key, track in self.media.items() if not args.language or track["language"] == args.language}
            found = bank_keys or media_keys
        if not found:
            raise ValueError("no matching Wwise bank, event or media")
        if not args.media:
            pending = deque(sorted(event_keys))
            while pending:
                key = pending.popleft()
                event = self.events[key]
                bank_keys.add(event["bank"])
                for link in event["media"]:
                    media_keys.update(v for v in (link["media"], link["prefetch"]) if v)
                for post in event.get("posted_events", []):
                    for target in post["candidates"]:
                        if target not in event_keys:
                            event_keys.add(target)
                            pending.append(target)
        media_keys.update(self.media[key]["full_stream"] for key in list(media_keys)
                          if "full_stream" in self.media[key])
        return sorted(bank_keys), sorted(event_keys), sorted(media_keys)


def wav_info(raw):
    magic, length, form = struct.unpack_from("<4sI4s", raw)
    if magic != b"RIFF" or form != b"WAVE" or length + 8 != len(raw):
        raise ValueError("decoder did not produce a complete WAV")
    r = Reader(raw, 12)
    fmt = data_bytes = None
    while r.remaining():
        tag, size = r.get("4sI")
        chunk = r.take(size)
        if size & 1:
            r.take(1)
        if tag == b"fmt ":
            fmt = struct.unpack_from("<2H2I2H", chunk)
            if fmt[0] == 0xfffe and bytes(chunk[24:40]) == bytes.fromhex("0100000000001000800000aa00389b71"):
                fmt = (1, *fmt[1:])
        elif tag == b"data":
            data_bytes = size
    if not fmt or fmt[0] != 1 or not data_bytes:
        raise ValueError("expected nonempty PCM WAV")
    _, channels, rate, byte_rate, stride, bits = fmt
    if not (channels and rate and bits and stride == channels * ((bits + 7) // 8)
            and byte_rate == rate * stride and data_bytes % stride == 0):
        raise ValueError("inconsistent PCM WAV format")
    return dict(channels=channels, sample_rate=rate, bits=bits, frames=data_bytes // stride)


def export_audio(source, work, args):
    if not 1 <= args.jobs <= 8:
        raise ValueError("audio --jobs must be between 1 and 8")
    tools_dir = Path(__file__).resolve().parents[1]
    decoder = args.decoder.resolve() if args.decoder else tools_dir / "vgmstream/dist/vgmstream-cli.exe"
    if not args.index_only and not decoder.is_file():
        raise ValueError("WAV decoding requires vgmstream-cli.exe; use --decoder or --index-only")
    (work / "game_catalog").mkdir(parents=True, exist_ok=True)
    output = Output(work, "audio")
    with ZipFile(source / "apk/base.apk") as apk:
        library = SoundBanks(apk)
        bank_keys, event_keys, media_keys = library.select(args)
        errors = []

        @lru_cache(maxsize=2)
        def read_bank(member):
            return apk.read(member)

        def convert(key):
            track = library.media[key]
            if track["storage"] == "prefetch":
                return key, None, None
            try:
                if track["storage"] == "embedded":
                    offset = track["offset"]
                    raw = read_bank(track["member"])[offset:offset + track["bytes"]]
                else:
                    raw = apk.read(track["member"])
                with TemporaryDirectory(dir=output.dir) as folder:
                    wem = Path(folder) / "source.wem"
                    wav = Path(folder) / "decoded.wav"
                    wem.write_bytes(raw)
                    result = subprocess.run([str(decoder), "-i", "-o", str(wav), str(wem)],
                                            capture_output=True, timeout=120,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if result.returncode or not wav.is_file():
                        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
                        raise ValueError(f"vgmstream exit {result.returncode}: {detail[:250]}")
                    pcm = wav.read_bytes()
                    info = wav_info(pcm)
                stem = f"{slug(track['language'])}_{slug(track['name'])[:42]}"
                return key, dict(info, **output.save(stem, "wav", pcm)), None
            except (OSError, ValueError, struct.error, subprocess.SubprocessError) as exc:
                return key, None, f"{type(exc).__name__}: {exc}"

        if not args.index_only:
            print(f"Selected: {len(media_keys)} media records. Decoding WAV...", flush=True)
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                for i, (key, wav, error) in enumerate(pool.map(convert, media_keys), 1):
                    if error:
                        errors.append(dict(media=key, error=error))
                    if wav:
                        library.media[key]["wav"] = wav
                    if i % 250 == 0:
                        print(f"Audio: {i}/{len(media_keys)}", flush=True)
        selected_banks, selected_events, selected_media = set(bank_keys), set(event_keys), set(media_keys)
        issues = [issue for issue in library.issues if args.all or issue.get("bank") in selected_banks
                  or issue.get("event") in selected_events]
        bank_records = {}
        for key in bank_keys:
            bank = library.banks[key]
            bank_records[key] = dict(bank, media=[k for k in bank["media"] if k in selected_media],
                                     events=[k for k in bank["events"] if k in selected_events])
        events = {}
        unmapped = []
        for key in event_keys:
            event = library.events[key]
            links = event["media"]
            if not links and any(action["code"] >> 8 == 4 for action in event["actions"]):
                unmapped.append(key)
            if args.media:
                links = [link for link in links
                         if link["media"] in selected_media or link["prefetch"] in selected_media]
            events[key] = dict(event, media=links)
        voice_rows = {row: voice for row, voice in library.voices.items()
                      if (args.all and not args.language) or selected_media.intersection(voice["media"].values())
                      or (not args.media and selected_events.intersection(voice["events"]))}
        report = dict(schema="ea.audio.v1", source="apk/base.apk", metadata=INFO, bank_version=140,
                      index_only=args.index_only, banks=bank_records, events=events,
                      media={k: library.media[k] for k in media_keys}, external_voice_source=VOICE_TABLE,
                      external_voice=voice_rows, play_events_without_media=unmapped, issues=issues, errors=errors)
        dest = output.dir / output.save("manifest", "json", encoded(report))["file"]
    num_wav = sum("wav" in track for track in report["media"].values())
    print(f"banks={len(bank_keys)}  events={len(event_keys)}  media={len(media_keys)}  wav={num_wav}  "
          f"issues={len(issues)}  errors={len(errors)}\n{dest}")
    if errors or issues:
        raise ValueError(f"incomplete audio export; see {dest}")
    return dest
