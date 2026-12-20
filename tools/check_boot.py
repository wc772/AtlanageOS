"""Boot the compiler's UEFI handoff test on an isolated x64 QEMU machine."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from check_native import BUILD, CC, build_boot


def boot(qemu, code, variables, timeout, cc=CC):
    BUILD.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="boot-", dir=BUILD))
    print(f"Boot artifacts: {work}", flush=True)
    image = build_boot(work, cc)
    dest = work / "esp/EFI/BOOT"
    dest.mkdir(parents=True)
    shutil.copyfile(image, dest / "BOOTX64.EFI")
    shutil.copyfile(code, work / "code.fd")
    shutil.copyfile(variables, work / "vars.fd")
    command = [str(qemu), "-machine", "q35", "-accel", "tcg", "-cpu", "qemu64",
               "-smp", "1", "-m", "256M", "-nic", "none", "-display", "none",
               "-no-reboot", "-monitor", "none", "-serial", "file:serial.log",
               "-drive", "if=pflash,format=raw,unit=0,readonly=on,file=code.fd",
               "-drive", "if=pflash,format=raw,unit=1,file=vars.fd",
               "-drive", "if=none,id=esp,format=raw,readonly=on,file=fat:ro:esp",
               "-device", "virtio-blk-pci,drive=esp,bootindex=1",
               "-device", "isa-debug-exit,iobase=0xf4,iosize=4"]
    info = {"command": command, "compiler": str(cc),
            "sha256": {file.name: hashlib.sha256(file.read_bytes()).hexdigest()
                       for file in (cc, image, code, variables)}}
    (work / "boot.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    with (work / "qemu.log").open("wb") as log:
        try:
            proc = subprocess.run(command, cwd=work, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"QEMU timeout; inspect {work / 'serial.log'}")
    serial = work / "serial.log"
    text = serial.read_bytes() if serial.exists() else b""
    first = text.find(b"AOS:EFI_ENTRY")
    second = text.find(b"AOS:KERNEL_ENTRY")
    if proc.returncode != 33 or not 0 <= first < second or b"AOS:BOOT_FAILED" in text:
        raise SystemExit(f"Unexpected QEMU result {proc.returncode}: "
                         f"{(work / 'qemu.log').read_text(encoding='utf-8', errors='replace')[-800:]}"
                         f"\n{text[-700:]!r}")
    print("AOS:EFI_ENTRY -> AOS:KERNEL_ENTRY; QEMU exit 33")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cc", type=Path, default=CC)
    local = BUILD / "qemu/qemu-system-x86_64.exe"
    cli.add_argument("--qemu", type=Path, default=local if local.exists() else shutil.which("qemu-system-x86_64"))
    cli.add_argument("--code", type=Path)
    cli.add_argument("--vars", type=Path)
    cli.add_argument("--timeout", type=int, default=60)
    args = cli.parse_args()
    if not args.qemu or not args.qemu.is_file():
        cli.error("Specify --qemu, --code and --vars for an installed QEMU/OVMF")
    share = args.qemu.resolve().parent / "share"
    code = args.code or share / "edk2-x86_64-code.fd"
    variables = args.vars or share / "edk2-i386-vars.fd"
    if not code.is_file() or not variables.is_file():
        cli.error("Specify a matching pair of --code and --vars firmware images")
    boot(args.qemu.resolve(), code, variables, args.timeout, args.cc.resolve(strict=True))
