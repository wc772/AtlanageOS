"""仅通过 Live ISO 在新的 VirtualBox EFI 虚拟机上检查桌面和键盘。"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

from check_native import BUILD


def script(work, iso, vm):
    return [
        ["createvm", "--name", vm, "--basefolder", str(work), "--register"],
        ["modifyvm", vm, "--firmware", "efi64", "--chipset", "ich9", "--ioapic", "on",
         "--cpus", "1", "--memory", "256", "--vram", "32", "--graphicscontroller", "vboxsvga",
         "--boot1", "dvd", "--boot2", "none", "--nic1", "none", "--uart1", "0x3f8", "4",
         "--uartmode1", "file", str(work/"serial.log")],
        ["storagectl", vm, "--name", "SATA", "--add", "sata", "--portcount", "1"],
        ["storageattach", vm, "--storagectl", "SATA", "--port", "0", "--device", "0",
         "--type", "dvddrive", "--medium", str(iso)],
        ["startvm", vm, "--type", "headless"],
    ]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("iso", type=Path)
    cli.add_argument("--vbox", type=Path, default=shutil.which("VBoxManage") or
                     Path("C:/Program Files/Oracle/VirtualBox/VBoxManage.exe"))
    cli.add_argument("--timeout", type=int, default=75)
    cli.add_argument("--plan", action="store_true", help="只生成配置清单，不启动虚拟机")
    args = cli.parse_args()
    iso = args.iso.resolve(strict=True)
    with iso.open("rb") as f:
        f.seek(16*2048+1)
        if f.read(5) != b"CD001":
            cli.error("需要 ISO 9660 镜像")
    if not args.plan and not args.vbox.is_file():
        cli.error("未找到 VirtualBox，使用 --vbox 指定 VBoxManage.exe 或 --plan 仅生成清单")
    BUILD.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="vbox-", dir=BUILD))
    print(work, flush=True)
    vm = "AOS-Live-"+uuid.uuid4().hex
    commands = script(work, iso, vm)
    report = {"iso_sha256": hashlib.sha256(iso.read_bytes()).hexdigest(), "commands": commands}
    (work/"plan.json").write_text(json.dumps(report, indent=2))
    if args.plan:
        return
    serial = work/"serial.log"

    def run(*args_, check=True):
        with (work/"commands.log").open("ab") as log:
            subprocess.run([args.vbox, *args_], stdout=log, stderr=log, check=check, timeout=40)

    def wait_for(marker):
        end = time.monotonic()+args.timeout
        while time.monotonic() < end:
            raw = serial.read_bytes() if serial.is_file() else b""
            if b"KERNEL_FAILED" in raw or b"BOOT_FAILED" in raw:
                break
            if marker in raw:
                return raw
            time.sleep(.2)
        run("controlvm", vm, "screenshotpng", work/"failed.png", check=False)
        raise RuntimeError(f"未到达 {marker!r}，见 {work}")

    run(*commands[0])
    try:
        for command in commands[1:]:
            run(*command)
        wait_for(b"AOS:DESKTOP_READY")
        run("controlvm", vm, "screenshotpng", work/"desktop.png")
        run("controlvm", vm, "keyboardputscancode", "01", "81")
        raw = wait_for(b"AOS:SYSTEM_READY")
        run("controlvm", vm, "screenshotpng", work/"system.png")
        if (raw.count(b"AOS:EFI_ENTRY") != 1 or b"AOS:ISOLATION_OK" not in raw or
                (work/"desktop.png").read_bytes() == (work/"system.png").read_bytes()):
            raise RuntimeError("启动、隔离或键盘检查失败")
        report["passed"] = ["efi", "isolation", "desktop", "system"]
        (work/"verified.json").write_text(json.dumps(report, indent=2))
    finally:
        run("controlvm", vm, "poweroff", check=False)
        run("unregistervm", vm)


if __name__ == "__main__":
    main()
