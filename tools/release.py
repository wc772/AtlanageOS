"""构建 AOS 的离线发行包、UEFI Live ISO 和 GPT 虚拟磁盘。仅操作普通文件。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import shutil
import subprocess
import tempfile
import uuid
import zipfile
import zlib

import data_volume as vol
import channel

VERSION = "0.15.0"

SECTOR = 512
ESP_START, ESP_SIZE, DATA_START, TOTAL = 2048, 32768, 34816, 73728
ESP_TYPE = uuid.UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b").bytes_le
DATA_TYPE = struct.pack("<QQ", 0x4f53000241534f41, 0x3246534f41544180)
KINDS = {"live": 1, "virtio": 2, "sata": 3, "nvme": 4}
PARTS = ("BOOTX64.EFI", "KERNEL.SYS", "programs.raw")


def fat16(parts, kind, version):
    disk = bytearray(ESP_SIZE*SECTOR)
    disk[:11] = b"\xeb\x3c\x90AOS     "
    struct.pack_into("<HBHBHHBHHHII", disk, 11, 512, 1, 1, 2, 512, ESP_SIZE,
                     248, 128, 63, 255, 0 if kind == "live" else ESP_START, 0)
    struct.pack_into("<BBBI11s8s", disk, 36, 128, 0, 41, 0x41534f32, b"ATLANAGEOS ", b"FAT16   ")
    disk[510:512] = b"\x55\xaa"
    fat = bytearray(128*SECTOR)
    fat[:4] = b"\xf8\xff\xff\xff"
    root = 257*SECTOR
    next_cluster = 2

    def cluster(content):
        nonlocal next_cluster
        count = max(1, (len(content)+511)//512)
        first = next_cluster
        next_cluster += count
        offset = (289+first-2)*512
        if offset+count*512 > len(disk):
            raise ValueError("ESP 容量不足")
        for i in range(first, next_cluster):
            struct.pack_into("<H", fat, i*2, 65535 if i+1 == next_cluster else i+1)
        disk[offset:offset+len(content)] = content
        return first, offset

    def entry(folder, i, name, start, length=None):
        base, _, ext = name.partition(".")
        alias = name.ljust(11) if name in (".", "..") else base.ljust(8)+ext.ljust(3)
        pos = folder+32*i
        struct.pack_into("<11sB", disk, pos, alias.encode("ascii"), 16 if length is None else 32)
        struct.pack_into("<HHHI", disk, pos+22, 0, 0x5821, start, length or 0)

    def directory(parent, i, name, parent_id):
        start, folder = cluster(b"")
        entry(parent, i, name, start)
        entry(folder, 0, ".", start)
        entry(folder, 1, "..", parent_id)
        return start, folder

    efi_id, efi = directory(root, 0, "EFI", 0)
    _, boot = directory(efi, 2, "BOOT", efi_id)
    _, aos = directory(root, 1, "AOS", 0)
    for folder, index, name, content in (
        (boot, 2, "BOOTX64.EFI", parts[PARTS[0]]),
        (aos, 2, "KERNEL.SYS", parts[PARTS[1]]),
        (aos, 3, "PROGRAMS.RAW", parts[PARTS[2]]),
        (aos, 4, "MEDIA.BIN", struct.pack("<Q", KINDS[kind])),
        (aos, 5, "VERSION.TXT", version.encode("ascii")),
    ):
        start, _ = cluster(content)
        entry(folder, index, name, start, len(content))
    disk[512:129*512] = disk[129*512:257*512] = fat
    return bytes(disk)


def gpt(esp, data):
    if len(esp) != ESP_SIZE*512 or len(data) != vol.SIZE:
        raise ValueError("分区大小错误")
    vol.entries(data)
    raw = bytearray(TOTAL*512)
    struct.pack_into("<B3sB3sII", raw, 446, 0, b"\0\2\0", 238, b"\xff"*3, 1, TOTAL-1)
    raw[510:512] = b"\x55\xaa"
    table = bytearray(128*128)
    for i, (guid, name, start, contents) in enumerate((
            (ESP_TYPE, "AOS EFI", ESP_START, esp), (DATA_TYPE, "AOS DATA", DATA_START, data))):
        struct.pack_into("<16s16sQQQ72s", table, 128*i, guid, uuid.uuid4().bytes_le, start,
                         start+len(contents)//512-1, 0, name.encode("utf-16le"))
        raw[start*512:start*512+len(contents)] = contents
    disk_id = uuid.uuid4().bytes_le
    for block, backup, entries in ((1, TOTAL-1, 2), (TOTAL-1, 1, TOTAL-33)):
        header = bytearray(92)
        struct.pack_into("<8sIIIIQQQQ16sQIII", header, 0, b"EFI PART", 65536, 92, 0, 0,
                         block, backup, 34, TOTAL-34, disk_id, entries, 128, 128, zlib.crc32(table))
        struct.pack_into("<I", header, 16, zlib.crc32(header))
        raw[block*512:block*512+92] = header
        raw[entries*512:entries*512+len(table)] = table
    return raw


def iso(esp):
    # ISO 9660 单目录，El Torito 平台 EF，无软盘仿真。引导镜像即 FAT16 ESP。
    count = 24+len(esp)//2048
    raw = bytearray(count*2048)

    def block(n):
        return memoryview(raw)[n*2048:(n+1)*2048]

    def both(n, size=4):
        return n.to_bytes(size, "little")+n.to_bytes(size, "big")

    def record(lba, size, name, flags=0):
        n = 33+len(name)+(len(name)+1)%2
        item = bytearray(n)
        item[0] = n
        item[2:18] = both(lba)+both(size)
        item[18:25] = bytes([124, 1, 1, 0, 0, 0, 0])
        item[25] = flags
        item[28:32] = both(1, 2)
        item[32] = len(name)
        item[33:33+len(name)] = name
        return item

    pvd = block(16)
    pvd[:7] = b"\x01CD001\x01"
    pvd[8:72] = b"AOS".ljust(32)+b"ATLANAGEOS LIVE".ljust(32)
    pvd[80:88] = both(count)
    pvd[120:140] = both(1, 2)+both(1, 2)+both(2048, 2)+both(10)
    pvd[140:144] = struct.pack("<I", 20)
    pvd[148:152] = struct.pack(">I", 21)
    pvd[156:190] = record(22, 2048, b"\0", 2)
    pvd[190:813] = b" "*623
    pvd[813:881] = (b"0"*16+b"\0")*4
    pvd[881] = 1
    boot = block(17)
    boot[:7] = b"\0CD001\x01"
    boot[7:39] = b"EL TORITO SPECIFICATION".ljust(32, b"\0")
    struct.pack_into("<I", boot, 71, 19)
    block(18)[:7] = b"\xffCD001\x01"
    catalog = block(19)
    catalog[:2] = b"\x01\xef"
    catalog[30:32] = b"\x55\xaa"
    struct.pack_into("<H", catalog, 28, -sum(struct.unpack_from("<16H", catalog)) & 65535)
    struct.pack_into("<BBHBBHI", catalog, 32, 136, 0, 0, 0, 0, len(esp)//512, 24)
    for i, order in enumerate(("<", ">")):
        struct.pack_into(order+"BBIHBB", block(20+i), 0, 1, 0, 22, 1, 0, 0)
    root = record(22, 2048, b"\0", 2)+record(22, 2048, b"\1", 2)
    root += record(19, 2048, b"BOOT.CAT;1")+record(24, len(esp), b"EFI.IMG;1")
    block(22)[:len(root)] = root
    raw[24*2048:] = esp
    return raw


def sha(data):
    return hashlib.sha256(data).hexdigest()


def version_number(version):
    if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", version):
        raise ValueError("版本号应形如 0.10.2")
    return tuple(map(int, version.split(".")))


def package(work, output, version):
    version_number(version)
    parts = {name: (work/name).read_bytes() for name in PARTS}
    index = {"version": version, "sha256": {k: sha(v) for k, v in parts.items()}}
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(index, sort_keys=True))
        for name, payload in parts.items():
            archive.writestr(name, payload)
    unpack(output)


def unpack(source):
    with zipfile.ZipFile(source) as archive:
        if (sorted(archive.namelist()) != sorted((*PARTS, "manifest.json"))
                or any(item.file_size > 16*1024*1024 for item in archive.infolist())):
            raise ValueError("发行包目录不正确")
        index = json.loads(archive.read("manifest.json"))
        version_number(index["version"])
        parts = {name: archive.read(name) for name in PARTS}
    if (index["sha256"] != {k: sha(v) for k, v in parts.items()} or
            not all(parts[k].startswith(b"MZ") for k in PARTS[:2]) or
            len(parts[PARTS[2]]) != 7864832 or parts[PARTS[2]][:8] != b"AOSFS1\0\0"):
        raise ValueError("发行包内容校验失败")
    return index["version"], parts


def validate_gpt(raw):
    if len(raw) != TOTAL*512:
        raise ValueError("虚拟磁盘容量不匹配")
    for block, backup, lba in ((1, TOTAL-1, 2), (TOTAL-1, 1, TOTAL-33)):
        header = bytearray(raw[block*512:block*512+92])
        crc, = struct.unpack_from("<I", header, 16)
        header[16:20] = bytes(4)
        table = raw[lba*512:lba*512+16384]
        if (header[:8] != b"EFI PART" or zlib.crc32(header) != crc or
                struct.unpack_from("<QQ", header, 24) != (block, backup) or
                struct.unpack_from("<QIII", header, 72) != (lba, 128, 128, zlib.crc32(table)) or
                table != raw[1024:1024+16384] or table[:16] != ESP_TYPE or table[128:144] != DATA_TYPE or
                struct.unpack_from("<QQ", table, 32) != (ESP_START, DATA_START-1) or
                struct.unpack_from("<QQ", table, 160) != (DATA_START, DATA_START+vol.SIZE//512-1)):
            raise ValueError("主、备 GPT 或分区边界不匹配")
    vol.entries(raw[DATA_START*512:DATA_START*512+vol.SIZE])


def new_file(path, data):
    with path.open("xb") as target:
        target.write(data)
        target.flush()
        os.fsync(target.fileno())
    if sha(path.read_bytes()) != sha(data):
        raise IOError(f"文件复核失败：{path}")


def publish(root, name, value):
    temp = root / (".stage-"+uuid.uuid4().hex)
    new_file(temp, json.dumps(value, indent=2).encode())
    os.replace(temp, root/name)


def switch(root, source=None, device=None, seed=None, repair=False):
    # 更新和回滚只替换 ESP，数据、账户以及用户文档始终来自当前盘。
    state_file = root/"current.json"
    if device is not None:
        if root.exists():
            raise FileExistsError("安装目标必须是未使用的新目录")
        version, parts = unpack(source)
        disk = gpt(fat16(parts, device, version), seed if seed is not None else vol.blank())
        validate_gpt(disk)
        root.mkdir()
        state = {"device": device, "active": "A", "versions": {"A": version}}
        new_file(root/"A.img", disk)
    else:
        state = json.loads(state_file.read_text())
        old = state["active"]
        if old not in ("A", "B") or state["device"] not in ("sata", "nvme", "virtio"):
            raise ValueError("安装状态无效")
        other = "B" if old == "A" else "A"
        disk = bytearray((root/f"{old}.img").read_bytes())
        validate_gpt(disk)
        if source is None:
            if other not in state["versions"]:
                raise ValueError("没有可回滚版本")
            backup = (root/f"{other}.img").read_bytes()
            validate_gpt(backup)
            esp = backup[ESP_START*512:DATA_START*512]
            if sha(esp) != state["digest"][other]:
                raise ValueError("备用系统分区损坏")
        else:
            version, parts = unpack(source)
            if repair and version != state["versions"][old]:
                raise ValueError("恢复需要当前版本的发行包")
            if not repair and version_number(version) <= version_number(state["versions"][old]):
                raise ValueError("更新版本必须高于当前版本")
            if repair:
                other = old
            esp = fat16(parts, state["device"], version)
            state["versions"][other] = version
        if version_number(state["versions"][other]) < (0, 11, 0):
            start = DATA_START*512
            disk[start:start+vol.SIZE] = vol.legacy_directory(disk[start:start+vol.SIZE])
        disk[ESP_START*512:DATA_START*512] = esp
        temp = root / (".image-"+uuid.uuid4().hex)
        new_file(temp, disk)
        os.replace(temp, root/f"{other}.img")
        state["active"] = other
    active = state["active"]
    state.setdefault("digest", {})[active] = sha(disk[ESP_START*512:DATA_START*512])
    publish(root, "current.json", state)
    return root/f"{active}.img"


def active_image(root):
    state = json.loads((root/"current.json").read_text())
    slot = state["active"]
    if slot not in ("A", "B") or state["device"] not in ("sata", "nvme", "virtio"):
        raise ValueError("安装状态无效")
    path = root/f"{slot}.img"
    raw = path.read_bytes()
    validate_gpt(raw)
    if sha(raw[ESP_START*512:DATA_START*512]) != state["digest"][slot]:
        raise ValueError("当前系统分区损坏，使用 rollback 或 recover")
    return path, state["device"], state["versions"][slot]


def verify_release(work):
    root = work/"install-test"
    first, second = work/"initial.aos", work/"next.aos"
    package(work, first, "0.10.1")
    package(work, second, "0.10.2")
    seed = vol.seed(vol.blank(), {b"test": (b"persistent", 4, 1)})
    switch(root, first, "nvme", seed)
    if active_image(root)[2] != "0.10.1":
        raise RuntimeError("初装版本错误")
    path = switch(root, second)
    if active_image(root)[2] != "0.10.2":
        raise RuntimeError("更新未切换版本")
    updated = vol.seed(vol.blank(), {b"new": (b"after upgrade", 0, 1)})
    with path.open("r+b") as dst:
        dst.seek(DATA_START*512)
        dst.write(updated)
        dst.seek(ESP_START*512)
        dst.write(b"BAD")
    try:
        active_image(root)
    except ValueError:
        pass
    else:
        raise RuntimeError("损坏的 ESP 未被发现")
    switch(root, second, repair=True)
    if active_image(root)[2] != "0.10.2":
        raise RuntimeError("原版本恢复失败")
    switch(root)
    path, _, version = active_image(root)
    if version != "0.10.1" or path.read_bytes()[DATA_START*512:DATA_START*512+vol.SIZE] != updated:
        raise RuntimeError("回滚丢失了更新后的文档")
    print("release: install + update + damaged ESP + repair + rollback OK", flush=True)


def audio_args(backend):
    if backend == "off":
        return []
    config = {"sdl": "sdl,id=sound,in.voices=0", "dsound": "dsound,id=sound",
              "wav": "wav,id=sound,path=out.wav,out.frequency=48000"}[backend]
    return ["-audiodev", config, "-device", "AC97,addr=7,audiodev=sound"]


def online_update(root, url, trust):
    active_image(root)
    with tempfile.TemporaryDirectory(dir=root) as staging:
        package_path = channel.download(url, trust, Path(staging))
        switch(root, package_path)
    return active_image(root)


def update_requested(lines):
    return lines[-2:] == ["UPDATE:REQUEST", "POWER:0x0000000000000001"]


def run_install(root, qemu, offline, audio="sdl", url=None, trust=None):
    image, kind, version = active_image(root)
    qemu = qemu.resolve(strict=True)
    share = qemu.parent/"share"
    device = {"virtio": "virtio-blk-pci,addr=6,disable-modern=on,disable-legacy=off,queue-size=128,num-queues=1",
              "sata": "ide-hd,bus=ide.0", "nvme": "nvme,addr=9,serial=AOS-SYSTEM"}[kind]
    print(f"AOS {version} | {kind} | {image.resolve()}", flush=True)
    work = Path(tempfile.mkdtemp(prefix="session-", dir=root))
    repo = channel.prepare(url, trust, work) if url else []
    shutil.copyfile(share/"edk2-i386-vars.fd", work/"vars.fd")
    shutil.copyfile(share/"edk2-x86_64-code.fd", work/"code.fd")
    network = ["-nic", "none"] if offline else [
        "-netdev", "user,id=u0,ipv6=off", "-device", "rtl8139,addr=8,netdev=u0"]
    subprocess.run([qemu, "-machine", "q35", "-cpu", "qemu64,+rdrand", "-accel", "tcg",
                    "-smp", "2,sockets=1,cores=2,threads=1",
                    "-m", "256M", "-monitor", "none", "-serial", "file:serial.log",
                    "-drive", "if=pflash,format=raw,unit=0,readonly=on,file=code.fd",
                    "-drive", "if=pflash,format=raw,unit=1,file=vars.fd",
                    "-drive", f"if=none,id=media,format=raw,file=../{image.name}",
                    "-device", device+",drive=media,bootindex=1", *network,
                    *audio_args(audio), *repo],
                   cwd=work, check=True)
    if url and update_requested((work/"serial.log").read_text(encoding="ascii", errors="replace").splitlines()):
        image, _, version = online_update(root, url, trust)
        print(f"已更新至 {version}：{image}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    make = actions.add_parser("pack")
    make.add_argument("build", type=Path)
    make.add_argument("output", type=Path)
    make.add_argument("--version", default=VERSION)
    run = actions.add_parser("run")
    run.add_argument("root", type=Path)
    run.add_argument("--qemu", type=Path, default=Path(__file__).resolve().parents[1]/"build/qemu/qemu-system-x86_64.exe")
    run.add_argument("--offline", action="store_true")
    run.add_argument("--channel")
    run.add_argument("--trust", type=Path)
    online = actions.add_parser("online")
    online.add_argument("root", type=Path)
    online.add_argument("channel")
    online.add_argument("trust", type=Path)
    run.add_argument("--audio", choices=("sdl", "dsound", "wav", "off"), default="sdl")
    for name in ("install", "update", "recover", "rollback", "status"):
        cmd = actions.add_parser(name)
        cmd.add_argument("root", type=Path)
        if name in ("install", "update", "recover"):
            cmd.add_argument("package", type=Path)
        if name == "install":
            cmd.add_argument("--device", choices=("sata", "nvme", "virtio"))
            cmd.add_argument("--data", type=Path)
    args = cli.parse_args()
    if args.action == "run":
        if bool(args.channel) != bool(args.trust) or args.offline and args.channel:
            cli.error("--channel 和 --trust 需配套使用，且不能与 --offline 同用")
        run_install(args.root, args.qemu, args.offline, args.audio, args.channel, args.trust)
        return
    if args.action == "pack":
        args.output.mkdir(parents=True)
        path = args.output/f"AOS-{args.version}.aos"
        package(args.build, path, args.version)
        version, parts = unpack(path)
        image = args.output/"AOS-Live.iso"
        new_file(image, iso(fat16(parts, "live", version)))
        new_file(args.output/"SHA256SUMS", "".join(
            f"{sha(p.read_bytes())}  {p.name}\n" for p in (path, image)).encode())
        print(image.resolve())
        return
    if args.action == "install":
        device = args.device
        if device is None:
            print("AOS 安装向导 | 目标为新建的 36 MiB GPT 虚拟磁盘")
            print(f"目录：{args.root.resolve()}\n系统分区：16 MiB FAT16    数据分区：AOSFS2")
            device = input("磁盘控制器 [nvme / sata / virtio]（默认 nvme）：").strip() or "nvme"
            if device not in ("nvme", "sata", "virtio"):
                cli.error("不支持该控制器")
        switch(args.root, args.package, device, args.data.read_bytes() if args.data else None)
    elif args.action == "online":
        online_update(args.root, args.channel, args.trust)
    elif args.action == "update":
        active_image(args.root)
        switch(args.root, args.package)
    elif args.action == "recover":
        switch(args.root, args.package, repair=True)
    elif args.action == "rollback":
        switch(args.root)
    image, device, version = active_image(args.root)
    print(f"AOS {version} | {device} | {image.resolve()}")


if __name__ == "__main__":
    main()
