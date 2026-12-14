"""Decode SMOL-V encoding v1, as stored in this game's Vulkan shaders.

Based on smol-v by Aras Pranckevicius (2016–2024), public-domain option,
revision 6303e979. The operand table follows the SPIR-V opcode numbers.
"""

import struct

from story_binary import Reader


OP_DATA = """
0000 1100 0000 0001 0000 0000 0000 0000 0001 1100 0000 1000 1101 1121 0001 0001
0001 0001 1100 1001 1001 1001 1001 1001 1001 1001 1001 1001 1001 1001 1001 1001
1001 1001 1001 1001 1001 1001 1001 0001 1100 1100 1100 1100 1190 1101 1100 1100
1100 1100 1100 1190 1100 1100 1101 1100 0000 1190 1100 1101 1100 1111 0021 0000
0000 1101 1100 1100 1100 1100 1100 0001 0001 1000 0000 0000 1100 1111 1121 1121
1190 1111 1121 1110 1100 1100 1100 1121 1121 1131 1131 1121 1121 1131 1131 1121
1131 1131 1121 0031 1110 1110 1110 1120 1110 1120 1110 1110 1100 1110 1110 1110
1110 1110 1110 1110 1110 1110 1110 1110 1110 1110 1110 1111 1110 1100 1110 1110
1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120
1120 1120 1120 1120 1120 1120 1120 1120 1120 1100 1110 1110 1110 1110 1110 1110
1110 1120 1120 1120 1120 1120 1120 1120 1110 1130 1120 1120 1120 1120 1120 1120
1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120 1120
1100 1100 1120 1120 1120 1120 1120 1120 1110 1140 1130 1130 1110 1110 1100 1100
1100 1100 1100 1100 1100 1100 1100 1100 1100 1100 0000 0000 0000 0000 1100 1100
0030 0020 1100 1100 0000 1100 1100 1100 1100 1100 1100 1100 1100 1100 1100 1100
1100 1100 1100 1100 1100 1100 0021 0011 1000 0010 0031 0000 0000 0000 0000 0000
0000 0000 1100 1100 0000 1100 1100 1100 1100 1100 1100 1100 1100 1100 1100 1100
1100 1100 1100 1100 1100 1100 1100 1100 0000 0000 1100 1100 1100 1100 1100 0000
0000 1100 1100 1100 1100 1100 1100 1100 1100 0000 0000 1100 1100 0000 0000 1100
1100 1121 1121 1131 1131 1121 1121 1131 1131 1121 1131 1131 1110 0000 1100 0000
1100 1100 1100 1100 1100 1100 1100 1100 1101 0021 1100 0001 0001 1111 1111 1111
1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111
1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111 1111
""".split()
REMAP = {}
for low, high in ((0, 71), (1, 61), (2, 62), (3, 65), (4, 79), (7, 72),
                  (8, 248), (9, 59), (10, 133), (11, 129), (14, 32), (15, 127)):
    REMAP[low], REMAP[high] = high, low
LENGTH_BIAS = {13: 4, 79: 4, 71: 2, 61: 3, 65: 3}
U32 = 0xffffffff


class SmolvReader(Reader):
    def varint(self):
        value = 0
        for shift in range(0, 35, 7):
            byte = self.get("B")[0]
            value |= (byte & 127) << shift
            if not byte & 128 and value <= U32:
                return value
        raise ValueError("invalid SMOL-V varint")

    def delta(self):
        value = self.varint()
        return (value >> 1) ^ -(value & 1)


def member_decorations(r, length, target):
    count = r.get("B")[0]
    if not count:
        raise ValueError("empty SMOL-V MemberDecorate run")
    index = offset = 0
    for member in range(count):
        index = (index + r.varint()) & U32
        decoration = r.varint()
        if decoration in (0, 2, 3, 4, 5):
            size = 4
        elif 29 <= decoration <= 37:
            size = 5
        else:
            size = 4 + r.varint()
        if size > 0xffff or (member == 0 and size != length):
            raise ValueError("invalid SMOL-V MemberDecorate length")
        if decoration == 35:
            offset = (offset + r.varint()) & U32
            args = [offset]
        else:
            args = [r.varint() for _ in range(size - 4)]
        yield [(size << 16) | 72, target, index, decoration, *args]


def decode_smolv(data):
    r = SmolvReader(data)
    magic, version, generator, bound, schema, size = r.get("6I")
    spirv_version = version & 0xffffff
    if (magic != 0x534d4f4c or version >> 24 != 1 or not 0x10000 <= spirv_version <= 0x10600
            or not 20 <= size <= 64 * 1024 * 1024 or size % 4):
        raise ValueError("unsupported SMOL-V header")
    words = [0x07230203, spirv_version, generator, bound, schema]
    result_id = decorate_id = 0
    while r.remaining():
        header = r.varint()
        opcode = ((header >> 4) & 0xfff0) | (header & 15)
        opcode = REMAP.get(opcode, opcode)
        length = 1 + ((header >> 20) << 4) + ((header >> 4) & 15) + LENGTH_BIAS.get(opcode, 0)
        compact_shuffle = opcode == 13
        if compact_shuffle:
            opcode = 79
        if length > 0xffff or len(words) + length > size // 4:
            raise ValueError("invalid SMOL-V instruction length")
        if opcode in (71, 72):
            decorate_id = (decorate_id + r.delta()) & U32
            if opcode == 72:
                for instruction in member_decorations(r, length, decorate_id):
                    words.extend(instruction)
                    if len(words) > size // 4:
                        raise ValueError("SMOL-V member run exceeds output size")
                continue
        result, typed, relative, var_rest = OP_DATA[opcode] if opcode < len(OP_DATA) else "0000"
        operands = []
        if typed == "1":
            operands.append(r.varint())
        if result == "1":
            result_id = (result_id + r.delta()) & U32
            operands.append(result_id)
        if opcode == 71:
            operands.append(decorate_id)
        remaining = length - 1 - len(operands)
        if remaining < 0:
            raise ValueError("SMOL-V instruction is missing required operands")
        relative = min(int(relative), remaining)
        operands.extend((result_id - r.delta()) & U32 for _ in range(relative))
        remaining -= relative
        if compact_shuffle and length <= 9:
            if not 1 <= remaining <= 4:
                raise ValueError("invalid compact SMOL-V shuffle")
            swizzle = r.get("B")[0]
            operands.extend((swizzle >> shift) & 3 for shift in (6, 4, 2, 0)[:remaining])
        elif var_rest == "1":
            operands.extend(r.varint() for _ in range(remaining))
        elif remaining:
            operands.extend(r.get(f"{remaining}I"))
        words.extend(((length << 16) | opcode, *operands))
    if len(words) * 4 != size:
        raise ValueError("SMOL-V decoded size does not match its header")
    return struct.pack(f"<{len(words)}I", *words)
