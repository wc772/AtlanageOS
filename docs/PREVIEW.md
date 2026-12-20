# AOS 0.15.0 开发预览

运行环境：x86-64 QEMU Q35、OVMF、256 MiB 内存。以下命令从 `AtlanageOS` 运行。默认使用 `build/qemu/qemu-system-x86_64.exe`。日常开发使用可写数据盘；Live ISO 在内存中建立临时盘，关机后该盘消失。

新盘默认使用深色 Silk 壁纸。`F4` 进入桌面，`F5`、`8` 打开设置，按 `7` 切换 Dark、Light、Iris、Mint、Contrast，按 `2` 切换 Silk、AOS、Aurora、Summit。设置随数据盘保存。启动动画仍为黑白。宿主自动截图验证使用 NumPy。

## 工作区与系统工具

| 操作 | 用法 |
| --- | --- |
| 打开应用 | 点击 Dock 四格按钮或按 `F5`。直接输入 `jisuan`、`rili`、`liulan` 或 `shezhi`，按回车启动。设置、日历、计算器和浏览器可同时运行。按空格固定搜索结果，长按图标可以拖到桌面 |
| 任务视图 | 点击左下角的桌面编号或按 `Ctrl+Tab`。左右键选择四个桌面，数字 `1` 到 `4` 直接切换，上下键选窗口，回车激活，`M` 将窗口移动到下一个桌面，退格关闭视图 |
| 窗口管理 | `Ctrl+←/→` 切换桌面，加 `Shift` 将当前窗口移过去。`Alt+Tab` 切换最近窗口，`Alt+F4` 关闭。`Ctrl+D` 或点击最右侧竖条显示和还原桌面。应用为单实例，激活时会回到其所在桌面 |
| 贴靠 | 双击标题栏最大化或还原，右键标题栏选布局。拖动到上边缘、左右边缘或四角预览布局。窗口拖离时还原原尺寸 |
| 设置 | `Ctrl+I` 打开设置，`Ctrl+Q` 打开快捷设置。在设置中按 `A` 开关动画，`Q` 切换勿扰。可关闭动态效果；选项与固定项均保存在数据盘上 |
| 通知与专注 | 点击时钟或按 `Ctrl+N`，显示本次会话最近 12 条操作记录，可逐条关闭、点击进入应用或按 `Delete` 清空。勿扰只禁止弹出提示。底部可设 1 至 90 分钟专注计时 |
| 文件管理 | `Ctrl+E` 打开，双击或回车进入。右键列表选择文件操作。普通文件可 `Ctrl+C` 或 `Ctrl+X` 后进入目标目录 `Ctrl+V`。目标重名时保留已有文件 |
| 编辑 | 便笺和文件正文支持拖动选择、上下箭头、`Ctrl+Z/Y`。各自最多保留八个版本，打开另一文件时重置文件的编辑历史。关闭或取消未保存的文件正文时，按 `S` 保存、`D` 放弃、`C` 取消关闭。写入冲突保留编辑内容 |
| 彩色截图 | `Ctrl+P` 或 `Print Screen` 保存全屏，`Ctrl+Shift+S` 后拖选区域，右键取消。图片按比例限制在 448×284 内，保存为 8 位索引色 `screen.bmp`，再次截图自动编号。双击可在文件管理器查看。设置里的 `S` 保留灰度 PGM 输出 |
| 搜索文档 | `F5` 后输入文件名片段或目录路径。先列应用，再列当前账户可读且不在回收站的文件。可打开文档、图片或目录；程序和安装包先定位到列表。搜索时若已有文件在编辑，请先保存或返回列表 |
| 标注截图 | 打开 AOS 彩色 BMP 后按 `M` 或点击标注。鼠标拖动绘制，`1` 至 `5` 切换颜色、`6` 橡皮擦，`Ctrl+Z/Y` 整笔撤销和恢复，`Ctrl+S` 另存为新 BMP。上限 4096 个采样点，不写回原图 |
| 剪贴板 | `Ctrl+Alt+V` 或 `Win+V` 显示最近六条不超过 2048 字节的文本，方向键和回车或按 `1` 到 `6` 选择，`Delete` 清空。普通 `Ctrl+V` 仍可粘贴最长 16 KiB 的复制内容。文件路径和文本的剪贴板独立 |
| 辅助显示 | 在设置页点第五个色样选择高对比度，按 `P` 切换两倍指针，按 `A` 减少动画。`Win+Z` 显示贴靠布局，`Win+L` 锁屏（需已配置账户），`Ctrl+Esc` 展开启动菜单 |

