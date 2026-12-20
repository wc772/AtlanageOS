"""取得并核对用于 S3 验收的独立 OVMF 副本。不安装到系统或覆盖 QEMU 自带固件。"""
import hashlib
import io
from pathlib import Path
import tarfile
import urllib.request

FOLDER = Path(__file__).resolve().parents[1]/"build/ovmf-s3"
URL = "https://deb.debian.org/debian/pool/main/e/edk2/ovmf_2025.02-8+deb13u1_all.deb"
PACKAGE = "78e0d54df11fc77406cb7a0bc9a39e5bca6d1cbe06556b91d9a73491c52decdf"
FILES = {
    "OVMF_CODE_4M.fd": "624e06de18b4fa535e90db7160d00d3d07d206422b89999bf1e27d920264e4e0",
    "OVMF_VARS_4M.fd": "5d2ac383371b408398accee7ec27c8c09ea5b74a0de0ceea6513388b15be5d1e",
    "copyright": "a7540ec9d19d4160e863b0582161572853d5732610b8b16166f4913e9fda7d33",
}


def firmware():
    for file, digest in FILES.items():
        path = FOLDER/file
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("S3 固件未就绪，先执行 python -B tools/sleep_firmware.py")
    return FOLDER/"OVMF_CODE_4M.fd", FOLDER/"OVMF_VARS_4M.fd"


if __name__ == "__main__":
    with urllib.request.urlopen(URL, timeout=30) as response:
        raw = response.read(8*1024*1024)
    if hashlib.sha256(raw).hexdigest() != PACKAGE:
        raise SystemExit("固件包摘要不匹配")
    FOLDER.mkdir(exist_ok=True, parents=True)
    pos = 8
    while pos < len(raw):
        name = raw[pos:pos+16]
        n = int(raw[pos+48:pos+58])
        pos += 60
        if name.startswith(b"data.tar"):
            with tarfile.open(fileobj=io.BytesIO(raw[pos:pos+n])) as archive:
                for member in archive:
                    key = Path(member.name).name
                    if member.isfile() and key in FILES and "/ovmf/" in member.name.lower():
                        data = archive.extractfile(member).read()
                        if hashlib.sha256(data).hexdigest() != FILES[key]:
                            raise SystemExit(f"{key} 摘要不匹配")
                        (FOLDER/key).write_bytes(data)
        pos += n+n%2
    print(firmware())
