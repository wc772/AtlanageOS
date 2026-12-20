"""把空白或已有的 AOSFS2 盘复制到新的 LUKS 数据盘；密钥通过 QEMU secret 文件传递。"""
import argparse
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

import data_volume


def secret(key):
    path = key.resolve(strict=True)
    if not path.is_file() or not 16 <= path.stat().st_size <= 4096:
        raise ValueError("密钥文件应为 16 至 4096 字节")
    return "secret,id=aoskey,file=" + str(path).replace(",", ",,")


def create(output, key, source=None, binary=None):
    if output.exists():
        raise FileExistsError(output)
    if not binary:
        local = Path(__file__).resolve().parents[1]/"build/qemu/qemu-img.exe"
        binary = local if local.exists() else shutil.which("qemu-img")
    if not binary:
        raise RuntimeError("创建加密数据盘需要 qemu-img")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        if source is None:
            source = Path(tmp)/"blank.raw"
            source.write_bytes(data_volume.blank())
        data_volume.current(source.read_bytes())
        stage = Path(tmp)/"encrypted.luks"
        subprocess.run([binary, "convert", "--object", secret(key), "-f", "raw", "-O", "luks",
                        "-o", "key-secret=aoskey", source, stage], check=True, timeout=90)
        with stage.open("rb") as f:
            if f.read(6) != b"LUKS\xba\xbe":
                raise ValueError("qemu-img 未输出 LUKS 镜像")
        os.link(stage, output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--key-file", type=Path, required=True)
    cli.add_argument("--from-raw", type=Path)
    cli.add_argument("--qemu-img", type=Path)
    args = cli.parse_args()
    create(args.output, args.key_file, args.from_raw, args.qemu_img)
    print(args.output.resolve())
