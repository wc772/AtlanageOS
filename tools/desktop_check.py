"""在独立数据盘上验收桌面、窗口生命周期、跨进程文件操作及跨启动恢复。"""
import data_volume
import time

from window_check import text_position


CASES = {
    "desktop": ["FILE_WRITE", "FILE_READ", "FILE_READ", "FILE_WRITE", "TRASH"],
    "recover": ["RESTORE", "FILE_READ", "FILE_WRITE", "FILE_READ",
                "FILE_READ", "FILE_WRITE", "FILE_READ"],
}


def controls(conn, stream, serial, deadline, shot, qmp, read_frame):
    def send(*events):
        qmp(conn, stream, "input-send-event", events=list(events))

    def keys(*names):
        for name in names:
            code = {" ": "spc", ".": "dot"}.get(name, name)
            chord = code.split("+")
            send(*[{"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": key}}}
                   for down in (True, False) for key in (chord if down else reversed(chord))])
        time.sleep(.25)

    def wait(marker, count=1):
        while time.monotonic() < deadline:
            text = serial.read_bytes()
            if text.count(b"AOS:" + marker) >= count:
                return
            if b"WINDOW_OFFLINE" in text or b"KERNEL_FAILED" in text:
                break
            time.sleep(.02)
        shot("timeout")
        raise RuntimeError(f"桌面未完成 {marker}，见 {serial}")

    def move(dx, dy):
        while dx or dy:
            x, y = (min(110, max(-110, n)) for n in (dx, dy))
            send(*[{"type": "rel", "data": {"axis": axis, "value": value}}
                   for axis, value in (("x", x), ("y", y)) if value])
            dx -= x
            dy -= y
            time.sleep(.055)

    def button(down):
        send({"type": "btn", "data": {"button": "left", "down": down}})
        time.sleep(.13)

    def capture(name, expected):
        # 写盘、跨进程输入和重绘可能跨越多个调度片；按实际画面同步。
        end = min(deadline, time.monotonic()+4)
        while True:
            shot(name)
            width, _, frame = read_frame(serial.parent / (name+".ppm"))
            try:
                text_position(frame, width, expected, not expected.isascii())
                return
            except RuntimeError:
                if time.monotonic() >= end:
                    raise RuntimeError(f"{name} 等待 {expected} 超时，见 {serial.parent}")
                time.sleep(.05)

    return keys, wait, move, button, capture


def clients(conn, stream, serial, deadline, shot, qmp, read_frame):
    keys, wait, move, button, capture = controls(conn, stream, serial, deadline, shot, qmp, read_frame)
    keys("f4")
    wait(b"WINDOW_VIEW")
    restore = serial.parent.name == "panels-restore"
    if not restore:
        keys("5", *"install counter.aop", "ret")
        capture("installed", "OK")
        keys("f7", "f5", "down", "down", " ")
        capture("pinned", "counter")
        keys("ret")
    else:
        # 默认五个固定项加上计数器和应用列表，计数器位于最右侧。
        move(168, 362)
        button(True)
        button(False)
    wait(b"SPAWN")
    capture("running", "Counter  000")
    if not restore:
        move(-82, -11)
        button(True)
        button(False)
        capture("incremented", "Counter  001")
        move(156, 0)
        button(True)
        button(False)
        capture("reset", "Counter  000")
        move(-80, 60)
        button(True)
        button(False)
    else:
        button(True)
        button(False)
        shot("minimized")
        width, _, frame = read_frame(serial.parent/"minimized.ppm")
        try:
            text_position(frame, width, "Counter  000")
        except RuntimeError:
            pass
        else:
            raise RuntimeError("点击已固定的应用未收起原窗口")
        button(True)
        button(False)
        capture("restored", "Counter  000")
        keys("f7")
    wait(b"RECLAIMED", 2)
    if restore:
        keys("f5", "5", *"uninstall counter.user", "ret")
        capture("uninstalled", "OK")
    keys("esc")
    wait(b"SYSTEM_VIEW")


