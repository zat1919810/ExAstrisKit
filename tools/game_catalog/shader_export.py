"""Export Unity shader Passes, variant records and compiled Vulkan programs."""

from functools import lru_cache
import struct

from asset_export import pointer_record, serialized_fields
from exports import slug
from model_export import encoded
from smolv import decode_smolv
from story_binary import Reader


CHARACTER_SHADER_CAB = 'cab-9265f523b828a9b0e7cf47764f7edcf9'
SHADER_PROFILES = {'full': 'assets/shaders.ab'} | {
    f'{quality.lower()}-taau-{state}': f'assets/shaders/{quality}_TAAU_{enabled}_shaders.ab'
    for quality in ('HQ', 'MQ', 'LQ') for state, enabled in (('off', 'False'), ('on', 'True'))
}


class MaterialShaders:
    """Resolve this build's shared-CAB Shader against an explicitly selected profile."""

    def __init__(self, lib, output, profile):
        self.lib = lib
        self.output = output
        self.profile = profile
        self.exports = {}

    def get(self, ref):
        bundle = ref.get('bundle')
        chosen = ref.get('cab') == CHARACTER_SHADER_CAB
        result = dict(requested_profile=self.profile, profile=self.profile if chosen else None,
                      status=ref['status'], id=ref['path_id'])
        if chosen:
            bundle = SHADER_PROFILES[self.profile]
            result['bundle'] = bundle
            index = self.lib.index.get(bundle)
            if index is None:
                return dict(result, status='profile_not_indexed')
            if index[0] != ref['cab']:
                return dict(result, status='profile_cab_mismatch')
        elif ref['status'] not in ('local', 'indexed'):
            return result

        path_id = int(ref['path_id'])
        key = bundle, path_id
        if key not in self.exports:
            obj = self.lib.load(bundle).objects.get(path_id)
            if obj is None:
                return dict(result, status='shader_missing', bundle=bundle)
            if obj.type.name != 'Shader':
                return dict(result, status='not_shader', bundle=bundle, type=obj.type.name)
            entry = dict(bundle=bundle, id=ref['path_id'], name=None, type='Shader', profile=result['profile'])
            sf = obj.assets_file

            def pointer(file_id, pid):
                return pointer_record(self.lib, bundle, sf, file_id, pid)

            content = shader_fields(obj, self.output, pointer, entry)
            name = f"shader_{slug(entry['name'])[:32]}_{path_id}"
            file = self.output.save(name, 'json', encoded(dict(schema='ea.shader.v1', **content)))
            self.exports[key] = dict(entry, file=file)
        return dict(result, **self.exports[key], status='exported')


@lru_cache(maxsize=512)
def write_stage(output, raw, stage, packed):
    data = decode_smolv(raw) if packed else raw
    r = Reader(data)
    magic, version, generator, bound, schema = r.get("5I")
    if magic != 0x07230203 or not bound or schema:
        raise ValueError("invalid SPIR-V header")
    models = set()
    while r.remaining():
        (header,) = r.get("I")
        length, opcode = header >> 16, header & 0xffff
        if opcode == 15 and length >= 4:
            models.add(r.get("I")[0])
            r.take(4 * (length - 2))
        else:
            r.take(4 * (length - 1))
    if models != {dict(vert=0, frag=4, comp=5)[stage]}:
        raise ValueError(f"invalid SPIR-V execution model for {stage}: {sorted(models)}")
    return output.save(stage, "spv", data)


def variant_record(raw, output):
    reader = Reader(raw)
    version, gpu_type = reader.get("2I")
    reader.take(16)
    if gpu_type != 25:
        raise ValueError(f"expected a Vulkan program, found type {gpu_type}")
    global_kw = [reader.text() for _ in range(reader.count())]
    local_kw = [reader.text() for _ in range(reader.count())]
    code = reader.take(reader.i())
    reader.align()
    if len(code) < 20:
        raise ValueError("truncated Vulkan stage directory")
    stages = {}
    for stage, (start, size) in zip(("vert", "frag"), struct.iter_unpack("<2I", code[4:20]), strict=True):
        if not 20 <= start < start + size <= len(code):
            raise ValueError(f"invalid {stage} range in Vulkan program")
        stages[stage] = dict(source_offset=start, source_bytes=size,
                             file=write_stage(output, bytes(code[start:start + size]), stage, True))
    return dict(program_version=version, gpu_type=gpu_type, global_keywords=global_kw,
                local_keywords=local_kw, stages=stages, reflection_offset=reader.pos)


