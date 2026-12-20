# AtlanageOS

AOS 0.15.0，x86-64 开发预览。使用 UEFI 启动，目标平台为 QEMU Q35。

## 启动

从 [Releases](https://github.com/wc772/AtlanageOS/releases/latest) 下载 `AtlanageOS-0.15.0-x86_64.zip`。解压后将 `AOS-Live.iso` 挂载到虚拟光驱。虚拟机配置：Q35、OVMF、标准 VGA、256 MiB 内存。Live 模式使用内存盘，关机后数据清空。

从源码构建时，在项目根目录运行以下命令。源码压缩包解压后的根目录为 `AtlanageOS`。

```powershell
python -B -X utf8 tools/aos.py build
python -B -X utf8 tools/aos.py run
```

宿主环境为 Windows x64、64 位 Python 3.11+、NASM 和 LLVM。`clang`、`lld-link`、`llvm-objdump` 需位于 `PATH` 中。字形在构建时由 Windows GDI 生成。运行需要 QEMU 和 OVMF，默认目录为 `build/qemu/`。

```powershell
python -B -X utf8 tools/aos.py run --cpus 2 --usb --resolution 1920x1080
python -B -X utf8 tools/aos.py run --cpus 2 --xhci
```

`run` 首次创建 `volumes/data.raw`，以后复用。`--data` 指定其他数据盘。AOSFS1 旧盘按只读方式迁移到 `volumes/data-v2.raw`。AOSFS2 提供 64 个文件或目录槽，单文件上限 128 KiB。

## 常用操作

| 按键 | 功能 |
| --- | --- |
| `F1` / `F2` | 启动日志 / 进程列表 |
| `F3` / `F4` | Ashell / 桌面 |
| `Esc` | 返回系统信息页 |
| `F5` | 打开应用菜单，按拼音、英文名或路径搜索 |
| `F6` / `F7` | 最小化 / 关闭当前窗口 |
| `F9` | 在便笺或文件正文中切换拼音输入 |
| `Ctrl+Tab` / `Ctrl+←` / `Ctrl+→` | 任务视图 / 切换桌面 |
| `Ctrl+I` / `Ctrl+E` | 设置 / 文件管理 |
| `Ctrl+P` / `Ctrl+Shift+S` | 全屏截图 / 区域截图 |

Ashell 文件读写：

```text
write note.txt Hello, AOS!
ls
cat note.txt
```

## 检查

```powershell
python -B -X utf8 tools/check.py --verify-only
python -B -X utf8 tools/check.py
python -B -X utf8 tools/check_host_edges.py
python -B -X utf8 tools/check_native.py
python -B -X utf8 tools/check_boot.py
python -B -X utf8 tools/aos.py check --timeout 95
```

`--verify-only` 只核对工具链、测试输入和依赖。全量系统测试还需 `qemu-img`、OpenSSL 3 和 S3 固件。单项测试使用 `--case`，例如 `python -B -X utf8 tools/aos.py check --case ime`。

## 目录

| 路径 | 内容 |
| --- | --- |
| `boot/` | UEFI 启动、内核装载和固件交接 |
| `kernel/`、`arch/x86_64/` | 内存、页表、中断、进程、系统调用和文件系统 |
| `drivers/` | 块设备、网络、音频和显示驱动 |
| `runtime/`、`user/` | 用户态运行时、AUI3、桌面、应用和 Ashell |
| `tools/`、`tests/` | 构建、制盘和测试 |
| `toolchain/` | 宿主编译器、运行时、标准库和自举源码 |
| `build/`、`volumes/` | 本地构建产物和持久数据盘 |

## 文档

[使用与发行](docs/PREVIEW.md) · [桌面功能](docs/DESKTOP-BOARD.md) · [扩展功能](docs/EXTENSIONS.md) · [应用开发](docs/SDK.md)

[启动与调试](docs/BOOT.md) · [裸机编译](docs/FREESTANDING.md) · [工具链](docs/BASELINE.md) · [支持范围与路线图](docs/ROADMAP.md)