def exercise(conn, stream, serial, deadline, shot, qmp, read_frame):
    keys, wait, move, button, capture = controls(conn, stream, serial, deadline, shot, qmp, read_frame)

    def click(dx, dy):
        move(dx, dy)
        button(True)
        button(False)

    keys("f4")
    wait(b"WINDOW_VIEW")
    if serial.parent.name == "desktop":
        keys("f5")
        shot("menu")
        keys("5")
        keys(*"write draft.txt hello", "ret")
        capture("terminal", "Saved")
        keys("f6")
        shot("minimized")
        click(28, 372)
        # 光标松开才开始从 Dock 还原，等待工作区回到原始终端帧。
        w, h, expected = read_frame(serial.parent / "terminal.ppm")
        area = w * (h - 76)
        end = min(deadline, time.monotonic()+4)
        while True:
            shot("restored")
            if read_frame(serial.parent / "restored.ppm")[2][:area] == expected[:area]:
                break
            if time.monotonic() >= end:
                raise RuntimeError("还原动效后终端未回到原位")
            time.sleep(.04)
        keys("f5", "2")
        shot("files")
        keys("ret", "8")
        shot("edit")
        keys("f8", "delete")
        capture("deleted", "暂无文件")
        keys("tab")
        keys(*"cat draft.txt", "ret")
        keys(*"write draft.txt lost", "ret")
        capture("protected", "Restore this file from Trash first")
        keys("f5", "4")
        shot("tasks")
        time.sleep(1.25)
        shot("tasks-later")
        keys("f7", "f7", "f7")
        shot("closed")
    else:
        click(-578, -134)
        shot("trash")
        keys("ret")
        capture("empty", "回收站为空")
        keys("f7")
        click(0, -216)
        shot("computer")
        keys("ret", "ret")
        shot("recovered")
        keys("f7", "f5", "6", *"createx", "shift+left", "d")
        capture("replace-selection", "created")
        keys("ctrl+a", "ctrl+x", "ctrl+v", "ctrl+a", "ctrl+c")
        capture("copied", "created")
        keys("f7", "f5", "2")
        keys("n", *"new.txt", "ret", "ctrl+v")
        capture("pasted", "created")
        keys("ctrl+s")
        wait(b"FILE_WRITE")
        capture("created", "draft.txt")
        keys("s")
        capture("by-name", "名称")
        keys("s")
        capture("by-size", "大小")
        keys("s", "slash", *"newx")
        capture("no-match", "暂无文件")
        keys("backspace", "ret")
        capture("filtered", "new.txt")
        keys("backspace", "down")
        keys("f5", "5", *"cat draft.txt", "ret")
        capture("reread", "hello8")
        # 编辑期间从终端写入，检查保存时的版本冲突。
        keys("f5", "2", "ret", "x")
        keys("f5", "5", *"write new.txt latest", "ret")
        keys("f5", "2", "f8")
        capture("conflict", "文件已变更")
    keys("esc")
    wait(b"SYSTEM_VIEW")


def verify_disk(path, deleted):
    items = data_volume.entries(path.read_bytes())
    trash = sum(1 for _, flags, _ in items.values() if flags & 8)
    files = {name: data for name, (data, _, _) in items.items()}
    expected = {b"draft.txt": b"hello8"}
    if not deleted:
        expected[b"new.txt"] = b"latest"
    if files != expected or trash != int(deleted):
        raise RuntimeError(f"文件内容或回收站状态异常：{files!r}, trash={trash}")


def verify(path, read_frame):
    width, height, desktop = read_frame(path / "desktop.ppm")

    def screen(name, *texts):
        w, h, frame = read_frame(path / f"{name}.ppm")
        if (w, h) != (width, height):
            raise RuntimeError("桌面分辨率异常")
        for text in texts:
            text_position(frame, width, text, not text.isascii())
        return frame

    screen("desktop", "我的电脑", "回收站", "文件管理")
    if path.name == "desktop":
        screen("menu", "便笺", "任务管理器", "秒表", "Ashell")
        terminal = screen("terminal", "Saved")
        restored = screen("restored", "Saved")
        workspace = width * (height-76)
        if (terminal[:workspace] != restored[:workspace] or
                screen("minimized")[:workspace] != desktop[:workspace] or
                screen("closed")[:workspace] != desktop[:workspace]):
            raise RuntimeError("Dock 恢复、最小化或关闭窗口失败")
        screen("files", "draft.txt", "打开")
        screen("edit", "hello8", "保存")
        screen("deleted", "暂无文件")
        screen("protected", "File not found", "Restore this file from Trash first")
        tasks = screen("tasks", "clock.user", "pulse.user", "ashell.user", "windows.user")
        if tasks[:workspace] == screen("tasks-later")[:workspace]:
            raise RuntimeError("任务管理器未更新进程统计")
    else:
        screen("trash", "draft.txt", "还原")
        screen("empty", "回收站为空")
        screen("computer", "空闲内存", "空闲文件槽")
        screen("recovered", "hello8")
        screen("created", "draft.txt", "new.txt")
        for name, first, last in (("by-name", "draft.txt", "new.txt"), ("by-size", "new.txt", "draft.txt")):
            frame = screen(name)
            if text_position(frame, width, first)[1] >= text_position(frame, width, last)[1]:
                raise RuntimeError(f"文件排序错误：{name}")
        filtered = screen("filtered", "new.txt")
        try:
            text_position(filtered, width, "draft.txt")
        except RuntimeError:
            pass
        else:
            raise RuntimeError("搜索结果仍包含不匹配文件")
        screen("reread", "hello8")
        screen("conflict", "文件已变更")
    for ppm in path.glob("*.ppm"):
        ppm.unlink()
