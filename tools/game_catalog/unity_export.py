"""Prepare Unity Editor import data from the original controllers and directors."""

from collections import Counter, defaultdict
from functools import lru_cache
import zlib

from asset_export import animation_fields, pointer_record, serialized_fields
from character_animation import TARGET_PATH, bake_track, sampling_times
from exports import slug
from library import Library
from model_export import Output, asset_objects, encoded
from rig_data import PTR, prefab
from story import Director, directors


def path_index(nodes):
    paths = {}
    matches = {}
    for node in nodes:
        parent = node['parent']
        if parent is None:
            path = ''
        else:
            path = '/'.join(filter(None, (paths[parent], node['name'])))
        paths[node['id']] = path
        key = zlib.crc32(path.encode('utf-8', 'surrogateescape'))
        matches[key] = None if key in matches else path
    return matches


def preview_candidates(source):
    if source['review_bindings']:
        return {}
    return {b['track_id']: b for b in source['bindings']
            if b['status'] == 'not_preloaded' and b['track_type'] == 'AnimationTrack'
            and b['kind'] == 'IsolatePrefabAnim' and not b['empty']
            and not (b['hook_type'] or b['hook_path'] or b['hook_parent'])}


class UnityExport:
    def __init__(self, lib, output):
        self.lib = lib
        self.output = output
        self.rigs = {}
        self.paths = {}
        self.attempts = {}
        self.masks = {}
        self.clip_data = lru_cache(maxsize=4)(self.read_clip)

    def object(self, ref, kind):
        bundle, pid = ref['bundle'], int(ref['id'])
        obj = self.lib.load(bundle).objects[pid]
        if obj.type.name != kind:
            raise ValueError(f'expected {kind}: {bundle}#{pid}')
        return obj

    def rig(self, bundle, obj, go, target=None):
        key = f'{bundle}#{go}'
        if key not in self.rigs:
            tree = prefab(self.lib, obj.assets_file, bundle, go, include_renderers=False, detach_root=True)
            nodes = [{k: n[k] for k in ('id', 'name', 'parent', 'active', 'local')} for n in tree['nodes']]
            self.paths[key] = path_index(nodes)
            self.rigs[key] = dict(name=tree['name'], bundle=bundle, id=str(go), target=target, nodes=nodes)
        return key

    def prefab_rig(self, target):
        candidates = list(asset_objects(self.lib, target, ('GameObject',)))
        if len(candidates) != 1:
            raise ValueError('--rig or Timeline prefab must identify one GameObject in the asset container')
        bundle, obj = candidates[0]
        return self.rig(bundle, obj, obj.path_id, target)

    def read_clip(self, bundle, pid):
        obj = self.object(dict(bundle=bundle, id=pid), 'AnimationClip')
        return animation_fields(obj, lambda f, p: (f, str(p)), {})

    def clip(self, ref, rig):
        key = (ref['bundle'], ref['id'], rig)
        if key in self.attempts:
            return self.attempts[key].get('file')
        report = self.attempts[key] = dict(clip=ref, rig=rig)
        if rig is None:
            report['status'] = 'unbound_track'
            return None
        try:
            clip = self.clip_data(*key[:2])
            bindings = [b for b in clip['bindings'] if b['kind'] in TARGET_PATH and not b['is_pptr']]
            paths = self.paths[rig]
            unresolved = sorted({b['path_hash'] for b in bindings if paths.get(b['path_hash']) is None})
            resolved = [b for b in bindings if paths.get(b['path_hash']) is not None]
            report.update(name=clip['name'], unresolved_paths=unresolved, events=len(clip['events']),
                          other_bindings=dict(Counter(f"{b['class_id']}:{b['custom_type']}"
                                                      for b in clip['bindings']
                                                      if b['kind'] not in TARGET_PATH or b['is_pptr'])),
                          inline_curves={k: len(v) for k, v in clip['inline_curves'].items()})
            if not resolved:
                report['status'] = 'no_resolved_transform_curves'
                return None
            grid = sampling_times(clip, resolved)
            channels = {}
            for b in resolved:
                target = paths[b['path_hash']], TARGET_PATH[b['kind']]
                if target in channels:
                    raise ValueError(f'duplicate Transform curve: {target}')
                channels[target] = bake_track(clip, b, *grid, unity_space=True)
            # Time tables are typically shared by hundreds of bone channels.
            tables = {}
            curves = []
            for (path, kind), (times, rows, interpolation) in channels.items():
                curves.append(dict(path=path, kind=kind, times=tables.setdefault(times, len(tables)),
                                   values=rows, step=interpolation == 'STEP'))
            data = dict(schema='ea.unity_clip.v1', source=ref, name=clip['name'],
                        sample_rate=clip['rate'], loop=clip['flags']['loop_time'],
                        start=clip['start'], stop=clip['stop'], time_tables=list(tables), curves=curves)
            stem = f"clip_{slug(clip['name'])[:25]}_{ref['id']}"
            file = self.output.save(stem, 'json', encoded(data))
        except (KeyError, ValueError, TypeError, AttributeError, OSError, OverflowError) as exc:
            report.update(status='error', error=f'{type(exc).__name__}: {exc}')
            return None
        report.update(status='partial' if unresolved else 'exported', channels=len(curves), file=file)
        return file

    def mask(self, ref):
        key = f"{ref['bundle']}#{ref['id']}"
        if key not in self.masks:
            self.masks[key] = self.object(ref, 'AvatarMask').read_typetree()
        return key

    def verify_preview_rig(self, rig, track, tracks, children, clips):
        """An explicit, non-preloaded prefab also needs matching animation paths."""
        required = set()
        pending = [track]
        while pending:
            tid = pending.pop()
            info = tracks[tid]['animation']
            refs = [info['infinite_clip']] + [c['data']['animation'] for c in clips[tid]
                                             if c['type'] == 'AnimationPlayableAsset']
            for ref in filter(None, refs):
                source = self.clip_data(ref['bundle'], ref['id'])
                required.update(b['path_hash'] for b in source['bindings']
                                if b['kind'] in TARGET_PATH and not b['is_pptr'])
            pending.extend(children[tid])
        paths = self.paths[rig]
        return any(required) and all(paths.get(h) is not None for h in required)

    def animator(self, target, rig_target):
        candidates = list(asset_objects(self.lib, target, ('AnimatorController',)))
        if len(candidates) != 1:
            raise ValueError('--controller must identify one AnimatorController in the asset container')
        bundle, obj = candidates[0]
        rig = self.prefab_rig(rig_target)
        fields = serialized_fields(obj.read_typetree(), lambda f, p: pointer_record(self.lib, bundle, obj.assets_file, f, p))
        clips = []
        for ptr in fields['m_AnimationClips']:
            file = None
            if ptr['status'] != 'null':
                if ptr.get('type') == 'AnimationClip':
                    ref = dict(bundle=ptr['bundle'], id=ptr['path_id'], name=ptr['name'])
                    file = self.clip(ref, rig)
                else:
                    self.attempts[(bundle, ptr['path_id'], ptr['file_id'])] = dict(
                        clip=ptr, rig=rig, status='unresolved_reference')
            clips.append(file)
        return dict(name=fields['m_Name'], source=dict(bundle=bundle, id=str(obj.path_id), target=target),
                    root_rig=rig, fields=fields, clips=clips)

    def timeline(self, source):
        tracks = {}
        clips = {}
        warnings = []
        bindings = {b['track_id']: b for b in source['bindings'] if b['status'] == 'compatible'}
        preview = preview_candidates(source)
        source_tracks = {t['id']: t for t in source['tracks']}
        children = defaultdict(list)
        for track in source['tracks']:
            if track.get('animation') is not None:
                children[track['parent']].append(track['id'])
        ordered = defaultdict(list)
        for clip in source['clips']:
            ordered[clip['track_id']].append(clip)
        for track in source['tracks']:
            tid = track['id']
            rig = instance = None
            placement = bindings.get(tid)
            validation = None
            bound = tracks.get(track['parent'])
            info = track.get('animation')
            try:
                if info is not None and bound and bound['rig'] is not None:
                    rig, instance = bound['rig'], bound['instance']
                elif info is not None:
                    targets = [t for t in track['static_targets'] if t]
                    if len(targets) == 1 and targets[0]['type'] == 'Animator':
                        ref = targets[0]
                        obj = self.object(ref, 'Animator')
                        f, go = PTR.unpack_from(obj.get_raw_data())
                        if f or not go:
                            raise ValueError('Animator has no local GameObject')
                        rig = self.rig(ref['bundle'], obj, go)
                        instance = f"static:{ref['bundle']}#{ref['id']}"
                    elif not targets and tid in bindings:
                        binding = bindings[tid]
                        rig = self.prefab_rig(binding['prefab'])
                        if binding['hook_parent'] or binding['hook_path']:
                            warnings.append(dict(track=tid, status='runtime_hook', binding=binding))
                        instance = 'prefab:' + tid
                    elif not targets and tid in preview:
                        candidate = preview[tid]
                        candidate_rig = self.prefab_rig(candidate['prefab'])
                        if self.verify_preview_rig(candidate_rig, tid, source_tracks, children, ordered):
                            rig, instance, placement = candidate_rig, 'prefab:' + tid, candidate
                            validation = 'matched_transform_paths'
                        else:
                            warnings.append(dict(track=tid, status='preview_rig_mismatch', binding=candidate))
            except (KeyError, ValueError, OSError, EOFError) as exc:
                warnings.append(dict(track=tid, status='unavailable_rig', error=str(exc)))

            row = tracks[tid] = dict(rig=rig, instance=instance, placement=placement)
            if validation:
                row['validation'] = validation
            if info is None:
                continue
            if info['mask']:
                try:
                    row['mask'] = self.mask(info['mask'])
                except (KeyError, ValueError, OSError) as exc:
                    warnings.append(dict(track=tid, status='unavailable_mask', error=str(exc)))
            if info['infinite_clip']:
                row['infinite_clip'] = self.clip(info['infinite_clip'], rig)
            for c in ordered[tid]:
                if c['type'] == 'AnimationPlayableAsset' and c['data']['animation']:
                    clips[c['uid']] = self.clip(c['data']['animation'], rig)
        return dict(name=source['timeline_name'] or source['scene'].rsplit('/', 1)[-1],
                    source=source, track_import=tracks, clips=clips, warnings=warnings)

    def publish(self, kind, body):
        manifest = dict(schema='ea.unity_import.v1', kind=kind, **body, rigs=self.rigs, masks=self.masks,
                        animation_attempts=list(self.attempts.values()))
        file = self.output.save('unity_' + slug(body['name'])[:38], 'json', encoded(manifest))
        counts = dict(Counter(a['status'] for a in self.attempts.values()))
        path = self.output.dir / file['file']
        print(f'{kind} {body["name"]}: {counts}\n{path}', flush=True)
        return path


def export_unity(db, work, args, prepare_preview=None):
    lib = Library(db, work)
    output = Output(work, 'unity')
    if args.controller:
        writer = UnityExport(lib, output)
        return writer.publish('animator', writer.animator(args.controller, args.rig))
    selected = directors(db, args.scene)
    if not selected:
        raise ValueError('no indexed director for scene; use --prepare or verify the exact scene key')
    sources = [Director(lib, bundle, path_id, scene).export() for bundle, path_id, scene in selected]
    if prepare_preview:
        targets = {b['prefab'] for source in sources for b in preview_candidates(source).values()
                   if db.execute('SELECT 1 FROM assets WHERE path=?', (b['prefab'],)).fetchone()}
        if targets:
            prepare_preview(sorted(targets))
            lib = Library(db, work)
    results = []
    for source in sources:
        writer = UnityExport(lib, output)
        results.append(writer.publish('timeline', writer.timeline(source)))
    return results
