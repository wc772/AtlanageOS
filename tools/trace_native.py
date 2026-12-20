"""Resolve relocated x64 fault addresses and unwind bounded RBP-based stack snapshots."""
import argparse
from pathlib import Path
import struct
import subprocess


class Image:
    def __init__(self, path, base=None):
        self.path = Path(path).resolve(strict=True)
        self.data = self.path.read_bytes()
        pe, = struct.unpack_from("<I", self.data, 60)
        signature, arch, count = struct.unpack_from("<4sHH", self.data, pe)
        opt = pe + 24
        if signature != b"PE\0\0" or arch != 0x8664 or self.data[opt:opt+2] != b"\x0b\x02":
            raise ValueError("需要 AMD64 PE32+ 镜像")
        self.preferred, = struct.unpack_from("<Q", self.data, opt + 24)
        self.base = self.preferred if base is None else base
        self.size, = struct.unpack_from("<I", self.data, opt + 56)
        headers = opt + struct.unpack_from("<H", self.data, pe + 20)[0]
        self.sections = [struct.unpack_from("<III", self.data, headers + 40*i + 12)
                         for i in range(count)]
        table, size = struct.unpack_from("<II", self.data, opt + 112 + 8*3)
        self.functions = []
        if size:
            start = self.offset(table)
            self.functions = list(struct.iter_unpack("<III", self.data[start:start+size]))

    def offset(self, rva):
        for addr, length, offset in self.sections:
            if addr <= rva < addr + length:
                return offset + rva - addr
        raise ValueError(f"镜像中不存在 RVA {rva:#x}")

    def resolve(self, pc):
        rva = pc - self.base
        if not 0 <= rva < self.size:
            raise ValueError(f"{pc:#x} 不在当前镜像内")
        result = subprocess.run(["llvm-symbolizer", "--obj=" + str(self.path),
                                 hex(self.preferred + rva)], check=True, capture_output=True, timeout=15)
        return result.stdout.decode("utf-8", "replace").strip()

    def frame(self, pc, rbp):
        """Return locations of saved RBP and RIP for a completed, fixed x64 prologue."""
        rva = pc - self.base
        for begin, end, info in self.functions:
            if begin <= rva < end:
                break
        else:
            raise ValueError("没有该地址的展开信息")
        offset = self.offset(info)
        flags, prologue, count, frame = struct.unpack_from("<4B", self.data, offset)
        if flags != 1 or frame & 15 != 5 or rva < begin + prologue:
            raise ValueError("仅支持普通函数序言完成后的 RBP 栈帧")
        # LLVM may save more registers between RBP and the return address.
        start = rbp - (frame >> 4) * 16
        sp, saved = start, None
        slot = offset + 4
        limit = slot + 2 * count
        while slot < limit:
            op = self.data[slot + 1]
            kind, arg = op & 15, op >> 4
            slot += 2
            if kind == 0:  # PUSH_NONVOL
                if arg == 5:
                    saved = sp
                sp += 8
            elif kind == 1 and arg in (0, 1):  # ALLOC_LARGE
                amount, = struct.unpack_from("<I" if arg else "<H", self.data, slot)
                sp += amount if arg else amount * 8
                slot += 4 if arg else 2
            elif kind == 2:
                sp += 8 * arg + 8
            elif kind in (4, 5, 8, 9):  # saved nonvolatile register / XMM
                amount, = struct.unpack_from("<I" if kind & 1 else "<H", self.data, slot)
                if kind in (4, 5) and arg == 5:
                    saved = start + (amount if kind & 1 else amount * 8)
                slot += 4 if kind & 1 else 2
            elif kind != 3:  # SET_FPREG is accounted for by start.
                raise ValueError(f"不支持的展开操作 {kind}")
        if slot != limit or saved is None:
            raise ValueError("展开记录缺少有效的 RBP 保存位置")
        return saved, sp

    def unwind(self, pc, rbp, memory, address):
        def word(ptr):
            pos = ptr - address
            if not 0 <= pos <= len(memory) - 8:
                raise ValueError(f"栈快照不包含 {ptr:#x}")
            return struct.unpack_from("<Q", memory, pos)[0]

        for _ in range(64):
            yield pc
            if not rbp:
                return
            saved, ret = self.frame(pc, rbp)
            previous, caller = word(saved), word(ret)
            if not caller or not self.base < caller <= self.base + self.size:
                return
            if previous and previous <= rbp:
                raise ValueError("栈帧地址没有递增")
            pc, rbp = caller - 1, previous


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("image", type=Path)
    cli.add_argument("pc", type=lambda s: int(s, 0))
    cli.add_argument("--base", type=lambda s: int(s, 0))
    cli.add_argument("--stack", type=Path)
    cli.add_argument("--stack-base", type=lambda s: int(s, 0))
    cli.add_argument("--rbp", type=lambda s: int(s, 0))
    opts = cli.parse_args()
    if sum(item is not None for item in (opts.stack, opts.stack_base, opts.rbp)) not in (0, 3):
        cli.error("--stack, --stack-base and --rbp must be supplied together")
    try:
        image = Image(opts.image, opts.base)
        frames = (image.unwind(opts.pc, opts.rbp, opts.stack.read_bytes(), opts.stack_base)
                  if opts.stack else [opts.pc])
        for index, pc in enumerate(frames):
            print(f"#{index} {pc:#x} {image.resolve(pc)}")
    except (ValueError, OSError, IndexError, struct.error, subprocess.SubprocessError) as exc:
        cli.error(str(exc))