def graphics(fields, output, stem):
    from UnityPy.helpers.CompressionHelper import decompress_lz4

    compressed = bytes(fields.pop("compressedBlob"))
    parsed = fields["m_ParsedForm"]
    variants = []
    passes = []
    for sub_index, sub in enumerate(parsed["m_SubShaders"]):
        for pass_index, pass_ in enumerate(sub["m_Passes"]):
            state = pass_["m_State"]
            programs = {name: [dict(variant=item["m_BlobIndex"], tier=item["m_ShaderHardwareTier"])
                               for item in data["m_SubPrograms"]]
                        for name, data in pass_.items() if name.startswith("prog") and data["m_SubPrograms"]}
            passes.append(dict(subshader=sub_index, pass_index=pass_index, name=state["m_Name"],
                               type=pass_["m_Type"], tags=state["m_Tags"]["tags"], programs=programs))
    used = {item["variant"] for p in passes for stages in p["programs"].values() for item in stages}
    if fields["platforms"] != [18]:
        raise ValueError("expected one Vulkan graphics platform")
    (offsets,), (lengths,), (decoded_lengths,) = (fields[key] for key in
                                                  ("offsets", "compressedLengths", "decompressedLengths"))
    segments, segment_files = [], []
    for i, (start, length, decoded_length) in enumerate(zip(offsets, lengths, decoded_lengths, strict=True)):
        if not 0 <= start < start + length <= len(compressed):
            raise ValueError("invalid Vulkan compressed segment range")
        segment = decompress_lz4(compressed[start:start + length], decoded_length)
        if len(segment) != decoded_length:
            raise ValueError("Vulkan segment length mismatch")
        segments.append(segment)
        segment_files.append(output.save(f"{stem}_segment{i}", "bin", segment))
    table = Reader(segments[0])
    locations = [table.get("3I") for _ in range(table.count(12))]
    ranges = {}
    for index, (offset, size, segment_idx) in enumerate(locations):
        if segment_idx >= len(segments):
            raise ValueError("invalid Vulkan program segment index")
        segment = segments[segment_idx]
        lower = table.pos if segment_idx == 0 else 0
        if not lower <= offset < offset + size <= len(segment) or offset < ranges.get(segment_idx, lower):
            raise ValueError(f"invalid Vulkan program range at variant {index}")
        ranges[segment_idx] = offset + size
        variants.append(dict(index=index, segment=segment_idx, offset=offset, bytes=size,
                             **variant_record(segment[offset:offset + size], output)))
    if used != set(range(len(locations))):
        raise ValueError("Vulkan Pass references do not cover the program directory")
    return dict(segments=segment_files, variants=variants, passes=passes,
                compressed_blob=output.save(stem, "lz4.bin", compressed))


def compute(fields, output):
    count = 0
    for platform in fields["variants"]:
        for kernel in platform["kernels"]:
            for _, variant in kernel["variantMap"]:
                code = bytes(variant.pop("code"))
                variant["spv"] = write_stage(output, code, "comp", False)
                count += 1
    return count


def shader_fields(obj, output, make_pointer, entry):
    fields = obj.read_typetree()
    kind = obj.type.name
    content = {}
    if kind == "Shader":
        entry["name"] = fields["m_ParsedForm"]["m_Name"]
        vulkan = graphics(fields, output, f"shader_{obj.path_id}")
        entry["variants"] = len(vulkan["variants"])
        content["vulkan"] = vulkan
    elif kind == "ComputeShader":
        entry["name"] = fields["m_Name"]
        entry["kernels"] = compute(fields, output)
    elif kind == "ShaderVariantCollection":
        entry["name"] = fields["m_Name"]
        entry["variants"] = sum(len(data["variants"]) for _, data in fields["m_Shaders"])
    return dict(shader=entry, fields=serialized_fields(fields, make_pointer), **content)