宿主可能会截获部分组合键。AOS 内也可用鼠标或功能键完成常用操作。`Esc` 仍由内核处理，切回系统信息页；没有退出用户会话。任务视图的缩略布局表示窗口位置，专注计时、编辑历史、工作区分布和通知在注销后重置。

**存储限制**：默认使用 NVMe。QEMU TCG 下的 SATA 安装盘存在偶发写入失败，多虚拟机并发时也可能出现应用包操作失败。排查时检查串口的 `DISK:`、`FS:` 记录。`--case io-error` 检查写入失败时新文件的可见性。

## 网络与桌面

浏览器输入 `https://` 地址后回车；左右方向键在最近 16 个地址间切换，Home 刷新，End 打开链接栏选择的目标。仅收录至多 16 个以单个 `/` 开头的站内链接。文件管理器按 `/` 搜索，回车结束输入，退格清除筛选，`S` 切换名称、大小和默认顺序。便笺和文本编辑器用 Shift+左右键选择，Ctrl+A/C/X/V 全选、复制、剪切和粘贴。Ctrl+S 保存文件。AShell 用 Tab 补全命令名或路径。

```text
https example.org / 443
sfetch example.org / 443 page.txt
```

以上是参数格式示例，外站可用性取决于服务器。地址栏、`https` 和 `sfetch` 走来宾内 TLS 1.2；`browse`、`fetch` 仍是明文 HTTP。不会自动降级。依赖 RDRAND 和正确的 UTC 时钟，内置 ISRG Root X1、X2 两个根，仅接受受支持的证书链及协商套件。要求对端发送 TLS 关闭通知，不支持 TLS 1.3、吊销检查、系统代理或通用浏览器兼容性。仅在本地 TLS 服务上验证，不应视为公开互联网全面互通。软件源和 A/B 更新仍由宿主负责。

构建需要 Python 3.12、Clang、llvm-ar、lld-link。`vendor/` 保存 BearSSL 0.6 源码包、许可证和两个 DER 根。`tools/tls_build.py` 校验源码摘要后仅在临时解包目录关闭硬件内建头；`tools/tls_link.py` 将 AT-V2 产生的 AShell COFF 与静态库链接。原始 79 个工具链文件不变。初次编译后在 build 下缓存静态库。

单独测试时先将 `cryptography` 安装到 `build/tls-tools`，运行 `python -B -X utf8 tools/check_tls.py build/aos-xxxx`。脚本用临时 CA 重建测试用 AShell，仅修改测试盘副本，验证浏览器、终端和下载，拒绝错误主机名、未知 CA 和过期证书。测试镜像不能用作发行输入。

## 直接运行

```powershell
python -B -X utf8 tools/aos.py run
python -B -X utf8 tools/aos.py run --cpus 2 --usb --resolution 1920x1080
python -B -X utf8 tools/aos.py run --offline
```

`--cpus 2` 启用双核画面合成及动态用户任务跨核调度。`--usb` 选择 UHCI 键鼠，`--xhci` 选择 QEMU xHCI 键鼠。硬件虚拟化、VirtIO GPU 副屏和加密数据盘见[扩展功能](EXTENSIONS.md)。`--resolution` 接受 `1280x800`、`1600x900`、`1920x1080`，固件未提供所选 GOP 模式时保留原模式。音频后端默认 SDL，`--audio dsound` 可选 DirectSound，`--audio wav` 输出到本次运行目录，`--audio off` 不接入声卡。

## 从预览包安装

`tools/release.py pack` 使用一次构建生成 `AOS-Live.iso`、`AOS-0.15.0.aos` 和 `SHA256SUMS`。下方以 `build/aos-xxxx` 表示构建命令输出的真实目录。如果已有发行包，直接从 `install` 开始。

