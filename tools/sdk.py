"""用随项目保存的 Atlanage 工具链构建独立 AOS 应用包。"""
import argparse
from pathlib import Path
import re
import struct
import tempfile
import zlib

import data_volume
from check_native import BUILD, native
from trace_native import Image


def pack_app(name, payload):
    if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,18}", name) or name in ("sample", "atvm") or
            len(payload) > data_volume.LIMIT-64 or not payload.startswith(b"MZ")):
        raise ValueError("应用名或镜像无效")
    content = struct.pack("<24s24x", (name+".user").encode())+payload
    return struct.pack("<8sII", b"AOSAPP1\0", len(payload), zlib.adler32(content))+content


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("name")
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        native("-target=x86_64-none", "-g", "-base=0x8000000000", args.source.resolve(strict=True),
               "-out=app.user", cwd=tmp)
        image = Image(Path(tmp)/"app.user")
        if image.size > 0x3c0000 or image.preferred != 0x8000000000:
            raise ValueError("程序地址空间不符合 SDK 约定")
        name = args.name+".aop"
        package = pack_app(args.name, image.data)
        args.out.mkdir(parents=True)
        (args.out/name).write_bytes(package)
        (args.out/(args.name+".user")).write_bytes(image.data)
        raw = data_volume.seed(data_volume.blank(), {name.encode(): (package, 2, 1)})
        (args.out/"data.raw").write_bytes(raw)
        print(f"install {name}\nrun {args.name}.user\nuninstall {args.name}.user")


if __name__ == "__main__":
    main()
