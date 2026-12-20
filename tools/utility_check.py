"""检查跨页表画布、工具窗口、目录操作和截图文件，不读取来宾内存。"""
import time
import data_volume as vol
from desktop_check import controls
from window_check import text_position


def exercise(conn, stream, serial, deadline, shot, qmp, read_frame):
    keys, wait, move, button, capture = controls(conn, stream, serial, deadline, shot, qmp, read_frame)
    keys("f4")
    wait(b"WINDOW_VIEW")
    if serial.parent.name == "studio":
        keys("2", "ret")
        capture("video", "播放或暂停")
        seen = set()
        for k in range(15):
            shot("motion")
            w, h, pixels = read_frame(serial.parent/"motion.ppm")
            seen.add(pixels[w*(h//2)+w//2])
            if seen == {32, 224}:
                break
            time.sleep(.055)
        if seen != {32, 224}:
            raise RuntimeError(f"连续帧未正确显示：{seen}")
        keys("spc")
        shot("still")
        time.sleep(.34)
        shot("still-later")
        keys("backspace", "down", "x")
        capture("run", "desktop 42")
        keys("f7", "b")
        capture("build", "Built native x64 application")
        keys("f7", "down", "ret")
        wait(b"RECLAIMED", 4)
        shot("native")
        keys("esc")
        wait(b"SYSTEM_VIEW")
        return
    keys("8")
    capture("settings", "系统设置")
    keys("7")
    capture("light", "Light")
    for style in ("Iris", "Mint", "Contrast", "Dark", "Light"):
        keys("7")
        if style == "Contrast":
            keys("p")
            move(32, 40)
            capture("large-pointer", "指针：大")
            move(-32, -40)
            keys("p")
        capture("theme-" + style, style)
    keys("1", "2", "4")
    capture("english", "Wallpaper")
    capture("translated", "Computer")
    for w, h in ((1600, 900), (1920, 1080), (1280, 800)):
        keys("6")
        capture(f"mode-{w}", f"{w}x{h}")
        if read_frame(serial.parent/f"mode-{w}.ppm")[:2] != (w, h):
            raise RuntimeError("画布与实际显示模式不一致")
    keys("d")
    capture("calendar", "Calendar")
    keys("c", "1", "dot", "2", "5", "shift+equal", "2", "dot", "5", "ret")
    capture("fraction", "3.75")
    keys("slash", "0", "ret")
    capture("divide-zero", "Error")
    keys("c", "4", "8", "minus", "6", "ret")
    capture("answer", "42")
    keys("f10")
    capture("maximized", "Calculator")
    keys("f11")
    capture("left", "Calculator")
    keys("f12")
    capture("right", "Calculator")
    keys("f12")
    capture("restored", "Calculator")
    def title_at(name):
        capture(name, "Calculator")
        width, _, pixels = read_frame(serial.parent / (name + ".ppm"))
        return text_position(pixels, width, "Calculator", False)

    original = title_at("before-corner")
    move(-130, original[1] + 10 - 400)
    button(True)
    move(-506, 4 - original[1] - 10)
    time.sleep(.25)
    shot("corner-preview")
    button(False)
    x, y = title_at("corner")
    if x > 60 or y > 60:
        raise RuntimeError(f"左上角贴靠失败：{x}, {y}")
    move(160, 20)
    button(True)
    button(False)
    if title_at("corner-click") != (x, y):
        raise RuntimeError("单击标题栏不应还原贴靠窗口")
    keys("f10", "f10")
    if title_at("after-corner") != original:
        raise RuntimeError("切换贴靠布局后未还原原始窗口位置")
    move(476, 376)
    # 窗口还原后右下角在 (900, 587)，用相对输入向右下拖动。
    move(252, 179)
    button(True)
    move(82, 36)
    button(False)
    capture("resized", "Calculator")
    keys("f7", "ctrl+i")
    capture("before", "Settings")
    keys("s")
    capture("after", "screen.pgm")
    keys("f7", "ctrl+e", "ret")
    capture("picture", "Back")
    keys("backspace", "d", *"docs", "ret", "down", "ret")
    capture("folder", "docs/")
    keys("n", *"memo", "ret", *"hello", "f8")
    wait(b"FILE_WRITE")
    capture("saved", "Open")
    keys("c", *"second", "ret", "down", "m", *"moved", "ret")
    capture("moved", "moved")
    keys("delete")
    wait(b"TRASH")
    keys("f7", "f5", "3", "delete")
    capture("confirm", "Confirm")
    keys("ret")
    capture("empty", "Trash is empty")
    keys("esc")
    wait(b"SYSTEM_VIEW")


def verify(path, read_frame):
    def frame(name):
        return read_frame(path/(name+".ppm"))[2]
    if path.name == "studio":
        width, height, saved = read_frame(path/"still.ppm")
        if saved[:width*(height-76)] != frame("still-later")[:width*(height-76)]:
            raise ValueError("暂停后视频仍然变化")
        if not vol.entries((path/"data.raw").read_bytes())[b"math.user"][0].startswith(b"MZ"):
            raise ValueError("桌面编译没有生成程序")
        return
    width, height, before = read_frame(path/"before.ppm")
    positions = [text_position(frame(k), width, "Calculator")
                 for k in ("answer", "maximized", "left", "right", "restored")]
    a, full, left, right, restored = positions
    if not (a == restored and full == left and right[0]-left[0] == width//2 and a[1] > full[1]):
        raise ValueError(f"窗口位置错误：{positions}")
    x, y = text_position(frame("restored"), width, "42")
    if text_position(frame("resized"), width, "42") != (x+41, y):
        raise ValueError("拖动缩放后计算器内容没有重新居中")
    raw = (path/"data.raw").read_bytes()
    data = vol.entries(raw)
    if (set(data) != {b"screen.pgm", b"docs", b"docs/memo"} or
            data[b"docs/memo"][0] != b"hello" or data[b"docs"][1] != 1):
        raise ValueError(f"桌面目录内容错误：{list(data)}")
    shot, flags, owner = data[b"screen.pgm"]
    rgb = (path/"before.ppm").read_bytes().split(b"\n", 3)[3]
    expected = bytes((rgb[i]*77 + rgb[i+1]*150 + rgb[i+2]*29) >> 8
                     for y in range(200) for x in range(320)
                     for i in [3*(y*height//200*width+x*width//320)])
    if vol.current(raw)[2][43] != 1 or bytes.fromhex("f6f8fc") not in rgb:
        raise ValueError("浅色主题未显示或未保存")
    # 屏幕时钟可在按键与截图之间跳分。
    if (not shot.startswith(b"P5\n320 200\n255\n") or len(shot) != 64015 or
            shot[15:15+320*180] != expected[:320*180] or (flags, owner) != (4, 1)):
        raise ValueError("截图与实际显示不同")
    if vol.current(raw)[2][36:42] != bytes([1, 1, 1, 0, 1, 0]):
        raise ValueError("设置持久化失败")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()
