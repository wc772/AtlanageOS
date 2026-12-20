"""为已打包的预览版导出源码、测试凭证和校验清单，不收集用户盘或调试转储。"""
import argparse
import json
from pathlib import Path
import zipfile

import aos
import desktop_board
import release
from check_native import ROOT


def sources():
    paths = {Path(n) for n in (".gitignore", ".gitattributes", "README.md", "SHA256.json",
                               "toolchain/LICENSE", "arch/x86_64/ap.asm", "user/ime/LICENSE.txt",
                               "user/ime/syllables.txt", "user/ime/words.txt")}
    paths.update(Path(n) for n in json.loads((ROOT/"SHA256.json").read_text(encoding="utf-8")))
    for name in ("arch", "boot", "drivers", "kernel", "runtime", "user"):
        paths.update(p.relative_to(ROOT) for p in (ROOT/name).rglob("*.at"))
    for folder, glob in (("tools", "*.py"), ("docs", "*.md"), ("toolchain/engineering", "*.md")):
        paths.update(p.relative_to(ROOT) for p in (ROOT/folder).glob(glob))
    paths.update(Path("vendor")/n for n in ("bearssl-0.6.tar.gz", "isrg1391.der", "isrg543.der", "BearSSL-LICENSE.txt"))
    paths.update(Path("tools/tls")/n for n in ("client.c", "string.h"))
    return sorted(p for p in paths if p.is_relative_to(".") and ".." not in p.parts)


def bundle(output, tcg, whpx):
    package = output/f"AOS-{release.VERSION}.aos"
    version, parts = release.unpack(package)
    digests = {k: release.sha(v) for k, v in parts.items()}
    iso = output/"AOS-Live.iso"
    if version != release.VERSION or iso.read_bytes() != release.iso(release.fat16(parts, "live", version)):
        raise ValueError("ISO 与系统包不一致")
    reports = {}
    for name, folder, cases in (("tcg", tcg, aos.CASES), ("whpx", whpx, ("normal", "persist", "iso", "panels"))):
        report = json.loads((folder/"verified.json").read_text(encoding="utf-8"))
        if (report["sha256"] != digests or report["accelerator"] != name or
                not set(report["passed"]).issuperset(cases) or len(report["serial"]) != report["vm_sessions"]):
            raise ValueError(f"{name} 未覆盖本次发行构建")
        entries = sum((folder/n).read_bytes().count(b"AOS:EFI_ENTRY") for n in report["serial"])
        if entries != report["efi_entries"]:
            raise ValueError(f"{name} 串口记录不完整")
        reports[name] = report
    archive = output/f"AOS-{version}-source.zip"
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for p in sources():
            z.write(ROOT/p, "AtlanageOS/"+p.as_posix())
    with zipfile.ZipFile(archive) as z:
        if z.testzip() or any(z.read("AtlanageOS/"+p.as_posix()) != (ROOT/p).read_bytes() for p in sources()):
            raise RuntimeError("源码归档复核失败")
    evidence = output/"verification.zip"
    with zipfile.ZipFile(evidence, "x", zipfile.ZIP_DEFLATED) as z:
        for name, report in reports.items():
            base = tcg if name == "tcg" else whpx
            group_reports = [n+".json" for n in report.get("groups", [])]
            for item in ["verified.json", *group_reports, *report["serial"]]:
                z.write(base/item, name+"/"+item)
        for item in ("normal/desktop.png", "recover/by-size.png", "recover/pasted.png", "network/link.png", "terminal/ashell.png", "windows/windows.png", "panels/incremented.png", "modules/ashell.png",
                     "bootstrap/ashell.png", "bootstrap/bootstrap.json", "tools/english.png", "tools/light.png", "gpu/mirror.png",
                     "workspace/overview.png", "workspace/tiled.png", "workspace/context.png", "workspace/image.png",
                     "workspace/confirm.png", "workspace/notice.png", "workspace/summit.png", "workspace/quick.png",
                     "dock/library.png", "tools/theme-Iris.png", "tools/theme-Mint.png", "tools/corner-preview.png",
                     "tools/large-pointer.png", "workspace/ink.png", "workspace/clipboard.png", "workspace/found-file.png"):
            z.write(tcg/item, "tcg/"+item)
    launcher = output/"Start-AOS.cmd"
    launcher.write_text('@echo off\npushd "%~dp0..\\.." || exit /b 1\n'
                        'python -B -X utf8 tools\\release.py run "%~dp0installed" %*\n'
                        'set "aos_result=%errorlevel%"\npopd\nif not "%aos_result%"=="0" pause\n'
                        'exit /b %aos_result%\n', encoding="ascii")
    checks = "".join(f"{release.sha(p.read_bytes())}  {p.name}\n" for p in (package, iso, archive, evidence, launcher))
    movie = output/"AOS-desktop.mp4"
    if movie.is_file():
        checks += f"{release.sha(movie.read_bytes())}  {movie.name}\n"
    (output/"SHA256SUMS").write_text(checks, encoding="ascii")
    board = desktop_board.render(output)
    checks += f"{release.sha(board.read_bytes())}  {board.name}\n"
    (output/"SHA256SUMS").write_text(checks, encoding="ascii")
    print(checks)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("tcg", type=Path)
    cli.add_argument("whpx", type=Path)
    args = cli.parse_args()
    bundle(args.output, args.tcg, args.whpx)
