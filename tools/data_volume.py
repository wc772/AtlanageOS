"""AOSFS2 离线制盘与验收读取；旧盘只读，迁移结果写入新文件。"""
import re
import struct
import zlib
import os
import tempfile


META = 11 * 512
SLOTS = 64
LIMIT = 128 * 1024
SIZE = 2 * (META + SLOTS * LIMIT)
MAGIC = b"AOSFS2\0\0"
ENTRY = struct.Struct("<64sIIII")
OLD = struct.Struct("<24sII")


def valid_name(name):
    return (0 < len(name) < 64 and
            all(re.fullmatch(rb"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", p) for p in name.split(b"/")))


def valid_directory(meta):
    flags_by_name = {}
    for i in range(SLOTS):
        field, length, bank, flags, owner = ENTRY.unpack_from(meta, 512+i*ENTRY.size)
        name = field.partition(b"\0")[0]
        if not name:
            if length or bank or flags or owner:
                return False
            continue
        installed = flags & 0xfc00ffff == 22 and (flags & 0x20000 or not flags >> 18)
        if (not valid_name(name) or name in flags_by_name or length > LIMIT or
                bank > 1 and (bank < 0x80000000 or not length) or
                owner not in range(1, 5) or flags & ~0xff0f and not installed or
                flags >> (8+2*(owner-1)) & 3 or flags & 1 and length):
            return False
        flags_by_name[name] = flags
    return all(b"/" not in name or flags_by_name.get(name.rpartition(b"/")[0], 0) & 9 == 1
               for name in flags_by_name)


def offset(slot, bank):
    return 2 * META + (2 * slot + bank) * LIMIT


def seal(meta):
    meta[16:20] = bytes(4)
    struct.pack_into("<I", meta, 16, zlib.adler32(meta))


def blank():
    raw = bytearray(SIZE)
    meta = bytearray(META)
    struct.pack_into("<8sQ", meta, 0, MAGIC, 1)
    seal(meta)
    raw[:META] = raw[META:2*META] = meta
    return raw


def migrate(old):
    if len(old) != 31*512 or struct.unpack_from("<8sII", old) != (b"AOSFS1\0\0", 2, 2):
        raise ValueError("无法识别旧盘，已保留原件")
    trash, = struct.unpack_from("<I", old, 16)
    if trash >= 1 << 15:
        raise ValueError("旧盘回收站标记异常")
    files = {}
    for i in range(15):
        name, size, bank = OLD.unpack_from(old, 32*(i+1))
        name = name.partition(b"\0")[0]
        deleted = trash >> i & 1
        if (bank > 1 or size > 512 or len(name) >= 24 or name in files or b"/" in name or
                not name and (size or bank or deleted)):
            raise ValueError("旧盘目录损坏，未迁移")
        if name:
            start = (1+i*2+bank)*512
            files[name] = (old[start:start+size], deleted*8, 1)
    raw = seed(blank(), files, old[20:32])
    if entries(raw) != files:
        raise ValueError("迁移后逐文件复核失败")
    return raw


def create(path):
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.exists():
        if not path.is_file():
            raise ValueError("数据盘路径不是文件")
        if path.stat().st_size == SIZE:
            current(path.read_bytes())
            return path
        old = path
        path = old.with_name(old.stem+"-v2.raw")
        if path.is_file():
            current(path.read_bytes())
            return path
        raw = migrate(old.read_bytes())
    else:
        raw = blank()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = type(path)(f.name)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        if tmp.read_bytes() != raw:
            raise IOError("数据盘复核失败")
        os.link(tmp, path)
    finally:
        tmp.unlink()
    return path


def current(raw):
    if len(raw) != SIZE:
        raise ValueError("AOSFS2 容量错误")
    valid = []
    for bank in (0, 1):
        meta = bytearray(raw[bank*META:(bank+1)*META])
        magic, generation, checksum = struct.unpack_from("<8sQI", meta)
        seal(meta)
        if (magic == MAGIC and generation and struct.unpack_from("<I", meta, 16)[0] == checksum
                and valid_directory(meta)):
            valid.append((generation, -bank, meta))
    if not valid:
        raise ValueError("两个目录均无效")
    generation, index, meta = max(valid)
    return -index, generation, meta


def entries(raw):
    _, _, meta = current(raw)
    result = {}
    for i in range(SLOTS):
        name, length, bank, flags, owner = ENTRY.unpack_from(meta, 512+i*ENTRY.size)
        name = name.partition(b"\0")[0]
        if not name:
            continue
        pos = offset(i, bank & 1)
        content = bytes(raw[pos:pos+length])
        if bank > 1 and (bank >> 1 & 0x3fffffff) != zlib.crc32(content) & 0x3fffffff:
            raise ValueError(f"AOSFS2 正文损坏：{name!r}")
        result[name] = (content, flags, owner)
    return result


def legacy_directory(raw):
    """0.10.x 只接受 bank=0/1。检查当前正文后重封两个目录，不丢弃权限。"""
    entries(raw)
    _, _, meta = current(raw)
    for i in range(SLOTS):
        offset = 512+i*ENTRY.size
        _, _, bank, flags, _ = ENTRY.unpack_from(meta, offset)
        if flags > 15 and flags != 22:
            raise ValueError("旧系统无法保留 ACL 或应用布局，请先在新系统中撤销授权和固定项")
        struct.pack_into("<I", meta, offset+68, bank & 1)
    seal(meta)
    return meta+meta+raw[2*META:]


def seed(raw, files, prefs=bytes(12)):
    if len(files) > SLOTS or len(prefs) != 12:
        raise ValueError("目录容量或配置长度错误")
    meta = bytearray(raw[:META])
    meta[20:32] = prefs
    for i, (name, (data, flags, owner)) in enumerate(files.items()):
        if not valid_name(name) or len(data) > LIMIT:
            raise ValueError("文件名或长度无效")
        ENTRY.pack_into(meta, 512+i*ENTRY.size, name, len(data), 1, flags, owner)
        start = offset(i, 1)
        raw[start:start+len(data)] = data
    if not valid_directory(meta):
        raise ValueError("目录结构不合法")
    seal(meta)
    raw[:META] = raw[META:2*META] = meta
    return raw


def migration_case(path):
    old = bytearray(31*512)
    struct.pack_into("<8sIII", old, 0, b"AOSFS1\0\0", 2, 2, 2)
    old[20:32] = b"saved_layout"
    OLD.pack_into(old, 32, b"old.txt", 9, 1)
    OLD.pack_into(old, 64, b"bin", 5, 0)
    old[1024:1033] = b"converted"
    old[1536:1541] = b"trash"
    path.write_bytes(old)
    new = create(path)
    raw = bytearray(new.read_bytes())
    if path.read_bytes() != old or raw[20:32] != old[20:32] or create(path) != new:
        raise ValueError("迁移改变了原盘或布局")
    # 新副本的校验正确，但目录项声称有不存在的父目录。
    damaged = raw[:META]
    struct.pack_into("<Q", damaged, 8, 99)
    ENTRY.pack_into(damaged, 512, b"missing/old.txt", 9, 1, 0, 1)
    seal(damaged)
    raw[:META] = damaged
    if current(raw)[0] != 1 or entries(raw) != {b"old.txt": (b"converted", 0, 1), b"bin": (b"trash", 8, 1)}:
        raise ValueError("迁移或目录回退失败")
    new.write_bytes(raw)
    return new