```powershell
python -B -X utf8 tools/aos.py build
python -B -X utf8 tools/release.py pack build/aos-xxxx build/preview
python -B -X utf8 tools/release.py install build/my-aos build/preview/AOS-0.15.0.aos
python -B -X utf8 tools/release.py status build/my-aos
python -B -X utf8 tools/release.py run build/my-aos
```

安装向导在宿主控制台运行，目标是**新建的目录**。它生成 36 MiB GPT 文件镜像，包含主备分区表、16 MiB FAT16 ESP、16,788,480 字节 AOSFS2 数据分区。选择一种控制器，或用 `--device nvme`、`--device sata`、`--device virtio` 跳过选择。可用 `--data 账户盘.raw` 将已有 AOSFS2 盘的副本作为初始数据。`run` 自动挂载当前版本；每次使用独立的固件变量文件。安装工具不操作物理磁盘。

`AOS-Live.iso` 是 UEFI El Torito 镜像，自带 `BOOTX64.EFI`、`KERNEL.SYS`、程序盘和字形。可用 Q35、OVMF、标准 VGA 将它挂到虚拟光驱，无需挂载开发程序盘和数据盘。它提供试用桌面；持久安装请使用上面的 `.aos` 包。

双击 `build/AOS-0.15.0/Start-AOS.cmd`，该入口需要保留工程目录中的 Python、QEMU 和安装盘。也可直接用 `python -B -X utf8 tools/release.py run build/AOS-0.15.0/installed` 启动，默认双核 NVMe，数据保存在该目录。`--audio off` 可禁用声卡，`--offline` 可关闭虚拟网卡。

### 版本维护

关闭目标虚拟机后执行。新旧系统镜像分别使用 `A.img` / `B.img`，`current.json` 记录版本号、当前槽、控制器和系统分区摘要。下例中的 `0.11.1` 是说明更新命令用的假设版本。

```powershell
python -B -X utf8 tools/release.py update build/my-aos build/next/AOS-0.11.1.aos
python -B -X utf8 tools/release.py recover build/my-aos build/next/AOS-0.11.1.aos
python -B -X utf8 tools/release.py rollback build/my-aos
```

`update` 只接受更高版本，校验后在另一槽生成磁盘，最后替换状态文件。`recover` 以当前版本的包修复当前 ESP。`rollback` 从上一槽取回系统分区，数据仍来自当前盘。三者要求主备 GPT 和至少一份 AOSFS2 目录有效。离线 `.aos` 内部的 SHA-256 用于一致性检查。在线升级和发布者签名见[签名软件源](EXTENSIONS.md)。

## 桌面

