"""在 Windows 构建时栅格化启动所需的几行字；目标机只读取 4 位覆盖率。"""
import ctypes as c
from ctypes import wintypes as w
import re
import struct

import desktop_icons


LABELS = {
    "NO_KERNEL": "无法打开内核",
    "BAD_KERNEL": "无法加载内核镜像",
    "NO_MEMORY": "无法分配启动内存",
    "BAD_EXIT": "固件退出失败",
    "BAD_HANDOFF": "启动信息无效",
    "INIT_FAILED": "内核初始化失败",
    "STOPPED": "系统已停止",
    "UPTIME": "运行时间",
    "MEMORY": "空闲内存",
    "DISPLAY": "屏幕分辨率",
    "LOGS": "启动日志",
    "TASKS": "用户进程",
    "STATE": "状态",
    "MESSAGES": "已接收",
    "WAITING": "等待消息",
    "INPUT": "等待输入",
    "ASHELL": "Ashell",
    "WINDOWS": "桌面",
    "DISK_ERROR": "无法挂载磁盘",
    "PROGRAM_ERROR": "无法加载用户程序",
    "SLEEPING": "休眠",
    "READY": "就绪",
    "EXITED": "已退出",
    "FAULTED": "异常退出",
    "BACK": "返回",
}
CHARS = "".join(chr(n) for n in range(32, 127))


def rasterize(texts, width, height, face, size, weight):
    # 32 位、从上往下的 DIB；禁止 ClearType，目标可能为 RGB 或 BGR。
    gdi, user = c.WinDLL("gdi32"), c.WinDLL("user32")
    dc = c.c_void_p
    gdi.CreateCompatibleDC.restype = dc
    gdi.CreateDIBSection.restype = dc
    gdi.CreateFontW.restype = dc
    gdi.SelectObject.restype = dc
    canvas = dc(gdi.CreateCompatibleDC(None))
    header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = dc()
    bitmap = dc(gdi.CreateDIBSection(canvas, header, 0, c.byref(bits), None, 0))
    font = dc(gdi.CreateFontW(-size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, face))
    try:
        if not (canvas and bitmap and bits and font):
            raise OSError("创建启动字形缓冲区失败")
        gdi.SelectObject(canvas, bitmap)
        gdi.SelectObject(canvas, font)
        gdi.SetTextColor(canvas, 0xffffff)
        gdi.SetBkColor(canvas, 0)
        rows = []
        for text in texts:
            rect = w.RECT(0, 0, width, height)
            c.memset(bits, 0, width * height * 4)
            if not user.DrawTextW(canvas, text, -1, c.byref(rect), 0x825):
                raise OSError(f"绘制启动字形失败：{text}")
            gdi.GdiFlush()
            raw = c.string_at(bits, width * height * 4)[::4]
            rows.extend(sum((b >> 4) << (4 * j) for j, b in enumerate(raw[i:i+16]))
                        for i in range(0, len(raw), 16))
        return rows
    finally:
        gdi.DeleteDC(canvas)
        gdi.DeleteObject(font)
        gdi.DeleteObject(bitmap)


def write_masks(out, name, masks):
    out.write(f"有 u64 {name}[{len(masks)}]=[\n")
    for i in range(0, len(masks), 12):
        out.write(",".join(hex(n) for n in masks[i:i+12]) + ",\n")
    out.write("];\n")


def window_font(path, sources):
    """为独立用户镜像提取标签用字，避免把整套启动资源带入程序槽。"""
    chars = set()
    for source in sources:
        for text in re.findall(r'"([^"\n]*)"', source.read_text(encoding="utf-8")):
            chars.update(c for c in text if ord(c) > 127)
    chars = "".join(sorted(chars))
    with path.open("w", encoding="utf-8") as out:
        out.write(f"预处理.有 UI_CHARS {len(chars)}\n")
        out.write(f"有 u32 ui_codes[{len(chars)}]=[{','.join(str(ord(c)) for c in chars)}];\n")
        write_masks(out, "ui_ascii", rasterize(CHARS, 16, 20, "Consolas", 16, 400))
        write_masks(out, "ui_han", rasterize(chars, 32, 24, "Microsoft YaHei UI", 18, 400))
        write_masks(out, "ui_timer", rasterize("0123456789:.", 32, 56, "Segoe UI", 46, 400))
        write_masks(out, "ui_icons", list(desktop_icons.masks(32)))
        write_masks(out, "ui_shortcuts", list(desktop_icons.masks(48)))


def generate(path):
    labels = rasterize(LABELS.values(), 192, 32, "Microsoft YaHei UI", 18, 400)
    letters = rasterize(CHARS, 16, 20, "Consolas", 16, 400)
    clock = rasterize("0123456789:", 32, 64, "Segoe UI", 52, 400)
    with path.open("w", encoding="utf-8") as out:
        for index, key in enumerate(LABELS):
            out.write(f"预处理.有 LABEL_{key} {index}\n")
        for name, masks in (("label_masks", labels), ("glyph_masks", letters), ("clock_masks", clock)):
            write_masks(out, name, masks)
