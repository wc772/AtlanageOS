"""从虚拟键盘输入拼音，检查候选、字形、UTF-8 编辑和关机后读回。"""
import data_volume as vol
from desktop_check import controls
from user_images import ENTRY, HEADER, PROGRAM_STRIDE, SECTOR, SLOTS
from window_check import text_position


CASES = {
    "ime": ("FILE_READ", "FILE_WRITE"),
    "ime-read": ("FILE_READ", "FILE_READ", "ASHELL_VIEW"),
    "ime-fallback": ("FILE_READ",),
}
BODY = "你好世界。\n中文输入法\naos".encode()


def damaged_font(programs, path):
    """只破坏测试副本中“你”的字形头，不动用户盘或正常程序盘。"""
    raw = bytearray(programs.read_bytes())
    for slot in range(SLOTS):
        name, size, _ = ENTRY.unpack_from(raw, HEADER.size + slot*ENTRY.size)
        if not name.startswith(b"asset."):
            continue
        start = (1 + slot*PROGRAM_STRIDE)*SECTOR
        for offset in range(start, start+size, 256):
            if raw[offset:offset+2] == "你".encode("utf-16le"):
                raw[offset:offset+2] = bytes(2)
                copy = path / "programs.raw"
                copy.write_bytes(raw)
                return copy
    raise RuntimeError("程序盘没有目标汉字")


def seed(path):
    raw = bytearray(path.read_bytes())
    vol.seed(raw, {b"edge.txt": (b"x"*16382, 0, 1),
                   b"ime1.txt": (b"os broken\nos \xff\x80\x80\n"+"os 操作系统开发\r\n".encode(), 4, 1)})
    path.write_bytes(raw)
    return bytes(raw)


def verify_disk(path, original, phase):
    raw = path.read_bytes()
    expected = vol.entries(original)
    expected[b"han.txt"] = (BODY, 0, 1)
    meta = vol.current(raw)[2]
    if (vol.entries(raw) != expected or meta[20:36] != original[20:36] or
            meta[36] != 1 or not any(meta[48:76]) or meta[76:512] != original[76:512] or
            raw[2*vol.META:vol.offset(2, 0)] != original[2*vol.META:vol.offset(2, 0)] or
            raw[vol.offset(3, 0):] != original[vol.offset(3, 0):]):
        raise RuntimeError(f"{phase} 的 UTF-8 或无关文件内容错误")


def exercise(conn, stream, serial, deadline, shot, qmp, read_frame):
    keys, wait, move, button, capture = controls(conn, stream, serial, deadline, shot, qmp, read_frame)
    x, y = 640, 400

    def point(px, py):
        nonlocal x, y
        move(px-x, py-y)
        x, y = px, py

    def click(px, py):
        point(px, py)
        button(True)
        button(False)

    def locate(name, text):
        capture(name, text)
        w, _, frame = read_frame(serial.parent / (name+".ppm"))
        return text_position(frame, w, text, True)

    keys("f4")
    wait(b"WINDOW_VIEW")
    if serial.parent.name != "ime":
        keys("2", "down", "down", "ret")
        capture("reopened", "中文输入法")
        if serial.parent.name == "ime-fallback":
            keys("esc")
            wait(b"SYSTEM_VIEW")
            return
        keys("f7", "5", *"cat han.txt", "ret")
        capture("terminal", "中文输入法")
        keys("f5", "6", "f9", "n", "i", "spc")
        capture("learned", "呢")
        keys("backspace", *"nihaosh")
        capture("suggestions", "你好世界")
        keys("delete", "o", "s")
        capture("dictionary", "操作系统开发")
        keys("spc", "f9")
        capture("custom", "操作系统开发")
        keys("f3")
        wait(b"ASHELL_VIEW")
        capture("console", "中文输入法")
        keys("esc")
        wait(b"SYSTEM_VIEW")
        return

    keys("6")
    click(1142, 764)
    point(922, 514)
    keys("n", "i")
    capture("candidates", "呢")
    keys("right")
    capture("next", "逆")
    keys("left", "2", "backspace", *"nihao")
    left, top = locate("phrase", "你好")
    click(left+10, top+12)
    point(922, 514)
    keys(*"shijie", "spc")
    left, top = locate("notes", "你好世界")
    click(left+17, top+10)
    point(922, 514)
    keys("delete", "end")
    capture("removed", "你世界")
    keys("left", "left", *"hao", "1", "end", "backspace", *"jie", "spc")
    capture("edited", "你好世界")
    keys("f9", "ret", *"abc")
    capture("english", "abc")
    keys("f9", "n", "i", "f5", "2", "ret", *"nihao", "spc")
    capture("limit", "剩余空间不足")
    keys("delete", "f7", "f5", "2", "n", *"han.txt", "ret")
    keys(*"nihaoshijie", "spc", ".", "ret", *"zhongwenshurufa")
    capture("split", "zhongwenshurufa")
    keys("1")
    capture("remaining", "shurufa")
    keys("spc")
    keys("shift+left", "shift+left", "ctrl+x")
    capture("partial-cut", "中文输")
    keys("ctrl+v")
    keys("ret", *"aos", "ret")
    capture("document", "中文输入法")
    keys("f8")
    wait(b"FILE_WRITE")
    keys("f9", "esc")
    wait(b"SYSTEM_VIEW")


def verify(path, read_frame):
    name = "document" if path.name == "ime" else "reopened"
    w, _, frame = read_frame(path / (name+".ppm"))
    if path.name == "ime-fallback":
        x, y = text_position(frame, w, "好世界。", True)
        x -= 20
        if text_position(frame, w, "?") != (x+5, y+2):
            raise RuntimeError("字形损坏后未保留双列占位")
    else:
        x, y = text_position(frame, w, "你好世界。", True)
    if (text_position(frame, w, "中文输入法", True) != (x, y+26) or
            text_position(frame, w, "aos") != (x, y+54)):
        raise RuntimeError("中英文换行位置错误")
    if path.name == "ime-read":
        for shot in ("terminal", "console"):
            w, _, frame = read_frame(path / (shot+".ppm"))
            x, y = text_position(frame, w, "你好世界", True)
            if text_position(frame, w, "中文输入法", True) != (x, y+26):
                raise RuntimeError(f"{shot} 没有按行显示中文正文")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()