| 操作 | 入口 |
| --- | --- |
| 应用与窗口 | `F5` 展开应用，`Tab` 切换窗口（终端内用于补全），`F6` 最小化，`F7` 关闭；拖右下角缩放，`F10` 最大化、`F11` 左分屏、`F12` 右分屏。重复同一键还原 |
| 文件和文本 | `2` 文件管理。`N` 新建，`D` 建目录，回车进入目录或打开文件，退格返回上层。`C` 复制，`M` 移动，`R` 重命名，目标可写 `/目录/名称` 形式的绝对路径；路径每段使用 ASCII。`F8` 保存 |
| 压缩 | 文件列表选中普通文件，`P` 压缩、`U` 解压并输入目标路径。格式为 AOS 的 ARL1 单文件游程编码，无法压到 128 KiB 时返回错误 |
| 回收站 | 文件列表 `Delete` 移入回收站。按 `3` 打开回收站，回车还原，`Delete` 永久删除，`E` 清空。再次回车确认永久删除；退格取消 |
| 代码 | 选中 `.at`，回车编辑，保存后 `X` 在独立进程运行，`B` 编译成同目录 `.user`。选中 `.user` 回车启动，输出在 Ashell |
| 应用管理 | 我的电脑 → 应用管理。便笺、秒表为内置可选组件，Hello 是随系统提供的原生安装包。也可在文件列表打开 `.aop` 安装 |
| 工具 | 按 `8` 或我的电脑 → 设置。`C` 四位定点小数计算器，`D` 日历，`B` HTTP 文本浏览器，`S` 截图。日历可翻月。计算器按输入顺序运算，`C` 清除 |
| 图片和影片 | 打开 8 位二进制 PGM（P5、最大灰度 255、无注释）；连续多个同尺寸、同头部 PGM 帧以约 10 帧/秒循环，空格暂停或继续，退格返回。截图保存为 320×200 的私有 `screen.pgm`，同名自动编号 |
| 时区与显示 | 设置页可切换 UTC+8 / UTC、黑底 / AOS 字标壁纸、桌面图标、桌面中英文、允许联网。切换联网权限不会创建网卡。标准 VGA 下按 `6` 可即时切换分辨率 |
| 声音 | 点 Dock 右侧状态区，使用 `-`、`+`、静音和 `>` 试听。可播放 8 至 96 kHz 的 PCM 和 G.711 WAV。Ashell 的 `record FILE.wav` 可录入半秒。音量和静音状态写入数据盘 |
| 输入法 | `F9` 在便笺或编辑正文中切换，空格选首项、数字选择、左右翻页。输入未完成的词组可联想，遇到有多个候选的词条时按账户学习，当前每账户记录 7 项。根目录 `ime1.txt` 至 `ime4.txt` 可为对应账户添加自定义词组 |

## Ashell 与开发

左右方向键移动光标，Home / End 跳到开头或末尾，Delete 删除右侧字符，退格删除左侧字符。上下方向键浏览最近 32 条命令，向下回到末尾可恢复草稿。`history` 输出当前会话历史，注销后清空。Tab 补全命令名的公共前缀。窗口终端可用 `F5` 后按应用编号切换到其他应用。

```text
echo blue | upper > report
echo Red >> report
cat report | grep BLUE | lower > result
cat result
```

`>` 覆盖文件，`>>` 追加已有文件。操作符前留空格。`echo`、`cat`、`ls`、`pwd`、`ps` 和 `history` 可作为输入，最多串联 12 个过滤器，缓冲区上限 16 KiB。`grep` 按字面子串选行，`upper`、`lower` 只转换 ASCII。外部进程还没有可连接的标准流。

`F3` 进入全屏终端，`Esc` 回到系统信息页，`F4` 回桌面。命令是 Ashell 的用户态接口，与 Atlanage 语法分开。

```text
mkdir demo
cd demo
write note.txt hello
append note.txt world
cp note.txt copy.txt
mv copy.txt /saved.txt
pack note.txt note.arl
unpack note.arl unpacked.txt
private note.txt
readonly note.txt
cat note.txt
cd /
df
ps
install hello.aop
run hello.user
uninstall hello.user
start sample.user wait
ps
```

`ls` 和 `pwd` 查看当前目录。`writable` / `public` 撤销只读或私有；仅所有者能切换文件属性。`rm` 回收，`trash` 列回收站，`restore` 还原，`purge` 只删除已回收项目，`empty yes` 清空。`kill PID` 停止动态应用；系统服务和单独的工作线程不能作为目标。`shutdown` 关机，`reboot` 重启。

原生开发和输入法示例见 [SDK 与编译器](SDK.md)。用 `net` 获取 DHCP 租约，`dns HOST` 查询 IPv4，`browse HOST /path PORT` 读取 HTTP 文本。浏览器地址栏接受 `http://主机:端口/路径`，回车请求，上下键滚动，`Delete` 清空。可从虚拟机访问宿主回环上专为测试启动的 HTTP 服务，例如 `10.0.2.2:8080/`。客户端一次处理一个请求，显示约 16 KiB 文本，支持分块、同站根相对跳转和 `fetch HOST /path PORT FILE` 下载。来宾支持有限的 HTTPS，不支持 JavaScript 或完整页面布局。

Microsoft Edge 的 Windows 版本需要 Win32 和 DLL，Linux 版本需要 Linux 用户态环境。AOS 的 [PE 装载器](../boot/pe_header.at) 只接受受限的 Native PE32+，不提供上述接口。这里交付的是 AOS 自有文本浏览器；微软的《Microsoft Edge Supported Operating Systems》也未列出 AOS。

