"""从随项目保存的读音和词组表生成用户态索引及程序盘字形。"""
import re
import struct

import boot_font


def entries(path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        parts = line.partition("#")[0].split()
        if not parts:
            continue
        if len(parts) < 2 or not re.fullmatch("[a-z]{1,20}", parts[0]):
            raise ValueError(f"{path}:{number} 需要全拼和候选")
        yield parts[0], parts[1:]


def write_array(out, name, kind, values):
    if max(values) >= 1 << int(kind[1:]):
        raise ValueError(f"{name} 超出索引范围")
    out.write(f"有 {kind} {name}[{len(values)}]=[\n")
    for start in range(0, len(values), 24):
        out.write(",".join(map(str, values[start:start+24])) + ",\n")
    out.write("];\n")


def build(folder, source):
    terms = {}
    for name in ("syllables", "words"):
        for key, group in entries(folder / (name+".txt")):
            if name == "syllables":
                if len(group) != 1:
                    raise ValueError(f"{key} 的单字组中不能有空格")
                group = list(group[0])
            if key in terms or len(set(group)) != len(group) or any(len(s)>4 for s in group):
                raise ValueError(f"检查重复或过长的输入法条目：{key}")
            terms[key] = group
        if name == "syllables":
            chars = sorted({char for row in terms.values() for char in row})
            if len(chars) != 6763 or any(not 0x4e00 <= ord(c) <= 0x9fff for c in chars):
                raise ValueError("拼音单字表不完整")
            chars = sorted(chars + list("，。！？、；：（）"))
    glyph = {c: i for i, c in enumerate(chars)}
    keys, offsets, items, starts = [], [], [], []
    for key, group in sorted(terms.items()):
        offsets.append(len(keys))
        keys.extend(key.encode("ascii")+b"\0")
        starts.append(len(items))
        for word in group:
            items.extend(glyph[c] for c in word)
            items[-1] |= 0x8000  # 一个候选结束
    starts.append(len(items))
    with source.with_name("glyph_index.at").open("w", encoding="utf-8") as out:
        out.write(f"预处理.有 IME_GLYPHS {len(chars)}\n")
        write_array(out, "ime_codes", "u16", list(map(ord, chars)))
    with source.open("a", encoding="utf-8") as out:
        out.write(f"预处理.有 IME_KEYS {len(terms)}\n")
        write_array(out, "ime_keys", "u8", keys)
        write_array(out, "ime_offsets", "u16", offsets)
        write_array(out, "ime_items", "u16", items)
        write_array(out, "ime_starts", "u16", starts)
    return font(chars)


def font(chars):
    # 每字 256 字节，前 16 字节留字码和版本，其余为 20×24 的 4 位覆盖率。
    raw = bytearray(((len(chars)+1)//2)*512)
    masks = boot_font.rasterize(chars, 32, 24, "Microsoft YaHei UI", 18, 400)
    for i, char in enumerate(chars):
        struct.pack_into("<HH", raw, 256*i, ord(char), 1)
        for y in range(24):
            j = (24*i+y)*2
            row = masks[j] | (masks[j+1] << 64)
            start = i*256+16+y*10
            raw[start:start+10] = row.to_bytes(16, "little")[3:13]
    return raw
