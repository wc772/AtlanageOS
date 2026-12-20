"""构建 AOS 独立镜像，并在隔离的 QEMU/OVMF 中启动。"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import wave
from array import array

import boot_font
import accounts
import data_volume
import desktop_check
import dock_check
import workspace_check
import ime_check
import network_check
import release
import sleep_firmware
import user_images
import window_check
import utility_check
import vault
from check_native import BUILD, CC, ROOT, native
from trace_native import Image


MEDIA_CASES = ("iso", "usb", "gpt", "sata", "nvme")
CASES = ("normal", "io-error", "terminal", "serial", "missing", "bad-section", "bad-reloc", "nmi", "migration", "studio",
         "bad-fs", "bad-program", "persist", "windows", "desktop", "workspace", "dock", "ime", "apps",
         "audio", "record", "power", "sleep", "hd", "network", "smp", "multicore", "login",
         "tools", "compiler", "modules", "bootstrap", "packages", "panels", "hid", "xhci",
         "gpu", "integrity", "vault", *MEDIA_CASES, "release", "channel")
SHELL_INPUT = {
    "io-error": ("write fresh untouched",),
    "terminal": ("ec\talpha", "\x01beta", "echo draft\x01\x02ok", "history",
                 "Xecho bueZ\x03\x05\x04\x06\x05\x06\x06l\x04 | upper > report", "echo Red >> report",
                 "cat rep\t | grep BLUE | lower > result", "cat missing > result",
                 "echo fail | missing > result", "echo bad | > result", "echo refused > result extra"),
    "multicore": ("run sample.user migrate", "run sample.user threads", "start sample.user wait",
                  "kill 6", "run sample.user threads"),
    "migration": ("cat old.txt", "trash", "restore bin", "cat bin"),
    "packages": ("install broken.aop", "install hello.aop", "install hello.aop",
                 "write hello.user no", "run hello.user", "uninstall hello.user", "cat hello.user"),
    "compiler": ("run math.at", "compile math.at", "rm math.at", "purge math.at", "run math.user",
                 "compile zero.at", "run zero.user", "compile deep.at"),
    "modules": ("run src/main.at", "compile src/main.at", "rm src/lib.at", "rm src/main.at",
                "run src/main.user", "run bounds.at", "compile bounds.at", "run bounds.user",
                "run narrow.at", "compile bad.at", "compile cycle.at"),
    "login": ("whoami", "cat private.txt", "cat shared.txt", "lock", "start sample.user wait",
              "logout yes", "whoami", "cat private.txt", "private folder", "acl folder 2 r",
              "acl private.txt 2 rw", "acl folder", "logout yes", "whoami", "ps",
              "cat folder/doc", "write folder/doc forbidden", "write folder/new forbidden",
              "write private.txt changed", "acl private.txt 1 none", "cat private.txt"),
    "audio": ("volume 100", "play", "volume 30", "play", "mute", "play",
              "volume", "unmute", "play clip.wav", "volume 100", "play mono.wav", "play voice.wav",
              "mix mono.wav voice.wav"),
    "record": ("record voice.wav", "ls"),
    "apps": ("mkdir foo", "cd foo", "write note hello", "append note world", "cp note copy",
             "rename copy clone", "rm clone", "purge clone", "cd ..", "mv foo demo",
             "pack big big.arl", "unpack big.arl result", "readonly result", "write result fail",
             "run sample.user threads", "run calc.at", "run invalid.at", "start sample.user wait", "ps",
             "kill 6", "kill 4"),
    "persist": ("help", "write note.txt previous content", "write todo.txt reboot",
                "write note.txt Hello, AOT\bS!", "ls", "cat note.txt"),
    "restart": ("ls", "cat note.txt", "cat todo.txt", "cat missing", "write ../bad test"),
}
SHELL_INPUT["integrity"] = ("cat damaged", "cp damaged copy", "cat good")
SHELL_INPUT["bootstrap"] = ("example seed.at", "cp seed.at second.at", "cp seed.at third.at",
                            "compile seed.at", "compile second.at seed.user",
                            "compile third.at second.user", "compile final.at third.user", "run final.user")
SHELL_INPUT["vault"] = ("write secure.txt confidentialmarker", "cat secure.txt")
SHELL_INPUT["vault-read"] = ("cat secure.txt",)
for media_case in MEDIA_CASES:
    SHELL_INPUT[media_case] = ("write test.txt fromdisk", "cat test.txt")
    SHELL_INPUT[media_case+"-read"] = ("cat test.txt",)
SHELL_CASES = (*SHELL_INPUT, "network")


def build(work, cc):
    subprocess.run(["nasm", "-f", "bin", ROOT/"arch/x86_64/ap.asm", "-o", work/"ap.bin"], check=True)
    code = (work/"ap.bin").read_bytes()
    if len(code) >= 0xfe0:
        raise ValueError("AP 跳板过长")
    (work/"ap_code.at").write_text(f"有 u8 ap_code[{len(code)}]=[{','.join(map(str,code))}];\n"
                                   f"预处理.有 AP_BYTES {len(code)}\n", encoding="utf-8")
    boot_font.generate(work / "boot_font.at")
    native("-target=x86_64-uefi", "-g", "boot_font.at", ROOT / "boot/uefi/main.at",
           "-out=BOOTX64.EFI", cwd=work, cc=cc)
    user_images.build(work, cc)
    native("-target=x86_64-none", "-g", "boot_font.at", "glyph_index.at", "ap_code.at", ROOT / "kernel/main.at",
           "-out=KERNEL.SYS", cwd=work, cc=cc)
    for image, entry, excluded in (("BOOTX64.EFI", "efi_main", "kernel_main"),
                                   ("KERNEL.SYS", "kernel_main", "efi_main")):
        symbols = (work / (image + ".map")).read_text(encoding="utf-8").split()
        if entry not in symbols or excluded in symbols:
            raise RuntimeError(f"{image} 入口未隔离")
    print("BOOTX64.EFI + KERNEL.SYS + programs.raw", flush=True)


def stage(work, case):
    path = work / case
    efi = path / "esp/EFI/BOOT"
    aos = path / "esp/AOS"
    efi.mkdir(parents=True)
    aos.mkdir()
    shutil.copyfile(work / "BOOTX64.EFI", efi / "BOOTX64.EFI")
    if case == "missing":
        return path
    kernel = Image(work / "KERNEL.SYS")
    data = bytearray(kernel.data)
    opt = struct.unpack_from("<I", data, 60)[0] + 24
    if case == "bad-section":
        # 第一节的文件起点超出文件范围。
        struct.pack_into("<I", data, opt + 240 + 20, 0xfffffe00)
    elif case == "bad-reloc":
        reloc = struct.unpack_from("<I", data, opt + 112 + 5 * 8)[0]
        struct.pack_into("<I", data, kernel.offset(reloc), kernel.size)
    (aos / "KERNEL.SYS").write_bytes(data)
    return path


def machine(args, path, case, data):
    resolution = "1920x1080" if case == "hd" else getattr(args, "resolution", None)
    if resolution:
        (path / "esp/AOS/DISPLAY.BIN").write_bytes(struct.pack("<II", *map(int, resolution.split("x"))))
    qemu = args.qemu.resolve(strict=True)
    share = qemu.parent / "share"
    code = args.code or share / "edk2-x86_64-code.fd"
    variables = args.vars or share / "edk2-i386-vars.fd"
    s3 = case == "sleep" or args.action == "run" and args.s3
    if s3:
        code, variables = sleep_firmware.firmware()
        (path / "esp/AOS/S3.BIN").write_bytes(b"S3")
    shutil.copyfile(code, path / "code.fd")
    shutil.copyfile(variables, path / "vars.fd")
    rtc = "base=2026-12-18T17:23:00,clock=vm" if case in dock_check.CASES else "base=utc"
    command = [str(qemu), "-machine", "q35", "-accel", args.accel, "-cpu", "qemu64,+rdrand",
               "-rtc", rtc,
               "-smp", "1", "-m", "256M", "-nic", "none", "-no-reboot",
               "-monitor", "none", "-serial", "file:serial.log",
               "-drive", "if=pflash,format=raw,unit=0,readonly=on,file=code.fd",
               "-drive", "if=pflash,format=raw,unit=1,file=vars.fd",
               "-drive", "if=none,id=esp,format=raw,readonly=on,file=fat:ro:esp",
               "-device", "virtio-blk-pci,drive=esp,bootindex=1"]
    programs = path.parent / "programs.raw"
    if case in ("smp", "multicore") or args.action == "run" and args.cpus == 2:
        command[command.index("-smp")+1] = "2,sockets=1,cores=2,threads=1"
    if case == "ime-fallback":
        programs = ime_check.damaged_font(programs, path)
    if case == "bad-program":
        raw = bytearray(programs.read_bytes())
        offset = (1 + user_images.PROGRAMS.index("ashell") * user_images.PROGRAM_STRIDE) * 512
        section = offset + struct.unpack_from("<I", raw, offset + 60)[0] + 264
        raw[section + 39] |= 0x80
        programs = path / "programs.raw"
        programs.write_bytes(raw)
    drives = ((5, "programs", programs, "on"), (6, "data", data, "off"))
    medium = case.partition("-")[0]
    if case == "channel":
        medium = "gpt"
    if medium in MEDIA_CASES:
        drives = ()
        del command[-4:]
        file = os.path.relpath(data, path).replace(",", ",,")
        readonly = ",readonly=on" if medium in ("iso", "usb") else ""
        command += ["-drive", f"if=none,id=media,format=raw,file={file}{readonly}"]
        if medium == "usb":
            command += ["-device", "qemu-xhci,addr=9"]
        device = {"iso": "ide-cd,bus=ide.0", "usb": "usb-storage", "sata": "ide-hd,bus=ide.0",
                  "gpt": "virtio-blk-pci,addr=6,disable-modern=on,disable-legacy=off,queue-size=128,num-queues=1",
                  "nvme": "nvme,addr=9,serial=AOS-TEST"}[medium]
        command += ["-device", device+",drive=media,bootindex=1"]
    for slot, name, image, mode in drives:
        file = os.path.relpath(image, path).replace(",", ",,")
        if case == "io-error" and name == "data":
            (path/"inject.conf").write_text('[inject-error]\nevent = "write_aio"\nerrno = "5"\nonce = "on"\n', encoding="ascii")
            file = "blkdebug:inject.conf:" + file
        fmt = "raw"
        if name == "data" and args.key_file:
            command += ["-object", vault.secret(args.key_file)]
            fmt = "luks,key-secret=aoskey"
        command += ["-drive", f"if=none,id={name},format={fmt},readonly={mode},file={file}",
                    "-device", f"virtio-blk-pci,drive={name},addr={slot},disable-modern=on,"
                               "disable-legacy=off,queue-size=128,num-queues=1"]
    if case == "serial":
        command += ["-vga", "none"]
    if case == "gpu" or args.action == "run" and args.gpu:
        command += ["-vga", "std", "-device", "virtio-gpu-pci,id=mirror,addr=b"]
    if case == "hid" or args.action == "run" and args.usb:
        command += ["-device", "piix3-usb-uhci,id=uhci,addr=a",
                    "-device", "usb-kbd,bus=uhci.0,port=1,usb_version=1",
                    "-device", "usb-mouse,bus=uhci.0,port=2,usb_version=1"]
    if case == "xhci" or args.action == "run" and args.xhci:
        command += ["-device", "qemu-xhci,id=xhci,addr=a",
                    "-device", "usb-kbd,bus=xhci.0,port=1",
                    "-device", "usb-mouse,bus=xhci.0,port=2"]
    if args.action == "run" or case == "audio":
        command += release.audio_args("wav" if case == "audio" else args.audio)
    if case == "record":
        command += ["-audiodev", "none,id=silent", "-device", "AC97,addr=7,audiodev=silent"]
    if args.action == "run" or case in ("power", "sleep"):
        command.remove("-no-reboot")
    if args.action == "run" and s3:
        command[command.index("-monitor")+1] = "stdio"
    if case == "network" or (args.action == "run" and not args.offline):
        index = command.index("-nic")
        command[index:index+2] = ["-netdev", "user,id=u0,ipv6=off", "-device", "rtl8139,addr=8,netdev=u0"]
        if case == "network":
            command += ["-object", "filter-dump,id=trace,netdev=u0,file=network.pcap"]
    if args.action == "check":
        command += ["-display", "none"]
    files = [args.cc, path / "code.fd", path / "vars.fd", programs, data,
             *(item for item in (path / "esp").rglob("*") if item.is_file())]
    record = {"command": ["secret,id=aoskey,file=<private>" if arg.startswith("secret,id=aoskey,")
                          else arg for arg in command], "compiler": str(args.cc),
              "sha256": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}}
    (path / "boot.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return command


def qmp(conn, stream, op, **arguments):
    request = {"execute": op, "arguments": arguments}
    conn.sendall(json.dumps(request).encode() + b"\n")
    while True:
        line = stream.readline()
        if not line:
            raise RuntimeError("QMP 连接提前关闭")
        result = json.loads(line)
        if "error" in result:
            raise RuntimeError(f"{op}: {result['error']}")
        if "return" in result:
            return result["return"]


def exercise_shell(conn, stream, serial, deadline, shot, key):
    case = serial.parent.name

    def wait(marker, count=1):
        while time.monotonic() < deadline:
            if serial.read_bytes().count(b"AOS:" + marker + b"\r\n") >= count:
                return
            time.sleep(0.01)
        shot("timeout")
        regs = qmp(conn, stream, "human-monitor-command", **{"command-line": "info registers"})
        (serial.parent / "timeout-registers.txt").write_text(regs)
        raise RuntimeError(f"{case} 终端超时：{marker} 第 {count} 次，见 {serial}")

    codes = {"\x03": "home", "\x04": "end", "\x05": "delete", "\x06": "left", "|": "backslash", ">": "dot", "\t": "tab", "\x01": "up", "\x02": "down", " ": "spc", "\b": "backspace", "\n": "ret", ".": "dot",
             ",": "comma", "!": "1", "/": "slash", ":": "semicolon"}

    def send(char):
        code = codes.get(char, char.lower())
        keys = ["shift", code] if char.isupper() or char in "!:|>" else [code]
        events = [{"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": k}}}
                  for down in (True, False) for k in (keys if down else reversed(keys))]
        qmp(conn, stream, "input-send-event", events=events)

    key("f3")
    wait(b"ASHELL_VIEW")
    if case == "channel":
        for i, line in enumerate(("store", "store online.aop", "run online.user", "update yes"), 1):
            for char in line+"\n":
                send(char)
            if i < 4:
                wait(b"ASHELL_LINE", i)
            if i == 3:
                shot("store")
        return
    if case == "sleep":
        for i, command in enumerate(("write wake preserved", "sleep"), 1):
            for char in command+"\n":
                send(char)
            if i == 1:
                wait(b"ASHELL_LINE")
        # 进入 S3 可能早于第二次控制台重绘，必须以 QMP 电源状态为准。
        shot("suspend")
        while time.monotonic() < deadline:
            if qmp(conn, stream, "query-status")["status"] == "suspended":
                break
            time.sleep(.05)
        else:
            raise RuntimeError(f"未进入 S3：{serial}")
        qmp(conn, stream, "system_wakeup")
        wait(b"DESKTOP_READY", 2)
        key("f3")
        wait(b"ASHELL_VIEW", 2)
        before_read = serial.read_bytes().count(b"AOS:ASHELL_LINE\r\n")
        for char in "cat wake\n":
            send(char)
        wait(b"ASHELL_LINE", before_read + 1)
        shot("resumed")
        return
    if case == "power":
        for command in ("reboot", "shutdown"):
            for char in command + "\n":
                send(char)
            if command == "reboot":
                wait(b"DESKTOP_READY", 2)
                key("f3")
                wait(b"ASHELL_VIEW", 2)
        return
    for line, command in enumerate(SHELL_INPUT[case], 1):
        if case == "login" and command == "logout yes":
            shot("ashell" if line == 6 else "permissions")
        previous = serial.read_bytes().count(b"AOS:ASHELL_LINE\r\n")
        for char in command + "\n":
            send(char)
        if case != "login" or command not in ("lock", "logout yes"):
            wait(b"ASHELL_LINE", previous + 1)
        if case == "network" and command.startswith("https "):
            shot("tls-shell")
        if case == "bootstrap":
            shot("step"+str(line))
        if case == "compiler" and command == "run math.at":
            shot("interpreted")
        if case == "modules" and line in (1, 5, 6, 8):
            shot(f"line{line}")
        if case == "login" and command in ("lock", "logout yes"):
            visit = {4: 2, 6: 3, 13: 4}[line]
            wait_for_lock = time.monotonic()+5
            while serial.read_bytes().count(b"LOGIN:LOCKED") < visit:
                if time.monotonic() > wait_for_lock:
                    raise RuntimeError("未锁屏")
                time.sleep(.02)
            time.sleep(.2)
            shot("locked" if visit == 2 else f"switch{visit}")
            if visit == 4:
                key("tab")
            for char in ("firstsecretx\n" if visit == 3 else "secondsecret\n"):
                send(char)
            while serial.read_bytes().count(b"LOGIN:UID=") < visit:
                if time.monotonic() > deadline:
                    raise RuntimeError("未解锁")
                time.sleep(.02)
            if visit > 2:
                while serial.read_bytes().count(b"LOGIN:BEGIN") < visit-2:
                    if time.monotonic() > deadline:
                        raise RuntimeError("登录后未重建会话")
                    time.sleep(.02)
            time.sleep(.4)
            key("f3")
            wait(b"ASHELL_VIEW", visit)
            shot(("locked-session", "first-session", "second-session")[visit-2])
        if case == "audio" and command.startswith(("play", "mix")):
            time.sleep(.50)
        if case == "apps" and command in ("write result fail", "run calc.at", "run invalid.at"):
            shot({ "write result fail":"readonly", "run calc.at":"calc", "run invalid.at":"invalid"}[command])
    shot("switched" if case == "login" else "ashell")
    key("esc")
    wait(b"SYSTEM_VIEW")
    if case == "login":
        return
    if case == "network":
        key("f4")
        wait(b"WINDOW_VIEW")
        keys, _, _, _, capture = desktop_check.controls(conn, stream, serial, deadline, shot, qmp, read_frame)
        keys("8", "b")
        capture("address", "HTTP / Text")
        port = SHELL_INPUT[case][-1].split()[-1]
        for char in f"10.0.2.2:{port}/test\n":
            send(char)
        marker = "AOS " + (serial.parent/"marker").read_text()
        capture("browser", marker)
        capture("link", "/next")
        keys("end")
        capture("next-page", "Next visit 1")
        keys("left")
        capture("history-back", marker)
        keys("right")
        capture("history-forward", "Next visit 2")
        keys("home")
        capture("reload", "Next visit 3")
        for url, name, expected in getattr(network_check, "tls_probes", ()):
            keys("delete")
            for char in url+"\n":
                send(char)
            capture(name+"-url", url)
            capture(name, expected)
        key("esc")
        wait(b"SYSTEM_VIEW", 2)
        return
    key("f3")
    wait(b"ASHELL_VIEW", 2)
    shot("reopened")
    key("esc")
    wait(b"SYSTEM_VIEW", 2)


def observe_boot(conn, stream, serial, deadline, graphics):
    def shot(name):
        qmp(conn, stream, "screendump", filename=name + ".png", format="png")
        qmp(conn, stream, "screendump", filename=name + ".ppm")

    def key(name):
        qmp(conn, stream, "send-key", keys=[{"type": "qcode", "data": name}], **{"hold-time": 50})

    first = system_at = tasks_at = None
    login_step = 0
    moved = marked = desktop = system = logs = tasks = opened = False
    while time.monotonic() < deadline:
        text = serial.read_bytes() if serial.exists() else b""
        if serial.parent.name == "login" and login_step < 2:
            if login_step == 0 and b"LOGIN:LOCKED" in text:
                time.sleep(.15)
                shot("login")
                desktop_check.controls(conn, stream, serial, deadline, shot, qmp, read_frame)[0](
                    "tab", *"firstsecretx", "ret")
                login_step = 1
            if login_step == 1 and b"LOGIN:DENIED" in text:
                time.sleep(1.3)
                shot("denied")
                desktop_check.controls(conn, stream, serial, deadline, shot, qmp, read_frame)[0](
                    *"secondsecret", "ret")
                login_step = 2
        if text.endswith(b"\n") and (b"AOS:BOOT_FAILED:" in text or b"AOS:KERNEL_FAILED:" in text):
            if graphics:
                shot("screen")
            return
        if not graphics and b"AOS:HALTED\r\n" in text:
            return
        if graphics and b"AOS:GOP_READY\r\n" in text:
            if first is None:
                shot("orbit")
                first = time.monotonic()
            elif not moved and time.monotonic() - first >= 0.23:
                shot("orbit-later")
                moved = True
            if not marked and b"AOS:SPLASH_OK\r\n" in text:
                shot("before-nmi" if serial.parent.name == "nmi" else "screen")
                marked = True
            if not desktop and b"AOS:DESKTOP_READY\r\n" in text:
                shot("desktop")
                if serial.parent.name == "gpu":
                    for fmt in ("png", "ppm"):
                        qmp(conn, stream, "screendump", filename="mirror."+fmt, format=fmt, device="mirror", head=0)
                if serial.parent.name in ("hid", "xhci"):
                    qmp(conn, stream, "input-send-event", events=[
                        {"type":"rel", "data":{"axis":"x", "value":56}},
                        {"type":"rel", "data":{"axis":"y", "value":24}}])
                    time.sleep(.25)
                    shot("mouse")
                desktop = True
                key("esc")
            if not system and b"AOS:SYSTEM_READY\r\n" in text:
                shot("system")
                if serial.parent.name == "gpu":
                    qmp(conn, stream, "screendump", filename="blank.ppm", format="ppm", device="mirror", head=0)
                system = True
                if serial.parent.name == "nmi":
                    qmp(conn, stream, "inject-nmi")
                elif serial.parent.name == "windows":
                    window_check.exercise(conn, stream, serial, deadline, shot, key, qmp)
                    return
                elif serial.parent.name == "workspace":
                    workspace_check.exercise(conn, stream, serial, deadline, shot, qmp, read_frame)
                    return
                elif serial.parent.name in ("tools", "studio"):
                    utility_check.exercise(conn, stream, serial, deadline, shot, qmp, read_frame)
                    return
                elif serial.parent.name in ("panels", "panels-restore"):
                    desktop_check.clients(conn, stream, serial, deadline, shot, qmp, read_frame)
                    return
                elif serial.parent.name in desktop_check.CASES:
                    desktop_check.exercise(conn, stream, serial, deadline, shot, qmp, read_frame)
                    return
                elif serial.parent.name in dock_check.CASES:
                    dock_check.exercise(conn, stream, serial, deadline, shot, qmp, read_frame)
                    return
                elif serial.parent.name in ime_check.CASES:
                    ime_check.exercise(conn, stream, serial, deadline, shot, qmp, read_frame)
                    return
                elif serial.parent.name in SHELL_CASES or serial.parent.name in ("power", "sleep", "channel"):
                    exercise_shell(conn, stream, serial, deadline, shot, key)
                    return
                else:
                    system_at = time.monotonic()
            if system_at is not None and time.monotonic() - system_at >= 1.2:
                qmp(conn, stream, "screendump", filename="later.ppm")
                system_at = None
                key("f1")
            if not logs and b"AOS:LOG_VIEW\r\n" in text:
                shot("logs")
                logs = True
                key("esc")
            if not opened and b"AOS:SYSTEM_VIEW\r\n" in text:
                opened = True
                key("f2")
            if not tasks and b"AOS:PROCESS_VIEW=" in text:
                shot("processes")
                tasks_at = time.monotonic()
                tasks = True
            if tasks_at is not None and time.monotonic() - tasks_at >= 1.3:
                shot("processes-later")
                tasks_at = None
                key("esc")
            if text.count(b"AOS:SYSTEM_VIEW\r\n") == 2:
                qmp(conn, stream, "screendump", filename="returned.ppm")
                return
        time.sleep(0.015)
    if graphics:
        qmp(conn, stream, "screendump", filename="timeout.png", format="png")


def capture(path, command, timeout, graphics):
    serial = path / "serial.log"
    deadline = time.monotonic() + timeout
    with socket.socket() as listener, (path / "qemu.log").open("wb") as log:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(min(timeout, 10))
        args = [*command, "-qmp", f"tcp:127.0.0.1:{listener.getsockname()[1]}"]
        vm = subprocess.Popen(args, cwd=path, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(8)
                greeting = json.loads(stream.readline())
                if "QMP" not in greeting:
                    raise RuntimeError("QMP 握手失败")
                qmp(conn, stream, "qmp_capabilities")
                observe_boot(conn, stream, serial, deadline, graphics)
                if path.name in ("power", "channel"):
                    if vm.wait(timeout=8) != 0:
                        raise RuntimeError("虚拟机关机异常")
                    return serial.read_text(encoding="ascii", errors="replace")
                if vm.poll() is not None:
                    raise RuntimeError(f"QEMU 过早退出：{path}")
                for _ in range(8):
                    regs = qmp(conn, stream, "human-monitor-command", **{"command-line": "info registers"})
                    if "HLT=1" in regs:
                        break
                    time.sleep(0.003)
                (path / "registers.txt").write_text(regs, encoding="utf-8")
                qmp(conn, stream, "quit")
                vm.wait(timeout=8)
        finally:
            if vm.poll() is None:
                vm.kill()
                vm.wait()
    if not serial.exists():
        raise RuntimeError(f"没有串口输出，请检查 {path / 'qemu.log'}")
    return serial.read_text(encoding="ascii", errors="replace")


def desktop_mask(frame):
    import numpy as np
    if not hasattr(desktop_mask, "lut"):
        lut = np.zeros(1 << 24, dtype=np.uint8)
        for i in range(256):
            lut[i*0x010101] = i
        for i in range(16):
            lut[0x151c2b+i*0x0f0e0e] = lut[0xf6f8fc-i*0x0f0e0d] = i*17
            lut[0x20192f+i*0x0e0e0d] = lut[0xf2faf7-i*0x0f0d0d] = i*17
        lut[0x64caff] = lut[0x2068c4] = 210
        lut[0x39475f] = lut[0xc3cee0] = 80
        desktop_mask.lut = lut
    rgb = np.frombuffer(frame, dtype=np.uint8).reshape(-1, 3)
    packed = rgb @ np.array([65536, 256, 1], dtype=np.uint32)
    return desktop_mask.lut[packed].tobytes()


def read_frame(ppm, allow_empty=False):
    with ppm.open("rb") as src:
        if src.readline().strip() != b"P6":
            raise ValueError("QEMU 屏幕格式错误")
        width, height = map(int, src.readline().split())
        if src.readline().strip() != b"255":
            raise ValueError("需要 RGB8 显卡输出")
        frame = src.read()
    if len(frame) != width * height * 3:
        raise ValueError("屏幕截图长度错误")

    gray = frame[::3]
    if not gray == frame[1::3] == frame[2::3]:
        if ppm.stem in ("screen", "orbit", "orbit-later", "blank"):
            raise RuntimeError(f"应为灰度画面：{ppm}")
        gray = desktop_mask(frame)
    if not allow_empty and max(gray) != 255:
        raise RuntimeError(f"画面非黑白或缺少白色前景：{ppm}")
    return width, height, gray


def dots(gray, width, cy):
    # 独立测量小球的亮区中心，不依赖动画使用的相位表和目标坐标。
    points = {(x, y) for y in range(-32, 32) for x in range(-32, 32)
              if gray[(cy + y) * width + width // 2 + x] > 180}
    centers = []
    while points:
        blob = [points.pop()]
        for x, y in blob:
            for neighbor in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                if neighbor in points:
                    points.remove(neighbor)
                    blob.append(neighbor)
        if not 10 <= len(blob) <= 28:
            raise ValueError(f"小球形状错误：{len(blob)} 像素")
        centers.append(tuple(sum(axis)/len(blob) for axis in zip(*blob)))
    if len(centers) != 13:
        raise ValueError(f"预期 13 颗小球，实际 {len(centers)}")
    return centers


def check_screen(path, failed):
    width, height, screen = read_frame(path / "screen.ppm")
    mid = height // 3 if height < 360 else height * 43 // 100
    cy = mid + (76 if height < 360 else 104)
    if screen[(mid-42)*width:(mid+42)*width].count(255) < 6000:
        raise ValueError("缺少白色 AOS 标识")
    if any(screen[:(mid-42)*width]) or any(screen[(cy+66 if failed else cy+32)*width:]):
        raise ValueError("标识和小球之外应为纯黑背景")
    orbits = []
    for name in ("orbit", "orbit-later"):
        _, _, frame = read_frame(path / (name + ".ppm"))
        centers = dots(frame, width, cy)
        if not all(21**2 < x*x+y*y < 25**2 for x, y in centers):
            raise ValueError("加载时小球未沿圆周排列")
        orbits.append(set(centers))
    if orbits[0] == orbits[1]:
        raise ValueError("两次采样之间小球未移动")
    mark = dots(screen, width, cy)
    if failed:
        if not (all(abs(abs(x)-abs(y)) < 1 for x, y in mark)
                and sum(x*y > 1 for x, y in mark) == 6
                and any(screen[(cy+32)*width:])):
            raise ValueError("失败时未显示点阵叉和错误原因")
    else:
        ys = [y for x, y in sorted(mark)]
        tip = ys.index(max(ys))
        if not (2 < tip < 6 and ys[-1] < ys[0] < ys[tip]
                and ys[:tip] == sorted(ys[:tip]) and ys[tip:] == sorted(ys[tip:], reverse=True)):
            raise ValueError("成功时未显示点阵勾")
        _, _, system = read_frame(path / "system.ppm")
        _, _, later = read_frame(path / "later.ppm")
        _, _, logs = read_frame(path / "logs.ppm")
        _, _, tasks = read_frame(path / "processes.ppm")
        _, _, updated = read_frame(path / "processes-later.ppm")
        _, _, returned = read_frame(path / "returned.ppm")
        top = height // 2 - 86 if height >= 320 else 34

        def static(frame):
            return frame[:top*width] + frame[(top+64)*width:]

        if system == later or static(system) != static(later):
            raise ValueError("运行时间未变化或时钟刷新影响其它区域")
        if system == screen or static(system) == static(logs) or static(system) != static(returned):
            raise ValueError("系统首屏或 F1 / Esc 日志切换异常")
        if tasks == logs or tasks == updated or tasks == system:
            raise ValueError("F2 进程页未显示或消息计数未变化")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()


def check_kernel(path, kernel, stack, addresses, regs, case):
    cpu = {k: int(v, 16) for k, v in re.findall(
        r"(RIP|RSP|RFL|CR0|CR3|GDT|IDT|EFER)=\s*([0-9a-fA-F]+)", regs)}
    values = {key: int(value, 16) for key, value in addresses.items()}
    base, end = kernel.base, kernel.base + kernel.size
    idle = "HLT=1" in regs
    command = json.loads((path/"boot.json").read_text())["command"]
    if not idle and command[command.index("-accel")+1] == "whpx" and base+2 <= cpu["RIP"] < end:
        # WHPX 的 HMP 快照可能不反映虚拟处理器的 halted 位。检查真实停机指令。
        off = kernel.offset(cpu["RIP"]-base-1)
        idle = kernel.data[off] == 0xf4
    if not (base != kernel.preferred and base <= cpu["RIP"] < end
            and stack <= cpu["RSP"] < stack + 65536 and idle
            and bool(cpu["RFL"] & 512) == (case not in ("serial", "nmi"))):
        raise RuntimeError(f"内核执行位置、栈或空闲状态异常：{path}")
    if not (base <= cpu["GDT"] < end and base <= cpu["IDT"] < end
            and cpu["CR3"] == values["CR3"] != 0 and cpu["CR3"] % 4096 == 0
            and cpu["CR0"] & 0x10000 and cpu["EFER"] & 0x800
            and 0 < values["FREE_PAGES"] < values["POOL_PAGES"] <= 256 * 256):
        raise RuntimeError(f"描述符、页表权限或页计数异常：{path}")
    source = kernel.resolve(values["PROBE_PC"])
    if "probe_unmapped" not in source or "traps.at:" not in source:
        raise RuntimeError(f"缺页自检未定位到预期源码：{source}")
    if case == "nmi":
        if not (values["TRAP_VECTOR"] == 2 and values["TRAP_ERROR"] == 0 and
                stack <= values["TRAP_SP"] < stack + 65536 and base <= values["TRAP_PC"] < end):
            raise RuntimeError(f"NMI 现场异常：{path}")
        source += "\n" + kernel.resolve(values["TRAP_PC"])
    (path / "trace.txt").write_text(source, encoding="utf-8")


def check_users(work, path, events, addresses, regs, case):
    values = {key: int(value, 16) for key, value in addresses.items()}
    roots = {int(e.split("=")[1], 16) for e in events if e.startswith("USER_ROOT=")}
    if not (len(roots) == len(user_images.PROGRAMS) and values["CR3"] not in roots
            and all(r != 0 and r % 4096 == 0 for r in roots)
            and values["USER_CS"] == 0x23 and re.search(r"TR\s*=0028\b", regs)):
        raise RuntimeError("进程页表、用户代码段或任务状态段异常")
    if not (values["USER_FAULT_PID"] == 3 and values["USER_VECTOR"] == 14
            and values["USER_ADDRESS"] == user_images.BASE + 0x3f7000
            and all(int(e.split("=")[1], 16) >= 14 for e in events if e.startswith("RECLAIMED="))
            and values["PREEMPTIONS"] > 0
            and values["IPC_ROUNDS"] >= 2):
        raise RuntimeError("用户态抢占、故障隔离、回收或 IPC 检查失败")
    source = Image(work / "check.user").resolve(values["USER_FAULT_PC"])
    if "check_main" not in source or "check.at:" not in source:
        raise RuntimeError(f"用户故障定位错误：{source}")
    (path / "user-trace.txt").write_text(source, encoding="utf-8")
    if case == "normal" and not (values["IPC_ROUNDS"] < values["PROCESS_VIEW"]
                                 < values["PROCESS_ROUNDS"]):
        raise RuntimeError("启动后用户进程未继续交换消息")


def check_shell(path, case):
    width, height, frame = read_frame(path / "ashell.ppm")
    if case == "io-error":
        text = (path/"serial.log").read_text()
        if not all(x in text for x in ("DISK:VIRTIO_RESPONSE", "DISK:OP=0x0000000000000001", "FS:BODY_WRITE")):
            raise RuntimeError("缺少磁盘写入故障诊断")
        window_check.text_position(frame, width, "Operation failed")
        if data_volume.entries((path/"data.raw").read_bytes()):
            raise RuntimeError("写失败后仍然发布了文件")
        return
    if case == "terminal":
        files = data_volume.entries((path/"data.raw").read_bytes())
        if files[b"report"][0] != b"BLUE\nRed\n" or files[b"result"][0] != b"blue\n":
            raise RuntimeError("管道或重定向结果不正确")
        for label in ("echo alphabeta", "echo draftok", "Expected grep TEXT",
                      "Invalid pipeline", "Expected one output file"):
            window_check.text_position(frame, width, label)
        return
    if case.startswith("vault"):
        window_check.text_position(frame, width, "confidentialmarker")
        return
    if case == "integrity":
        window_check.text_position(frame, width, "File checksum mismatch")
        window_check.text_position(frame, width, "intact")
        return
    if case == "bootstrap":
        result = (path/"result.txt").read_text()
        window_check.text_position(frame, width, result)
        entries = data_volume.entries((path/"data.raw").read_bytes())
        seed, second, third, final = [entries[k+b".user"][0] for k in (b"seed", b"second", b"third", b"final")]
        if seed == second or second != third or third == final:
            raise RuntimeError("来宾编译器未收敛")
        (path/"bootstrap.json").write_text(json.dumps({k.decode(): release.sha(v[0]) for k, v in entries.items()},
                                                      indent=2))
        return
    if case == "multicore":
        window_check.text_position(frame, width, "User cores: 1 -> 0")
        window_check.text_position(frame, width, "Joined 2 threads: 256")
        log = (path/"serial.log").read_text()
        if log.count("THREAD:FREE=") != 4 or "SMP:USER=0x0000000000000007" not in log:
            raise RuntimeError("线程未在 AP 执行或回收数不符")
        return
    if case == "migration":
        window_check.text_position(frame, width, "converted")
        restored = data_volume.entries((path/"data-v2.raw").read_bytes())
        if restored != {b"old.txt": (b"converted", 0, 1), b"bin": (b"trash", 0, 1)}:
            raise ValueError("迁移卷读写错误")
        return
    if case == "packages":
        for label in ("Operation failed", "Already exists", "Access denied", "Hello from PID 6", "File not found"):
            window_check.text_position(frame, width, label)
        if list(data_volume.entries((path/"data.raw").read_bytes())) != [b"broken.aop"]:
            raise ValueError("卸载后存在残余文件")
        return
    if case == "compiler":
        for screenshot in ("interpreted", "ashell"):
            window_check.text_position(read_frame(path / (screenshot+".ppm"))[2], width, "total 55")
        for label in ("Built native x64 application", "native 42 -3 5 1",
                      "Division by zero", "Expression too deep"):
            window_check.text_position(frame, width, label)
        entries = data_volume.entries((path/"data.raw").read_bytes())
        if b"math.at" in entries or b"deep.user" in entries or not entries[b"math.user"][0].startswith(b"MZ"):
            raise RuntimeError("原生编译结果错误")
        return
    if case == "modules":
        for n in (1, 5, 6, 8):
            image = read_frame(path/f"line{n}.ppm")[2]
            label = "linked 720 42 4294967301 18446744073709551615" if n <= 5 else "Array index out of bounds"
            window_check.text_position(image, width, label)
        for label in ("Integer overflow", "Missing return", "Cyclic import"):
            window_check.text_position(frame, width, label)
        files = data_volume.entries((path/"data.raw").read_bytes())
        if ({name for name in files if name.endswith(b".user")} != {b"src/main.user", b"bounds.user"} or
                any(files[name][1] != 8 for name in (b"src/main.at", b"src/lib.at"))):
            raise RuntimeError("模块编译输出或源码隔离错误")
        return
    if case.partition("-")[0] in MEDIA_CASES:
        window_check.text_position(frame, width, "fromdisk")
        return
    if case == "login":
        for name, text in (("login", "alice"), ("denied", "Access denied"), ("locked", "bob"),
                           ("ashell", "UID 2"), ("ashell", "Access denied"), ("ashell", "publicdata"),
                           ("permissions", "UID 1"), ("permissions", "ownerdata"),
                           ("permissions", "Owner 1 private 2:r"), ("switched", "UID 2"),
                           ("switched", "readable"), ("switched", "Access denied"), ("switched", "changed")):
            window_check.text_position(read_frame(path / (name + ".ppm"))[2], width, text)
        if (read_frame(path/"first-session.ppm") != read_frame(path/"second-session.ppm") or
                (path/"serial.log").read_bytes().count(b"AOS:EFI_ENTRY") != 1):
            raise RuntimeError("切换账户后未重建干净终端或重新进入固件")
        files = data_volume.entries((path/"data.raw").read_bytes())
        if (files[b"private.txt"] != (b"changed", 4 | 3 << 10, 1) or
                files[b"folder/doc"][0] != b"readable" or b"folder/new" in files):
            raise RuntimeError("读写授权或上级目录权限未生效")
        return
    if case == "network":
        if hasattr(network_check,"tls_token"):
            frame=read_frame(path/"tls-shell.ppm")[2]
            window_check.text_position(frame,width,network_check.tls_token)
        for line in ("IPv4 10.0.2.15 gateway 10.0.2.2 DNS 10.0.2.3", "192.0.2.73",
                     "Download failed", "Downloaded", "Hello from PID 6",
                     "HTTP/1.1 200", "AOS " + (path / "marker").read_text()+" & OK"):
            window_check.text_position(read_frame(path/"ashell.ppm")[2] if line.startswith("AOS ") else frame, width, line)
        return
    if case == "record":
        audio, flags, uid = data_volume.entries((path/"data.raw").read_bytes())[b"voice.wav"]
        with wave.open(io.BytesIO(audio)) as src:
            if ((src.getframerate(), src.getnchannels(), src.getsampwidth(), src.getnframes())
                    != (48000, 2, 2, 24000) or any(src.readframes(24000)) or (flags, uid) != (4, 1)):
                raise RuntimeError("虚拟静音输入或保存格式异常")
        return
    if case == "audio":
        window_check.text_position(frame, width, "30% muted")
        recording = bytearray((path/"out.wav").read_bytes())
        # 部分 QEMU Windows 构建在 QMP quit 后没有回填 RIFF 和 data 长度。
        if (recording[:8] == b"RIFF\0\0\0\0" and recording[8:16] == b"WAVEfmt " and
                recording[36:44] == b"data\0\0\0\0" and len(recording) % 4 == 0):
            struct.pack_into("<I", recording, 4, len(recording)-8)
            struct.pack_into("<I", recording, 40, len(recording)-44)
            (path/"playback.wav").write_bytes(recording)
        with wave.open(io.BytesIO(recording)) as src:
            if (src.getframerate(), src.getnchannels(), src.getsampwidth()) != (48000, 2, 2):
                raise RuntimeError("录音格式错误")
            samples = array("h", src.readframes(src.getnframes()))[::2]
        peaks = [max(map(abs, samples[i:i+480])) for i in range(0, len(samples), 480)]
        groups = []
        for i, amplitude in enumerate(peaks):
            if amplitude < 100:
                continue
            if not groups or i - groups[-1][-1] > 3:
                groups.append([])
            groups[-1].append(i)
        levels = [max(peaks[i] for i in group) for group in groups]
        if not (len(groups) == 6 and levels[0] > 9000 and 2000 < levels[1] < 5000
                and abs(levels[3]+levels[4]-levels[5]) < 5
                and 7900 < levels[3] < 8400 and 16000 < levels[4] < 17500
                and 800 < levels[2] < 1900 and groups[2][0]-groups[1][-1] > 50):
            raise RuntimeError(f"播放、衰减或静音异常：{levels}")
        print("AC97:", levels, flush=True)
        return
    if case == "apps":
        for shot, label in (("readonly", "Access denied"), ("calc", "Hello from PID 6"),
                            ("calc", "Joined 2 threads: 256"), ("calc", "answer 42"), ("invalid", "Division by zero"),
                            ("ashell", "6 sample.user")):
            window_check.text_position(read_frame(path / (shot+".ppm"))[2], width, label)
        items = data_volume.entries((path / "data.raw").read_bytes())
        if (items.get(b"demo/note") != (b"helloworld", 0, 1) or b"demo/clone" in items or
                items.get(b"result") != (b"z"*70000, 2, 1) or len(items[b"big.arl"][0]) >= 1000):
            raise RuntimeError("目录操作、只读或压缩结果错误")
        return
    if read_frame(path / "reopened.ppm") != (width, height, frame):
        raise RuntimeError("Esc / F3 切换后终端显示发生变化")
    # 在实际截图中识别整行回显。重启后键盘只输入文件名，不输入预期正文。
    masks = boot_font.rasterize(boot_font.CHARS, 16, 20, "Consolas", 16, 400)
    left = min(height // 16, 40)
    rows = range(left + 56, height - 20, 26)

    def displayed(line):
        def match(top):
            for i, char in enumerate(line + " "):
                x = left + 10 * i
                first = boot_font.CHARS.index(char) * 20
                for y, mask in enumerate(masks[first:first+20]):
                    offset = (top + y) * width + x
                    if any(frame[offset+j] != (mask >> (4*(j+3)) & 15)*17 for j in range(1, 9)):
                        return False
            return True
        return any(match(top) for top in rows)

    expected = ["note.txt", "todo.txt", "Hello, AOS!"]
    if case == "persist":
        expected += ["Saved", "ls                 List files"]
    else:
        expected += ["reboot", "File not found", "Invalid name"]
    for line in expected:
        if not displayed(line):
            raise RuntimeError(f"终端截图缺少 {line!r}：{path}")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()


def verify_documents(raw):
    files = {k: data for k, (data, flags, _) in data_volume.entries(raw).items() if not flags}
    if files != {b"note.txt": b"Hello, AOS!", b"todo.txt": b"reboot"}:
        raise ValueError(f"关机后数据盘内容错误：{files}")


def verify(work, path, case, text):
    if case == "sleep":
        if (not re.search(r"POWER:SUSPENDING.*POWER:WAKE.*POWER:RESUMED.*AOS:FILE_READ", text, re.S) or "FAILED:" in text or text.count("AOS:EFI_ENTRY") != 1
                or text.count("AOS:FILE_READ") != 1):
            raise RuntimeError(f"S3 唤醒失败：{path}")
        width, _, frame = read_frame(path/"resumed.ppm")
        for label in ("write wake preserved", "cat wake", "preserved"):
            window_check.text_position(frame, width, label)
        print("sleep: S3 + resume OK", flush=True)
        return
    if case == "power":
        if text.count("AOS:DESKTOP_READY") != 2 or "FAILED:" in text or not re.search(
                r"POWER:0x0+2.*AOS:EFI_ENTRY.*POWER:0x0+1", text, re.S):
            raise RuntimeError(f"复位或关机未生效：{path}")
        print("power: RESET + S5 OK", flush=True)
        return
    events = re.findall(r"AOS:([^\r\n]+)", text)
    expected = ["EFI_ENTRY", "SERIAL_ONLY" if case == "serial" else "GOP_READY", "KERNEL_OPEN"]
    boot_failed = case in ("missing", "bad-section", "bad-reloc")
    failed = boot_failed or case in ("bad-fs", "bad-program")
    if boot_failed:
        expected.append("BOOT_FAILED:KERNEL_OPEN" if case == "missing" else "BOOT_FAILED:KERNEL_IMAGE")
    else:
        expected += ["KERNEL_LOADED", "IMAGE_BASE", "STACK_BASE", "EXIT_BOOT_SERVICES",
                     "BOOT_SERVICES_EXITED", "KERNEL_ENTRY", "STACK_OK", "MEMORY_MAP_OK"]
        if case != "serial":
            expected.append("FRAMEBUFFER_OK")
        expected += ["IDT_OK", "PAGES_OK", "POOL_PAGES", "CR3", "PAGING_OK", "PROBE_PC",
                     "FAULT_TEST_OK", "HEAP_OK", "TIMER_OK", "BLOCK_OK"]
        if case == "bad-fs":
            expected += ["KERNEL_FAILED:DISK"]
        else:
            expected += ["FS_OK"] + ["USER_ROOT"] * 3
            if case == "bad-program":
                expected += ["BAD_PROGRAM", "KERNEL_FAILED:USERS"]
                if "BAD_PROGRAM=0x0000000000000004" not in events:
                    raise RuntimeError("损坏的 Ashell 未在装载时被拒绝")
    if not failed:
        expected += ["USER_ROOT"] * (len(user_images.PROGRAMS)-3)
        expected += ["USER_FAULT_PID", "USER_FAULT_PC", "USER_VECTOR", "USER_ADDRESS",
                     "RECLAIMED", "USER_CS", "PREEMPTIONS", "IPC_ROUNDS", "ASHELL_READY",
                     "WINDOWS_READY", "USER_MODE_OK",
                     "ISOLATION_OK", "IPC_OK", "FREE_PAGES", "KERNEL_READY"]
        if case == "serial":
            expected.append("HALTED")
        else:
            expected += ["SPLASH_OK", "DESKTOP_READY", "SYSTEM_READY"]
        if case == "nmi":
            expected += ["TRAP_VECTOR", "TRAP_ERROR",
                         "TRAP_PC", "TRAP_SP", "KERNEL_FAILED:TRAP"]
        elif case == "windows":
            expected += ["WINDOW_VIEW", "SYSTEM_VIEW"] * 2
        elif case == "workspace":
            expected += ["WINDOW_VIEW", "FILE_WRITE", "FILE_READ", "FILE_READ", "FILE_READ", "SYSTEM_VIEW"]
        elif case == "studio":
            expected += ["WINDOW_VIEW"] + ["SPAWN", "FILE_READ", "RECLAIMED"]*2
            expected += ["SPAWN", "RECLAIMED", "SYSTEM_VIEW"]
        elif case == "tools":
            expected += ["WINDOW_VIEW", "FILE_WRITE", "TRASH", "SYSTEM_VIEW"]
        elif case in ("panels", "panels-restore"):
            expected += ["WINDOW_VIEW", "SPAWN", "RECLAIMED", "SYSTEM_VIEW"]
        elif case in desktop_check.CASES:
            expected += ["WINDOW_VIEW", *desktop_check.CASES[case], "SYSTEM_VIEW"]
        elif case in dock_check.CASES:
            expected += ["WINDOW_VIEW", "SYSTEM_VIEW"] * (2 if case == "dock" else 1)
        elif case in ime_check.CASES:
            expected += ["WINDOW_VIEW", *ime_check.CASES[case], "SYSTEM_VIEW"]
        elif case in SHELL_CASES:
            expected += ["ASHELL_VIEW"]
            if case.partition("-")[0] in (*MEDIA_CASES, "vault"):
                if not case.endswith("-read"):
                    expected += ["FILE_WRITE", "ASHELL_LINE"]
                expected += ["FILE_READ", "ASHELL_LINE"]
            elif case == "migration":
                expected += ["FILE_READ", "ASHELL_LINE", "ASHELL_LINE", "RESTORE", "ASHELL_LINE",
                             "FILE_READ", "ASHELL_LINE"]
            elif case == "login":
                for line in SHELL_INPUT[case]:
                    if line.startswith("start "):
                        expected.append("SPAWN")
                    if line.startswith("cat ") and line != "cat private.txt" or (
                            line == "cat private.txt" and expected.count("ASHELL_VIEW") > 2):
                        expected.append("FILE_READ")
                    if line == "write private.txt changed":
                        expected.append("FILE_WRITE")
                    if line in ("lock", "logout yes"):
                        # 锁屏有时早于控制台重绘；其余命令仍须逐行匹配。
                        if events[len(expected):len(expected)+1] == ["ASHELL_LINE"]:
                            expected.append("ASHELL_LINE")
                        expected.append("ASHELL_VIEW")
                        if line == "lock" and events[len(expected):len(expected)+1] == ["ASHELL_LINE"]:
                            expected.append("ASHELL_LINE")
                    else:
                        expected.append("ASHELL_LINE")
                expected.append("SYSTEM_VIEW")
            elif case == "integrity":
                expected += ["ASHELL_LINE", "ASHELL_LINE", "FILE_READ", "ASHELL_LINE"]
            elif case == "terminal":
                expected += ["ASHELL_LINE"] * 4 + ["FILE_WRITE", "ASHELL_LINE", "ASHELL_LINE",
                    "FILE_READ", "FILE_WRITE"] + ["ASHELL_LINE"] * 5
            elif case in ("audio", "record", "io-error"):
                expected += ["ASHELL_LINE"] * len(SHELL_INPUT[case])
            elif case in ("apps", "compiler", "modules", "packages", "network", "multicore", "bootstrap"):
                for line in SHELL_INPUT[case]:
                    if line == "write note hello":
                        expected += ["FILE_WRITE"]
                    if line.startswith("rm "):
                        expected += ["TRASH"]
                    if line.startswith(("start ", "run ", "compile ")):
                        expected += ["SPAWN"]
                    if line == "kill 6":
                        expected += ["RECLAIMED"]
                    if line.startswith(("run ", "compile ")):
                        if line.endswith(".at") or line.startswith("compile "):
                            expected += ["FILE_READ"]
                            if line.endswith("src/main.at"):
                                expected += ["FILE_READ"]
                        expected += ["RECLAIMED"]
                    expected += ["ASHELL_LINE"]
            elif case == "persist":
                expected += ["ASHELL_LINE"] + ["FILE_WRITE", "ASHELL_LINE"] * 3
                expected += ["ASHELL_LINE", "FILE_READ", "ASHELL_LINE"]
            else:
                expected += ["ASHELL_LINE"] + ["FILE_READ", "ASHELL_LINE"] * 2
                expected += ["ASHELL_LINE"] * 2
            if case == "network":
                expected += ["SYSTEM_VIEW", "WINDOW_VIEW", "SYSTEM_VIEW"]
            elif case != "login":
                expected += ["SYSTEM_VIEW", "ASHELL_VIEW", "SYSTEM_VIEW"]
        elif case in ("normal", "hd", "smp", "hid", "xhci", "gpu"):
            expected += ["LOG_VIEW", "SYSTEM_VIEW",
                         "PROCESS_VIEW", "PROCESS_ROUNDS", "SYSTEM_VIEW"]
    if [e.partition("=")[0] for e in events] != expected:
        raise RuntimeError(f"{case} 启动顺序错误或超时：{path}\n{text[-720:]}")
    if not failed:
        addresses = dict(e.split("=") for e in events if "=" in e)
        base = int(addresses["IMAGE_BASE"], 16)
        stack = int(addresses["STACK_BASE"], 16)
        kernel = Image(work / "KERNEL.SYS", base)
        regs = (path / "registers.txt").read_text(encoding="utf-8")
        check_kernel(path, kernel, stack, addresses, regs, case)
        check_users(work, path, events, addresses, regs, case)
    if case == "smp" and ("SMP:AP=0x0000000000000001" not in text or "SMP:FRAME_OK" not in text):
        raise RuntimeError(f"辅助核心未完成合成：{path}")
    if case in ("hid", "xhci"):
        bus = "XHCI" if case == "xhci" else "USB"
        counts = re.findall(r"USB:EVENTS=0x([a-fA-F0-9]+)", text)
        if (f"{bus}:HID=0x0000000000000021" not in text or not counts or int(counts[-1], 16) < 6 or
                read_frame(path/"desktop.ppm")[2] == read_frame(path/"mouse.ppm")[2]):
            raise RuntimeError(f"未收到 USB 键鼠输入：{path}")
    if case == "hd":
        width, height, frame = read_frame(path / "desktop.ppm")
        if (width, height) != (1920, 1080):
            raise RuntimeError(f"GOP 模式错误：{width}×{height}")
        window_check.text_position(frame, width, "我的电脑", True)
    if case == "gpu":
        if ("GPU:SCANOUT" not in text or (path/"desktop.ppm").read_bytes() != (path/"mirror.ppm").read_bytes() or
                any(read_frame(path/"blank.ppm", allow_empty=True)[2])):
            raise RuntimeError(f"VirtIO GPU 输出与桌面不同或未清屏：{path}")
    if case in ("panels", "panels-restore"):
        width, _, pixels = read_frame(path/"running.ppm")
        window_check.text_position(pixels, width, "Add one")
    elif case == "workspace":
        workspace_check.verify(path)
    elif case in ("tools", "studio"):
        utility_check.verify(path, read_frame)
    elif case in desktop_check.CASES:
        desktop_check.verify(path, read_frame)
    elif case in dock_check.CASES:
        dock_check.verify(path, read_frame)
    elif case in ime_check.CASES:
        ime_check.verify(path, read_frame)
    elif case == "windows":
        window_check.verify(path, read_frame)
    elif case in SHELL_CASES:
        check_shell(path, case)
    elif case != "serial":
        check_screen(path, failed or case == "nmi")
    print(f"{case}: {events[-1]} OK", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("build", "run", "check"))
    cli.add_argument("--cc", type=Path, default=CC)
    local = BUILD / "qemu/qemu-system-x86_64.exe"
    cli.add_argument("--qemu", type=Path, default=local if local.exists() else shutil.which("qemu-system-x86_64"))
    cli.add_argument("--code", type=Path)
    cli.add_argument("--vars", type=Path)
    cli.add_argument("--timeout", type=int, default=45)
    cli.add_argument("--accel", choices=("tcg", "whpx"), default="tcg")
    cli.add_argument("--offline", action="store_true", help="日常运行不接入用户态 NAT")
    cli.add_argument("--audio", choices=("sdl", "dsound", "wav", "off"), default="sdl")
    cli.add_argument("--data", type=Path, help="run 使用的 AOSFS 数据盘文件")
    cli.add_argument("--key-file", type=Path, help="run 使用的 LUKS 密钥文件，需同时提供 --data")
    cli.add_argument("--cpus", type=int, choices=(1, 2), default=1)
    cli.add_argument("--usb", action="store_true", help="使用 UHCI USB 键鼠")
    cli.add_argument("--xhci", action="store_true", help="使用 xHCI USB 键鼠")
    cli.add_argument("--gpu", action="store_true", help="启用 VirtIO GPU 桌面镜像输出")
    cli.add_argument("--s3", action="store_true", help="run 使用验证版固件，挂起后在监视器输入 system_wakeup")
    cli.add_argument("--resolution", choices=("1280x800", "1600x900", "1920x1080"))
    cli.add_argument("--case", choices=CASES, action="append", help="只检查指定场景，可重复")
    cli.add_argument("--from-build", type=Path, help="用已有构建在新目录中执行检查")
    args = cli.parse_args()
    if args.key_file and (args.action != "run" or not args.data):
        cli.error("--key-file 需要 run 和 --data")
    if args.xhci and (args.usb or args.s3):
        cli.error("--xhci 不能与 --usb 或 --s3 合用")
    if args.case and args.action != "check":
        cli.error("--case 仅用于 check")
    if args.s3 and (args.action != "run" or args.cpus != 1 or args.code or args.vars or args.usb or args.gpu):
        cli.error("--s3 需要 run、单核与专用固件")
    if args.action == "check" and args.resolution:
        cli.error("分辨率验收请使用 --case hd")
    if args.action != "build" and not args.qemu:
        cli.error("请指定 --qemu、--code 和 --vars")
    args.cc = args.cc.resolve(strict=True)
    BUILD.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="aos-", dir=BUILD))
    print(f"AOS: {work}", flush=True)
    if args.from_build:
        if args.action != "check":
            cli.error("--from-build 仅用于 check")
        for src in args.from_build.iterdir():
            if src.is_file() and (src.name in ("BOOTX64.EFI", "KERNEL.SYS", "programs.raw")
                                  or src.suffix in (".user", ".map", ".at", ".pdb")):
                shutil.copyfile(src, work / src.name)
    else:
        build(work, args.cc)
    if args.action != "check":
        path = stage(work, "normal")
        if args.resolution:
            (path / "esp/AOS/DISPLAY.BIN").write_bytes(struct.pack("<II", *map(int, args.resolution.split("x"))))
        print(f"ESP: {path / 'esp'}", flush=True)
        target = work / "data.raw"
        if args.action == "run":
            target = args.data or ROOT / "volumes/data.raw"
        if args.key_file:
            data = target.resolve(strict=True)
            with data.open("rb") as f:
                if f.read(6) != b"LUKS\xba\xbe":
                    cli.error("--key-file 只用于已创建的 LUKS 盘")
        else:
            data = user_images.create_data(target.resolve())
        print(f"DATA: {data}", flush=True)
        if args.action == "run":
            subprocess.run(machine(args, path, "normal", data), cwd=path, check=True)
        return
    for case in dict.fromkeys(args.case or CASES):
        if case == "release":
            release.verify_release(work)
            continue
        path = stage(work, case)
        if case == "channel":
            import channel_check
            channel_check.verify(work, path, args, machine, capture, read_frame)
            continue
        if case == "vault":
            with tempfile.TemporaryDirectory() as tmp:
                data = path/"data.luks"
                args.key_file = Path(tmp)/"test.key"
                args.key_file.write_bytes(secrets.token_hex(32).encode())
                vault.create(data, args.key_file, binary=args.qemu.with_name("qemu-img.exe"))
                for phase in ("vault", "vault-read"):
                    if phase != case:
                        path = stage(work, phase)
                    text = capture(path, machine(args, path, phase, data), args.timeout, True)
                    verify(work, path, phase, text)
                    raw = data.read_bytes()
                    if b"AOSFS2" in raw or b"confidentialmarker" in raw or b"secure.txt" in raw:
                        raise RuntimeError("加密盘含明文元数据或正文")
            args.key_file = None
            continue
        if case in MEDIA_CASES:
            kind = {"iso": "live", "usb": "live", "gpt": "virtio"}.get(case, case)
            esp = release.fat16({f: (work/f).read_bytes() for f in release.PARTS}, kind, release.VERSION)
            data = path/("AOS.iso" if case == "iso" else "AOS.img")
            raw = release.iso(esp) if case == "iso" else release.gpt(esp, data_volume.blank())
            data.write_bytes(raw)
            for phase in ((case,) if kind == "live" else (case, case+"-read")):
                if phase != case:
                    path = stage(work, phase)
                text = capture(path, machine(args, path, phase, data), args.timeout, True)
                if f"MEDIA:KIND=0x{release.KINDS[kind]:016x}" not in text:
                    raise RuntimeError(f"没有挂载目标介质：{path}\n{text[-550:]}")
                verify(work, path, phase, text)
                after = data.read_bytes()
                if kind == "live":
                    if after != raw:
                        raise RuntimeError("Live 盘被修改")
                else:
                    pos = release.DATA_START*512
                    if (after[:pos] != raw[:pos] or after[pos+data_volume.SIZE:] != raw[pos+data_volume.SIZE:]
                            or data_volume.entries(after[pos:pos+data_volume.SIZE]) !=
                            {b"test.txt": (b"fromdisk", 0, 1)}):
                        raise RuntimeError("持久分区或其他分区写入异常")
            continue
        data = (data_volume.migration_case(path / "data.raw") if case == "migration"
                else user_images.create_data(path / "data.raw"))
        if case == "integrity":
            import zlib
            vol = data_volume
            raw = vol.seed(vol.blank(), {b"damaged": (b"secret", 0, 1), b"good": (b"intact", 0, 1)})
            meta = raw[:vol.META]
            tag = 0x80000001 | ((zlib.crc32(b"secret") & 0x3fffffff) << 1)
            struct.pack_into("<I", meta, 512+68, tag)
            vol.seal(meta)
            raw[:vol.META] = raw[vol.META:2*vol.META] = meta
            vol.entries(raw)
            raw[vol.offset(0, 1)] ^= 1
            try:
                vol.entries(raw)
            except ValueError:
                pass
            else:
                raise RuntimeError("宿主未识别文件损坏")
            data.write_bytes(raw)
            before = bytes(raw)
        if case == "studio":
            movie = b"".join(b"P5\n160 100\n255\n"+bytes([g])*16000 for g in (32, 224))
            data.write_bytes(data_volume.seed(data_volume.blank(), {
                b"movie.pgm": (movie, 0, 1), b"math.at": ('打印("desktop",6*7);'.encode(), 0, 1)}))
        if case == "bootstrap":
            n = 150 + secrets.randbelow(500)
            final = ("声明 sum(a:i32)->i32 {如果(a==0){返回 0;} 返回 a+sum(a-1);};"
                     f"开始(){{打印(sum(20)*{n});}};").encode()
            (path/"result.txt").write_text(str(210*n))
            data.write_bytes(data_volume.seed(data_volume.blank(), {b"final.at": (final, 0, 1)}))
        if case == "packages":
            package = bytearray(user_images.sdk.pack_app("broken", (work/"sample.user").read_bytes()))
            package[-1] ^= 1
            data.write_bytes(data_volume.seed(data_volume.blank(), {b"broken.aop": (bytes(package), 0, 1)}))
        if case == "compiler":
            data.write_bytes(data_volume.seed(data_volume.blank(), {
                b"math.at": (('开始(){ 整数 i=1; 整数 n=0; 假如(i<=10){n=n+i;i=i+1;}'
                               '如果(n==55){打印("total",n);}否则{打印("wrong");}'
                               '整数 x=7; x=x-1; 打印("native",x*7,-3,31/x,31%x); };').encode(), 0, 1),
                b"zero.at": ("打印(3/0);".encode(), 0, 1),
                b"deep.at": (("打印("+"("*24+"0"+")"*24+");").encode(), 0, 1)}))
        if case == "modules":
            sources = {
                "src/main.at": ('导入.文件("lib.at"); 导入.文件("lib.at");'
                                'C结构 Item { amount:i32; values:u16[3]; };'
                                '开始(){Item a[2]; i32 i=1; a[i].amount=fact(6);'
                                'a[i].values[2]=twice(21); i64 big=4294967296;'
                                '如果(真){i32 i=0;a[i].amount=9;}'
                                '打印("linked",a[i].amount,a[1].values[2],big+5,0xffffffffffffffff);};'
                                '声明 twice(n:i32)->i32 { 返回 n*2; };'),
                "src/lib.at": '声明 fact(n:i32)->i32 { 如果(n<=1){返回 1;} 返回 n*fact(n-1); };',
                "bounds.at": 'i32 a[2]; a[-1]=1;',
                "narrow.at": 'u8 v=256;',
                "bad.at": '声明 missing(n:i32)->i32 {如果(n>0){返回 n;}};',
                "cycle.at": '导入.文件("cycle.at");',
            }
            data.write_bytes(data_volume.seed(data_volume.blank(), {
                b"src": (b"", 1, 1), **{k.encode(): (v.encode(), 0, 1) for k, v in sources.items()}}))
        if case == "login":
            raw = data_volume.seed(data_volume.blank(), {b"private.txt": (b"ownerdata", 4, 1),
                                                         b"folder": (b"", 1, 1),
                                                         b"folder/doc": (b"readable", 0, 1),
                                                         b"shared.txt": (b"publicdata", 0, 1)})
            data.write_bytes(accounts.provision(raw, [("alice", "firstsecretx"), ("bob", "secondsecret")], 10000))
        if case == "network":
            payload = (work/"sample.user").read_bytes()
            package = user_images.sdk.pack_app("demo", payload)
            with network_check.services(package) as (lines, marker):
                SHELL_INPUT[case] = lines[:-1]+tuple(getattr(network_check,"tls_commands",()))+lines[-1:]
                (path / "marker").write_text(marker)
                text = capture(path, machine(args, path, case, data), args.timeout, True)
                verify(work, path, case, text)
                wanted = {b"demo.aop": (package, 4, 1), b"demo.user": (payload, 22, 1)}
                if hasattr(network_check, "tls_token"):
                    wanted[b"secure.txt"] = (network_check.tls_token.encode(), 4, 1)
                if data_volume.entries(data.read_bytes()) != wanted:
                    raise RuntimeError("网络下载或安装内容错误")
            continue
        if case == "audio":
            out = io.BytesIO()
            with wave.open(out, "wb") as wav:
                wav.setparams((2, 2, 48000, 0, "NONE", "NONE"))
                wav.writeframes((struct.pack("<hh", 4000, 4000)*24 +
                                 struct.pack("<hh", -4000, -4000)*24)*250)
            def mono(fmt, a, b):
                frames = (bytes([a])*8 + bytes([b])*8)*125
                chunks = (b"WAVEJUNK\x01\0\0\0x\0fmt " + struct.pack("<IHHIIHH", 16, fmt, 1, 8000, 8000, 1, 8)
                          + b"data" + struct.pack("<I", len(frames)) + frames)
                return b"RIFF" + struct.pack("<I", len(chunks)) + chunks
            data.write_bytes(data_volume.seed(data_volume.blank(), {
                b"clip.wav": (out.getvalue(), 0, 1), b"mono.wav": (mono(1, 160, 96), 0, 1),
                b"voice.wav": (mono(7, 0x8f, 0x0f), 0, 1)}))
        if case == "apps":
            raw = data_volume.seed(data_volume.blank(), {
                b"big": (b"z"*70000, 0, 1),
                b"calc.at": ('开始(){ 整数 a=6; 打印("answer",a*(3+4)); };'.encode(), 0, 1),
                b"invalid.at": ("打印(4/0);".encode(), 0, 1)})
            data.write_bytes(raw)
        if case in ("dock", "ime"):
            suite = dock_check if case == "dock" else ime_check
            original = suite.seed(data)
            for phase in suite.CASES:
                if phase != case:
                    path = stage(work, phase)
                text = capture(path, machine(args, path, phase, data), args.timeout, True)
                verify(work, path, phase, text)
                suite.verify_disk(data, original, phase)
            continue
        if case == "bad-fs":
            # 两个副本都含有校验通过但越界的 bank，挂载必须失败。
            raw = bytearray(data.read_bytes())
            meta = raw[:data_volume.META]
            data_volume.ENTRY.pack_into(meta, 512, b"bad.txt", 1, 2, 0, 1)
            data_volume.seal(meta)
            raw[:data_volume.META] = raw[data_volume.META:2*data_volume.META] = meta
            data.write_bytes(raw)
            before = data.read_bytes()
        text = capture(path, machine(args, path, case, data), args.timeout, case != "serial")
        verify(work, path, case, text)
        if case in ("bad-fs", "integrity") and data.read_bytes() != before:
            raise RuntimeError("无效目录或正文不应导致磁盘修改")
        if case == "persist":
            before = data.read_bytes()
            verify_documents(before)
            path = stage(work, "restart")
            text = capture(path, machine(args, path, "restart", data), args.timeout, True)
            verify(work, path, "restart", text)
            if data.read_bytes() != before:
                raise RuntimeError("读取或无效的写入修改了数据盘")
        if case == "desktop":
            desktop_check.verify_disk(data, deleted=True)
            path = stage(work, "recover")
            text = capture(path, machine(args, path, "recover", data), args.timeout, True)
            verify(work, path, "recover", text)
            desktop_check.verify_disk(data, deleted=False)
        if case == "panels":
            entries = data_volume.entries(data.read_bytes())
            if entries != {b"counter.user": ((work/"counter.user").read_bytes(), 22 | 65536, 1)}:
                raise RuntimeError("计数器安装或固定失败")
            path = stage(work, "panels-restore")
            text = capture(path, machine(args, path, "panels-restore", data), args.timeout, True)
            verify(work, path, "panels-restore", text)
            if data_volume.entries(data.read_bytes()):
                raise RuntimeError("图形应用卸载后仍有残余")
    logs = sorted(work.glob("*/serial.log"))
    report = {
        "accelerator": args.accel,
        "passed": list(dict.fromkeys(args.case or CASES)),
        "vm_sessions": len(logs),
        "efi_entries": sum(p.read_bytes().count(b"AOS:EFI_ENTRY") for p in logs),
        "serial": [p.relative_to(work).as_posix() for p in logs],
        "sha256": {name: release.sha((work/name).read_bytes()) for name in release.PARTS},
    }
    (work/"verified.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"PASS: {len(report['passed'])} scenarios, {len(logs)} VMs, {report['efi_entries']} EFI entries")


if __name__ == "__main__":
    main()
