"""由已封装的验证包生成离线任务面板，截图和统计均来自本次构建。"""
import argparse
import base64
import hashlib
import html
import json
import zipfile
from pathlib import Path


VIEWS = (
    ("桌面演示", "菜单展开、窗口收起、鼠标贴靠、主题与桌面切换", ""),
    ("启动与搜索", "F5 打开应用库，按拼音搜索，长按拖到桌面", "dock/library"),
    ("任务视图", "Ctrl+Tab 查看四个桌面，M 移动选中的窗口", "workspace/overview"),
    ("窗口贴靠", "右键标题栏选择布局，也可以用 F11 和 F12 分屏", "workspace/tiled"),
    ("主题与壁纸", "Ctrl+I 打开设置，7 切换主题，2 切换壁纸", "tools/theme-Iris"),
    ("辅助显示", "高对比度、两倍指针、减少动画", "tools/large-pointer"),
    ("通知与专注", "Ctrl+N 查看通知、勿扰模式与专注计时", "workspace/notice"),
    ("快捷设置", "Ctrl+Q 调整外观、联网、音量和输入法", "workspace/quick"),
    ("文件管理", "目录搜索、排序、复制和移动，重名时保留原文件", "recover/by-size"),
    ("编辑保护", "关闭文件前保存、放弃修改或继续编辑", "workspace/confirm"),
    ("剪贴板历史", "Ctrl+Alt+V 选择近期短文本，Delete 清空", "workspace/clipboard"),
    ("截图标注", "Ctrl+Shift+S 框选，打开 BMP 按 M 画线，Ctrl+S 另存", "workspace/ink"),
    ("独立进程", "原生应用通过面板接口接收输入、更新内容", "panels/incremented"),
    ("网络与浏览", "站内链接与前进、后退；当前为文本浏览器", "network/link"),
)


def uri(content, mime):
    return f"data:{mime};base64," + base64.b64encode(content).decode("ascii")


