"""通过 QMP 驱动真实键鼠，在客户机显卡输出中检查窗口行为。"""
import time

import boot_font


def exercise(conn, stream, serial, deadline, shot, key, qmp):
    def wait(marker, count=1):
        while time.monotonic() < deadline:
            text = serial.read_bytes()
            if text.count(b"AOS:" + marker + b"\r\n") >= count:
                return
            if b"WINDOW_OFFLINE" in text or b"KERNEL_FAILED" in text:
                break
            time.sleep(0.015)
        shot("timeout")
        raise RuntimeError(f"窗口服务未响应 {marker}，见 {serial}")

    def keys(*names):
        for name in names:
            sequence = ["shift", name.lower()] if name.isupper() else [name]
            qmp(conn, stream, "input-send-event", events=[
                {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": k}}}
                for down in (True, False) for k in (sequence if down else reversed(sequence))])
        time.sleep(0.16)

    def mouse(dx=0, dy=0, down=None):
        events = [{"type": "rel", "data": {"axis": axis, "value": value}}
                  for axis, value in (("x", dx), ("y", dy)) if value]
        if down is not None:
            events.append({"type": "btn", "data": {"down": down, "button": "left"}})
        qmp(conn, stream, "input-send-event", events=events)
        time.sleep(0.15)

    key("f4")
    wait(b"WINDOW_VIEW")
    keys("6", "f5", "7", "tab")
    shot("windows")
    keys("A", "0", "left", "O", "delete", "S", "x", "backspace", "ret", "1", "2", "3")
    shot("edited")
    keys("tab")
    shot("focus")
    keys("x")
    shot("inactive")
    keys("spc")
    shot("running")
    time.sleep(0.55)
    shot("later")
    keys("spc")
    shot("paused")
    time.sleep(0.32)
    shot("still")
    keys("right", "ret", "tab")
    shot("reset")
    key("esc")
    wait(b"SYSTEM_VIEW")
    key("f4")
    wait(b"WINDOW_VIEW", 2)
    shot("reopened")
    mouse(100, -100)
    mouse(40, -45)
    shot("pointer")
    mouse(down=True)
    mouse(-110, 30)
    mouse(-110, 30)
    shot("drag")
    mouse(110, -30)
    mouse(110, -30)
    mouse(down=False)
    shot("restored")
    mouse(down=True)
    keys("tab")
    mouse(-40, 20)
    mouse(down=False)
    mouse(40, -20)
    shot("released")
    keys("tab")
    for _ in range(5):
        mouse(-107, 11)
    mouse(down=True)
    mouse(down=False)
    mouse(-50, 20)
    keys("B", "end")
    shot("insert")
    key("esc")
    wait(b"SYSTEM_VIEW", 2)
    shot("returned")


def text_position(frame, width, text, chinese=False):
    """从一行最密集的笔画定位，复核整个字串，不依赖窗口坐标。"""
    if chinese:
        cell, height, pad = 20, 24, 6
        masks = boot_font.rasterize(text, 32, height, "Microsoft YaHei UI", 18, 400)
    else:
        cell, height, pad = 10, 20, 3
        masks = boot_font.rasterize(text, 16, height, "Consolas", 16, 400)
    lines = [bytearray() for _ in range(height)]
    for i in range(len(text)):
        for y, line in enumerate(lines):
            for x in range(pad, pad + cell):
                word = masks[(i * height + y) * (2 if chinese else 1) + x // 16]
                line.append((word >> (4 * (x % 16)) & 15) * 17)
    index = min(range(height), key=lambda y: lines[y].count(0))
    offset = frame.find(lines[index])
    while offset >= 0:
        start = offset - index * width
        if start >= 0 and all(frame.startswith(line, start + y * width) for y, line in enumerate(lines)):
            return start % width, start // width
        offset = frame.find(lines[index], offset + 1)
    raise RuntimeError(f"实际显卡输出中找不到 {text!r}")


def without_time(frame, width, height):
    # 只剔除 Dock 的 HH:MM 字框，保留整个工作区和其余状态图标。
    if width < 720:
        return frame
    fixed = bytearray(frame)
    for y in range(height-46, height-26):
        start = y * width + width - 74
        fixed[start:start+54] = bytes(54)
    return bytes(fixed)


def verify(path, read_frame):
    width, height, first = read_frame(path / "windows.ppm")

    def screen(name):
        w, h, frame = read_frame(path / f"{name}.ppm")
        if (w, h) != (width, height):
            raise RuntimeError("窗口运行中分辨率改变")
        if name in ("system", "returned"):
            return frame
        return without_time(frame, width, height)

    a, ay = text_position(first, width, "便笺", True)
    b, by = text_position(first, width, "秒表", True)
    edited, focused = screen("edited"), screen("focus")
    x, y = text_position(edited, width, "AOS")
    if not (a < x < b and ay < y and text_position(edited, width, "123") == (x, y + 26)):
        raise RuntimeError("便笺的光标编辑或换行出错")
    if focused == edited or focused != screen("inactive"):
        raise RuntimeError("焦点切换失败或非活动窗口收到输入")
    running, later = screen("running"), screen("later")
    text_position(running, width, "暂停", True)
    paused = screen("paused")
    text_position(paused, width, "继续", True)
    if paused != screen("still") or running == later:
        raise RuntimeError("秒表未运行或暂停后仍在走时")
    changes = [(i % width, i // width) for i, (u, v) in enumerate(zip(running, later)) if u != v]
    if any(px <= b or not by + 60 < py < by + 180 for px, py in changes):
        raise RuntimeError("时钟重绘破坏了数字区以外的画面")
    if screen("reset") != edited or screen("reopened") != edited:
        raise RuntimeError("重置或重新打开后窗口状态不一致")
    drag_x, drag_y = text_position(screen("drag"), width, "秒表", True)
    if not (a < drag_x < b - 140 and drag_y > by + 20):
        raise RuntimeError("未通过鼠标将秒表拖到便笺前")
    restored = screen("restored")
    # 去掉鼠标自身的覆盖范围，验证移走上层窗口后所有内容都已复原。
    if restored == focused or any(not (b+38 <= i % width <= b+64 and by <= i // width <= by+34)
                                  for i, (u, v) in enumerate(zip(focused, restored)) if u != v):
        raise RuntimeError("鼠标拖动后窗口未还原或有残影")
    if screen("released") != screen("pointer"):
        raise RuntimeError("拖动时切换焦点没有释放鼠标捕获")
    if text_position(screen("insert"), width, "ABOS") != (x, y):
        raise RuntimeError("鼠标未能切换至便笺并定位插入点")
    home, returned = screen("system"), screen("returned")
    top = (height // 2 - 86) * width
    end = top + width * 64
    if home[:top] != returned[:top] or home[end:] != returned[end:]:
        raise RuntimeError("退出窗口后未恢复系统页")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()
