"""三次冷启动共用一块独立数据盘，检查 Dock 操作、显示和应用目录。"""
import data_volume as vol
import time

from desktop_check import controls
from window_check import text_position


CASES = ("dock", "dock-restore", "dock-install")
ORDER = ("Ashell", "便笺", "回收站", "秒表", "任务管理器", "文件管理", "我的电脑")


def seed(path):
    # 在旧盘回收站中保留一个有内容的文件，模拟校验损坏的桌面配置。
    raw = bytearray(path.read_bytes())
    vol.seed(raw, {b"kept.txt": (b"keep", 8, 1)}, bytes([65, 1, 31])+bytes(9))
    path.write_bytes(raw)
    return bytes(raw)


def verify_disk(path, original, phase):
    raw = path.read_bytes()
    _, _, meta = vol.current(raw)
    if raw[2*vol.META:] != original[2*vol.META:] or meta[32:] != original[32:vol.META]:
        raise RuntimeError("保存 Dock 改动了文件内容、目录或回收站")
    installed, pins, notes, watch = {
        "dock": (0x7f, 0x7b, 0x21, 0x41),
        "dock-restore": (0x5f, 0x5b, 255, 255),
        "dock-install": (0x7f, 0x5a, 255, 255),
    }[phase]
    if meta[20:31] != bytes([65, 1, installed, pins, 0, 1, 2, 255, 255, notes, watch]):
        raise RuntimeError(f"{phase} 的安装、固定或快捷方式布局未正确写盘：{meta[20:32].hex()}")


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

    def drag(start, end, preview=None):
        point(*start)
        button(True)
        time.sleep(.6)
        point(*end)
        if preview:
            time.sleep(.14)
            shot(preview)
        button(False)
        time.sleep(.15)

    keys("f4")
    wait(b"WINDOW_VIEW")
    case = serial.parent.name
    if case == "dock":
        click(500, 762)
        capture("library", "所有应用")
        keys(*"jian")
        capture("search-notes", "便笺")
        keys("z")
        capture("search-empty", "没有应用")
        keys(*(["backspace"] * 5))
        capture("search-reset", "所有应用")
        keys("f5")
        point(724, 762)
        button(True)
        point(666, 690)
        button(False)
        point(940, 260)
        shot("cancelled")
        drag((724, 762), (273, 157), "preview")
        keys("f5")
        click(776, 685)
        capture("pinned", "取消固定")
        drag((562, 523), (485, 157))
        point(940, 260)
        shot("placed")
        drag((485, 157), (61, 49))
        point(940, 260)
        shot("occupied")
        keys("f5")
        capture("originals", "所有应用")
        keys("f5")
        click(273, 157)
        keys("f6")
        click(1106, 762)
        capture("status", "输入法")
        click(1030, 680)
        capture("restored", "写点什么…")
        keys("f7", "esc")
        wait(b"SYSTEM_VIEW")
        keys("f4")
        wait(b"WINDOW_VIEW", 2)
        shot("saved")
    elif case == "dock-restore":
        drag((485, 157), (591, 267))
        shot("moved")
        drag((591, 267), (708, 762), "remove")  # 避开按钮中央的文字
        click(61, 49)
        click(750, 539)
        capture("manager", "应用管理")
        click(734, 319)  # 卸载便笺
        keys("f7", "f5", "6")
        capture("uninstalled", "所有应用")
    else:
        keys("f5", "6")
        capture("absent", "所有应用")
        keys("f5", "1")
        click(750, 539)
        click(734, 319)  # 重新安装
        keys("f7", "f5", "up", "spc")
        capture("installed", "所有应用")
        keys("down", "down", "ret")
        capture("launched", "写点什么…")
    keys("esc")
    wait(b"SYSTEM_VIEW", 2 if case == "dock" else 1)


def verify(path, read_frame):
    def screen(name):
        w, h, frame = read_frame(path / f"{name}.ppm")
        if (w, h) != (1280, 800):
            raise RuntimeError("Dock 键鼠验收需要默认的 1280 × 800 画面")
        return frame

    def label(frame, text):
        return text_position(frame, 1280, text, not text.isascii())

    def library(name, notes=True):
        frame = bytearray(screen(name))
        # 去掉左侧快捷方式，保证识别的是列表中的原应用。
        for row in range(800):
            frame[row*1280:row*1280+469] = bytes(469)
        label(frame, "所有应用")
        order = [s for s in ORDER if notes or s != "便笺"]
        # ASCII 字框高 20，汉字高 24，以中心线对齐。
        points = []
        for text in order:
            x, y = label(frame, text)
            points.append((x, y + (10 if text.isascii() else 12)))
        if not all(x == points[0][0] and y == points[0][1]+54*i
                   for i, (x, y) in enumerate(points)):
            raise RuntimeError(f"应用列表拼音顺序或行距异常：{points}")
        if not notes:
            try:
                label(frame, "便笺")
            except RuntimeError:
                return
            raise RuntimeError("卸载后仍有便笺入口")

    desktop = screen("desktop")
    label(desktop, "01:23")  # 验证 RTC 的 UTC+8 跨日和前导零
    if path.name == "dock":
        library("library")
        if label(desktop, "我的电脑")[0] > 80:
            raise RuntimeError("损坏配置未回退到默认布局")
        clean = bytearray(screen("cancelled"))
        for y in range(258, 282):
            clean[1280*y+938:1280*y+958] = bytes(20)
        if clean != desktop:
            raise RuntimeError("短按移出图标后意外启动或改变了布局")
        preview = screen("preview")
        placed = screen("placed")
        if (label(preview, "便笺") != (253, 192) or label(placed, "便笺") != (253, 192)
                or label(placed, "秒表") != (465, 192) or placed == preview):
            raise RuntimeError("从 Dock 或应用列表拖放时预览、快捷方式位置异常")
        if screen("occupied") != placed:
            raise RuntimeError("放置到已占用位置时破坏了原有图标")
        library("originals")
        status = screen("status")
        for text in ("输入法", "英文", "音量", "不可用", "UTC+8"):
            label(status, text)
        label(screen("restored"), "写点什么…")
    elif path.name == "dock-restore":
        saved = path.parent / "dock/saved.ppm"
        if desktop != read_frame(saved)[2]:
            raise RuntimeError("冷启动后 Dock 或桌面与关机前不一致")
        saved.unlink()
        if label(screen("moved"), "秒表") != (571, 302):
            raise RuntimeError("移动后的快捷方式未出现在目标位置")
        label(screen("remove"), "移除快捷方式")
        label(screen("manager"), "应用管理")
        library("uninstalled", notes=False)
    else:
        library("absent", notes=False)
        library("installed")
        label(screen("launched"), "写点什么…")
    for ppm in path.glob("*.ppm"):
        if path.name != "dock" or ppm.stem != "saved":
            ppm.unlink()