def render(folder):
    checks = {}
    for entry in (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, file = entry.split("  ")
        if Path(file).name != file or hashlib.sha256((folder / file).read_bytes()).hexdigest() != digest:
            raise ValueError(f"校验失败：{file}")
        checks[file] = digest
    movie = "AOS-desktop.mp4"
    film = uri((folder / movie).read_bytes(), "video/mp4") if movie in checks else None
    with zipfile.ZipFile(folder / "verification.zip") as z:
        tcg, whpx = (json.loads(z.read(tag + "/verified.json")) for tag in ("tcg", "whpx"))
        if tcg["sha256"] != whpx["sha256"]:
            raise ValueError("两组验证使用的镜像不一致")
        shots = {n[4:-4]: uri(z.read(n), "image/png") for n in z.namelist()
                 if n.startswith("tcg/") and n.endswith(".png")}
    title = html.escape(folder.name.replace("AOS-", "AOS "))
    buttons, slides = [], []
    for label, caption, key in VIEWS:
        if not key and not film:
            continue
        idx = len(buttons)
        buttons.append(f'<button data-page="{idx}" aria-pressed="{str(idx == 0).lower()}">'
                       f'<b>{idx+1:02d}</b>{label}<span aria-hidden="true">↗</span></button>')
        if key:
            media = f'<img alt="{label}" src="{shots[key]}">'
        else:
            media = f'<video controls playsinline preload="metadata" poster="{shots["normal/desktop"]}" src="{film}"></video>'
        slides.append(f'<figure {"" if idx == 0 else "hidden"}>{media}<figcaption>'
                      f'<strong>{label}</strong>{caption}</figcaption></figure>')
    stats = f'{len(tcg["passed"])} 个 TCG 场景 · {len(whpx["passed"])} 个 WHPX 场景 · {tcg["vm_sessions"]+whpx["vm_sessions"]} 次虚拟机启动'
    cases = "".join(f'<code>{html.escape(name)}</code>' for name in tcg["passed"])
    page = TEMPLATE.replace("@TITLE@", title).replace("@STATS@", stats).replace("@CASES@", cases)
    page = page.replace("@TABS@", "".join(buttons)).replace("@SLIDES@", "".join(slides))
    dest = folder / "AOS-Board.html"
    dest.write_text(page, encoding="utf8")
    print(dest.resolve())
    return dest


TEMPLATE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>@TITLE@ · 任务面板</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#eef5ff;background:#0b1120;font:15px/1.6 "Microsoft YaHei UI",sans-serif}
main{max-width:1410px;margin:auto;padding:26px 4vw 60px}header,.wrap,button,figcaption{display:flex;align-items:center}
header{justify-content:space-between;flex-wrap:wrap;gap:12px;padding-bottom:20px}
h1{margin:0;font-size:26px;letter-spacing:-.6px}h1 em{color:#8faccb;font:500 16px/1.5 "Segoe UI";margin-right:14px}
.stat{color:#a7dcd6;font-size:14px}.stat:before{content:"";display:inline-block;background:#67e9b7;border-radius:50%;width:8px;height:8px;margin-right:10px}
.wrap{align-items:flex-start;gap:24px}nav{width:211px;flex:none;display:grid;gap:3px}
button{background:none;border:0;border-radius:9px;color:#a9bcd4;font:inherit;padding:8px 13px;cursor:pointer;gap:14px;text-align:left}
button:hover{background:#17243a}button[aria-pressed=true]{background:#233e67;color:white;box-shadow:inset 3px 0 #71cfff}
button b{font:13px Consolas;color:#809bc0}button span{margin-left:auto;color:#71cfff;opacity:0}button[aria-pressed=true] span{opacity:1}
article{min-width:0;flex:1}figure{margin:0;border:1px solid #304466;background:#121e32;border-radius:15px;overflow:hidden}
video,img{display:block;width:100%;aspect-ratio:1.6;object-fit:contain;background:#050912}
figcaption{gap:16px;flex-wrap:wrap;padding:13px 19px;color:#b0c4de}strong{color:white;font-size:17px}
p,details{color:#98b0ce}details{border-top:1px solid #273754;padding:16px 0;margin-top:20px}
summary{cursor:pointer;color:#d4e6ff}code{display:inline-block;font:14px Consolas;background:#17233a;color:#c1d7eb;padding:5px 9px;border-radius:5px;margin:5px 5px 0 0}
@media(max-width:840px){.wrap{flex-direction:column;gap:14px}nav{display:flex;width:100%;overflow:auto}button{white-space:nowrap;padding:8px 10px}button span{display:none}h1{font-size:23px}figcaption{gap:5px}figcaption strong{width:100%}}
</style><main><header><h1><em>@TITLE@</em>桌面任务面板</h1><div class="stat">@STATS@</div></header>
<div class="wrap"><nav aria-label="验收画面">@TABS@</nav><article aria-live="polite">@SLIDES@
<p>在本机发行目录双击 <code>Start-AOS.cmd</code> 启动可写安装盘。Live ISO 使用临时数据盘。</p></article></div>
<details><summary>查看全部 TCG 验收场景</summary>@CASES@</details>
<p>验证环境：x86-64 QEMU Q35 / OVMF。图像和视频来自虚拟机。真机驱动、通用 3D 加速、完整网页引擎和 Windows 应用兼容性不在本次通过范围内。</p>
</main><script>
const tabs=Array.from(document.querySelectorAll("nav button")),pages=Array.from(document.querySelectorAll("figure"));
function show(n){tabs.forEach((el,i)=>{el.setAttribute("aria-pressed",i===n);pages[i].hidden=i!==n;
if(i!==n) pages[i].querySelector("video")?.pause()})}
tabs.forEach((el,i)=>{el.onclick=()=>show(i);el.onkeydown=e=>{if(!["ArrowDown","ArrowUp","ArrowRight","ArrowLeft"].includes(e.key))return;
e.preventDefault();let n=(i+(["ArrowDown","ArrowRight"].includes(e.key)?1:-1)+tabs.length)%tabs.length;show(n);tabs[n].focus()}});
</script></html>"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    render(cli.parse_args().folder)