## 账户与电源

默认空盘以 UID 1 进入桌面。下面的命令创建一块独立账户盘，依次提示输入密码，不会把密码写到命令行历史。

```powershell
python -B -X utf8 tools/accounts.py build/users.raw alice bob
python -B -X utf8 tools/aos.py run --data build/users.raw
```

账户按提供顺序分配 UID 1 至 4。用户名最长 23 字节，密码使用 12 至 64 个可打印 ASCII 字符。数据盘记录独立 16 字节随机盐和 PBKDF2-HMAC-SHA256 校验值，默认 600,000 次迭代。TCG 中验证可能较慢。自动化使用专门的测试账户和较低的迭代次数。

登录前 `Tab` 切换账号，输入密码并回车。`whoami` 显示当前 UID，`lock` 锁屏；当前会话只能由本人解锁。执行 `logout yes` 或在设置中确认注销后即可切换用户。公共可写文件允许其他用户读取、编辑、移动及回收，私有文件仅所有者可见。安装的应用与生成的 `.user` 默认为私有。桌面布局和通用设备设置是整盘共享的。文件权限由来宾内核执行，`acl NAME UID r` 可授予只读权限。默认 RAW 镜像未加密，可选用 LUKS 开发数据盘。

S3 模式需要单核、默认 PS/2 键鼠、标准 VGA 和独立的 OVMF 副本。项目所带 QEMU 默认固件在 S3 恢复早期触发 `MemoryServices.c:203` 断言，因此默认启动不开放休眠。

```powershell
python -B -X utf8 tools/sleep_firmware.py
python -B -X utf8 tools/aos.py run --s3
```

在 AOS 的 Ashell 中输入 `sleep`。随后在宿主启动窗口的 QEMU 监视器输入 `system_wakeup` 即可恢复。准备脚本提取 Debian `ovmf_2025.02-8+deb13u1_all.deb` 中的固件和版权说明，检查固定 SHA-256 后存放于 `build/ovmf-s3/`。该固件只用于 S3 模式。

## 测试

```powershell
python -B -X utf8 tools/check.py --verify-only
python -B -X utf8 tools/aos.py check --timeout 95
python -B -X utf8 tools/aos.py check --case compiler --case packages
```

测试通过后，构建目录中的 `verified.json` 列出通过的场景、虚拟机会话数、EFI 入口次数、串口记录和三份核心镜像的摘要。可以使用 `--from-build build/aos-xxxx` 重用已编译的镜像及符号文件，测试仍新建工作目录。

生成发行目录时，先对同一构建执行完整的 TCG 检查，再将该目录作为 `--from-build` 的输入执行 WHPX 交叉验证。示例中将两次实际输出目录分别替换为 `build/tcg`、`build/whpx` 所代表的路径。`bundle.py` 校验两份报告与发行包的镜像摘要一致后，导出 `AOS-0.15.0-source.zip`、`verification.zip` 和 `SHA256SUMS`。源码归档包含随附编译器和固定输入，不含 QEMU、固件及用户数据盘。

```powershell
python -B -X utf8 tools/aos.py check --from-build build/tcg --accel whpx --case normal --case persist --case iso --case panels --timeout 75
python -B -X utf8 tools/release.py pack build/tcg build/preview
python -B -X utf8 tools/bundle.py build/preview build/tcg build/whpx
```

需要分组测试时，分别用 `--from-build` 指向同一构建，按 `--case` 指定互不重叠的场景。用 `python -B -X utf8 tools/combine_checks.py build/tcg-report build/group1 build/group2` 合并所有分组，最后将 `build/tcg-report` 作为 `bundle.py` 的 TCG 参数。合并目录只含凭证，打包系统仍要使用原构建目录。

支持 QEMU TCG 和 WHPX。其他虚拟机和物理机尚未验证。原生无线网卡、通用 3D 加速、完整浏览器引擎与完整系统工具链自举仍未完成。详见[支持矩阵](ROADMAP.md)。
