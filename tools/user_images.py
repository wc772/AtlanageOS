"""编译独立用户镜像，创建 AOSFS v1 程序盘和空白数据盘。"""
import struct

import boot_font
import ime_data
import data_volume
import sdk
import wallpaper
from check_native import ROOT, native
from trace_native import Image


BASE = 0x8000000000
PROGRAMS = ("clock", "pulse", "check", "ashell", "windows")
APPLICATIONS = ("sample", "atvm", "atbase")
SECTOR = 512
SLOTS = 15
PROGRAM_STRIDE = 1024
HEADER = struct.Struct("<8sII16x")
ENTRY = struct.Struct("<24sII")
MAGIC = b"AOSFS1\0\0"


def new_volume(kind, stride):
    raw = bytearray((1 + SLOTS * stride) * SECTOR)
    HEADER.pack_into(raw, 0, MAGIC, kind, stride)
    return raw


def build(work, cc):
    raw = new_volume(1, PROGRAM_STRIDE)
    for i, name in enumerate(PROGRAMS+APPLICATIONS):
        path = work / f"{name}.user"
        sources = [ROOT / f"user/{name}.at"]
        if name == "windows":
            font = work / "window_font.at"
            boot_font.window_font(font, [*sources, *sorted((ROOT / "user/desktop").glob("*.at")),
                                         ROOT / "runtime/aui3.at"])
            assets = ime_data.build(ROOT / "user/ime", font)
            with font.open("a", encoding="utf-8") as out:
                out.write(f"预处理.有 WALLPAPER_BLOCK {len(assets)//SECTOR}\n")
            assets.extend(wallpaper.build())
            sources[:0] = [font, work / "glyph_index.at"]
        if name == "ashell":
            import tls_link
            tls_link.link(work,cc)
        else:
            native("-target=x86_64-none", "-g", f"-base={BASE:#x}", *sources,
               f"-out={path.name}", cwd=work, cc=cc)
        image = Image(path)
        length = len(image.data)
        if image.preferred != BASE or image.size > 0x3c0000 or length > PROGRAM_STRIDE * SECTOR:
            raise ValueError(f"{name} 超出用户程序地址窗口或磁盘槽")
        ENTRY.pack_into(raw, HEADER.size + i * ENTRY.size, path.name.encode("ascii"), length, 0)
        offset = (1 + i * PROGRAM_STRIDE) * SECTOR
        raw[offset:offset + length] = image.data
    chunk = PROGRAM_STRIDE * SECTOR
    extra = len(PROGRAMS)+len(APPLICATIONS)
    package = sdk.pack_app("hello", (work/"sample.user").read_bytes())
    ENTRY.pack_into(raw, HEADER.size+extra*ENTRY.size, b"hello.aop", len(package), 0)
    offset = SECTOR+extra*chunk
    raw[offset:offset+len(package)] = package
    for number, start in enumerate(range(0, len(assets), chunk)):
        slot = extra+1+number
        if slot >= SLOTS:
            raise ValueError("只读资源超出程序盘容量")
        part = assets[start:start + chunk]
        ENTRY.pack_into(raw, HEADER.size + slot * ENTRY.size, f"asset.{number}".encode(), len(part), 0)
        offset = SECTOR + slot * chunk
        raw[offset:offset + len(part)] = part
    native("-target=x86_64-none", "-g", f"-base={BASE:#x}", ROOT/"user/counter.at",
           "-out=counter.user", cwd=work, cc=cc)
    app = sdk.pack_app("counter", (work/"counter.user").read_bytes())
    seed = (ROOT/"user/bootstrap.at").read_bytes()
    if len(seed) > 16384:
        raise ValueError("自举源码超出文本编辑器容量")
    for filename, content in ((b"counter.aop", app), (b"seed.at", seed)):
        slot += 1
        if slot >= SLOTS:
            raise ValueError("没有可用的应用包槽")
        ENTRY.pack_into(raw, HEADER.size+slot*ENTRY.size, filename, len(content), 0)
        offset = SECTOR+slot*chunk
        raw[offset:offset+len(content)] = content
    (work / "programs.raw").write_bytes(raw)


def create_data(path):
    return data_volume.create(path)
