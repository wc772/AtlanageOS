"""从 QEMU 显示和独立数据盘验证工作区切换、窗口焦点和文件保护。"""
import time
import struct

import data_volume
from desktop_check import controls
from window_check import text_position


def exercise(conn, stream, serial, deadline, shot, qmp, read_frame):
    keys, wait, move, button, capture = controls(conn, stream, serial, deadline, shot, qmp, read_frame)

    def absent(name, text):
        end = min(deadline, time.monotonic() + 4)
        while True:
            shot(name)
            w, _, pixels = read_frame(serial.parent / (name + ".ppm"))
            try:
                text_position(pixels, w, text, not text.isascii())
            except RuntimeError:
                return
            if time.monotonic() >= end:
                raise RuntimeError(f"{name}: 意外显示 {text}")
            time.sleep(.06)

    def right_click():
        for down in (True, False):
            qmp(conn, stream, "input-send-event", events=[
                {"type": "btn", "data": {"button": "right", "down": down}}])
            time.sleep(.13)

    keys("f4")
    wait(b"WINDOW_VIEW")
    right_click()
    capture("context", "更换壁纸")
    keys("backspace", "6", *"deskone")
    capture("first", "deskone")
    keys("ctrl+a", "ctrl+c", *"test", "ctrl+a", "ctrl+c", "ctrl+alt+v")
    capture("clipboard", "剪贴板历史")
    capture("first-copy", "deskone")
    keys("down", "ret")
    capture("paste-older", "deskone")
    keys("ctrl+alt+v", "delete")
    capture("clipboard-empty", "暂无记录")
    keys("backspace")
    keys("ctrl+a", "x", "ctrl+z")
    capture("undo-note", "deskone")
    keys("ctrl+y")
    absent("redo-note", "deskone")
    keys("ctrl+z")
    keys("ctrl+right")
    absent("second", "deskone")
    keys("7", "ctrl+tab")
    capture("overview", "任务视图")
    keys("ctrl+tab", "ctrl+shift+left")
    capture("moved", "秒表")
    capture("kept", "deskone")
    keys("f6", "ctrl+d")
    absent("peek", "deskone")
    keys("ctrl+d")
    capture("peek-restored", "deskone")
    absent("still-hidden", "秒表")
    keys("alt+tab")
    capture("switch", "秒表")
    keys("ctrl+e", "n", *"draft", "ret", *"protect", "f7")
    capture("confirm", "保存更改？")
    keys("c")
    capture("cancel", "protect")
    keys("ctrl+a", "x", "ctrl+z")
    capture("undo-file", "protect")
    keys("alt+f4", "s")
    wait(b"FILE_WRITE")
    keys("ctrl+n")
    capture("notice", "文件已保存")
    keys("q")
    capture("quiet", "勿扰开启")
    keys("delete")
    capture("cleared", "没有新通知")
    keys("ctrl+n", "ctrl+e", "ret", *"discard")
    capture("unsaved", "protectdiscard")
    keys("f7")
    capture("discard-dialog", "保存更改？")
    keys("d")
    absent("draft-closed", "protect")
    keys("ctrl+e", "ret")
    capture("reopened", "protect")
    absent("discarded", "discard")
    keys("f7", "ctrl+e", "d", *"folder", "ret")
    keys("ctrl+c", "down", "ret", "ctrl+v")
    capture("pasted", "folder/")
    keys("ctrl+v")
    capture("duplicate", "粘贴失败")
    keys("f7", "ctrl+i", "a", "2", "2", "2")
    capture("summit", "Summit")
    keys("ctrl+q")
    capture("quick", "动画关")
    keys("ctrl+q", "d", "f11")
    keys("f5", *"jisuan")
    capture("find-calc", "计算器")
    keys("ret", "f12")
    end = min(deadline, time.monotonic() + 5)
    while True:
        shot("tiled")
        w, _, pixels = read_frame(serial.parent / "tiled.ppm")
        try:
            x, y = text_position(pixels, w, "计算器", True)
            left, top = text_position(pixels, w, "日历", True)
            if x - left == w // 2 and y == top and top < 42:
                break
        except RuntimeError:
            pass
        if time.monotonic() >= end:
            raise RuntimeError("日历与计算器未在左右半屏同时显示")
        time.sleep(.06)
    keys("ctrl+p")
    keys("ctrl+shift+s")
    capture("snip", "拖动截图，右键取消")
    button(True)
    move(160, 112)
    shot("selection")
    button(False)
    keys("ctrl+e", "backspace")
    capture("screenshots", "screen01.bmp")
    keys("slash", "0", "1", "ret")
    absent("filtered-shots", "screen.bmp")
    keys("ret")
    capture("image", "161")
    capture("image-height", "113")
    keys("m")
    capture("pen", "另存")
    move(-310, -210)
    button(True)
    move(188, 108)
    button(False)
    shot("ink")
    keys("ctrl+z")
    shot("undo-ink")
    keys("ctrl+y", "ctrl+s")
    capture("marked", "screen02.bmp")
    keys("f7", "f5", *"folder")
    capture("found-file", "folder/draft")
    keys("down", "ret")
    wait(b"FILE_READ", 3)
    capture("found-open", "protect")
    keys("esc")
    wait(b"SYSTEM_VIEW")


def verify(path):
    entries = data_volume.entries((path / "data.raw").read_bytes())
    if entries[b"draft"][0] != b"protect":
        raise RuntimeError("关闭时放弃修改未保留已保存版本")
    if entries[b"folder/draft"][0] != b"protect":
        raise RuntimeError("跨目录复制内容不一致")
    for name, expected in ((b"screen.bmp", (448, 280)), (b"screen01.bmp", (161, 113))):
        data, flags, _ = entries[name]
        width, height, planes, depth = struct.unpack_from("<IIHH", data, 18)
        pixels = data[1078:]
        if (data[:2] != b"BM" or struct.unpack_from("<I", data, 2)[0] != len(data)
                or (width, height) != expected or (planes, depth, flags) != (1, 8, 4)
                or len(pixels) != ((width+3)//4)*4*height or len(set(pixels)) < 3):
            raise RuntimeError(f"截图格式、尺寸或内容异常：{name}")
        if name == b"screen01.bmp":
            original = (path / "tiled.ppm").read_bytes().split(b"\n", 3)[3]
            for y in range(24, height):
                row = pixels[(height-1-y)*164:][:width]
                decoded = b"".join(data[54+i*4:57+i*4][::-1] for i in row)
                # 来宾鼠标在左下原点的 (640, 400)，对应 PPM 自上而下的第 399 行。
                start = ((800-1-400+y)*1280 + 640)*3
                if original[start:start+width*3] != decoded:
                    raise RuntimeError(f"选区截图第 {y} 行与原始画面不符")
    prefs = data_volume.current((path / "data.raw").read_bytes())[2]
    if prefs[42] & 48 != 48 or prefs[38] != 3:
        raise RuntimeError("壁纸、勿扰或动画选项未持久化")
    marked = entries[b"screen02.bmp"][0]
    original = entries[b"screen01.bmp"][0]
    changed = [i for i in range(len(original)) if original[i] != marked[i]]
    if len(changed) < 170 or any(i < 1078 or marked[i] != 84 for i in changed):
        raise RuntimeError("标注未另存或写入了笔画外的图像数据")
    def rgb(name):
        return (path / (name + ".ppm")).read_bytes().split(b"\n",3)[3]
    if rgb("ink") == rgb("undo-ink"):
        raise RuntimeError("撤销标注没有更新画面")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()
