# AOS 启动与调试

在 `AtlanageOS` 目录执行。使用随附 `AT-V2.exe`、Windows x64、64 位 Python 3.11+ 和 PATH 中的 LLVM 和 NASM。Python 脚本只导入标准库和项目模块。`channel` 另调用 OpenSSL 3；`vault` 调用与 QEMU 同目录的 `qemu-img.exe`。构建时用 Windows GDI、Microsoft YaHei UI 和 Consolas 生成所需的启动字形掩码，虚拟机内绘图只使用 `.at` 代码和帧缓冲。

```powershell
python -B -X utf8 tools/aos.py build
python -B -X utf8 tools/aos.py run
python -B -X utf8 tools/sleep_firmware.py
python -B -X utf8 tools/aos.py check --timeout 95
python -B -X utf8 tools/aos.py check --case serial
python -B -X utf8 tools/aos.py check --case persist
python -B -X utf8 tools/aos.py check --case windows
python -B -X utf8 tools/aos.py check --case desktop
python -B -X utf8 tools/aos.py check --case dock
python -B -X utf8 tools/aos.py check --case ime
```

每条命令独立构建，输出 `build/aos-*/` 路径。`build` 不需要 QEMU。`run` 打开虚拟机窗口，自动进入用户态桌面，关闭窗口结束。`check` 使用无窗口的 Q35、TCG 和 256 MiB 内存。各次启动有独立固件变量副本；默认单核，`smp` 和 `multicore` 启用两个核心，`network` 打开用户态 NAT 并访问本机测试服务。`sleep` 使用 [S3 专用固件](PREVIEW.md)。QMP 只在本机回环地址临时连接，自动采集完毕后退出。

默认查找 `build/qemu/qemu-system-x86_64.exe` 或 PATH 下的 QEMU，使用其 `share/edk2-x86_64-code.fd` 和 `share/edk2-i386-vars.fd`。可用 `--qemu`、`--code` 和 `--vars` 分别指定路径。`--cc` 可指定候选编译器，`--timeout` 以秒设置每个检查场景的启动时限。图形检查需要 QMP `screendump` 支持 PNG 和 PPM。

## 启动盘和交接

常规开发盘有两个必需文件。可选的 `DISPLAY.BIN` 指定 GOP 模式，`S3.BIN` 选择休眠支持；发行镜像还含 `PROGRAMS.RAW`、`MEDIA.BIN` 和 `VERSION.TXT`。调试用的 `.map` 和 `.pdb` 留在构建目录。

| 位置 | 用途 |
| --- | --- |
| `EFI/BOOT/BOOTX64.EFI` | 从当前启动卷读取内核，获取 GOP，检查并复制 PE 段，清零未初始化内存，处理 DIR64 重定位 |
| `AOS/KERNEL.SYS` | `x86_64-none` 原生 PE32+，从 `kernel_main` 开始执行，自行初始化串口、检查交接并更新画面 |

加载器针对本工具链生成的 AMD64 Native 镜像：文件上限 16 MiB，展开后上限 64 MiB，最多 32 个按地址排序的节，文件和节对齐分别为 512 和 4096 字节。禁止 DLL 依赖。检查入口指向可执行的文件数据、重定位块和写入目标在界内，并要求保留工具链生成的入口指针。这里检查的是格式与布局，不做镜像签名验证。

引导器先完成所有文件操作和内存分配，再连续执行 `GetMemoryMap` 和 `ExitBootServices`。遇到失效的 map key 时重新获取内存图，最多尝试三次。成功后关闭中断，使用独立的 64 KiB 栈和 Microsoft x64 调用约定，`RCX` 传入 [BootInfo](../boot/handoff.at) 指针。

`BootInfo` 版本 5 包含内核和栈范围、内存图、帧缓冲、启动日志、TSC 频率与动画起点、AP 跳板、发行介质地址与类型、ACPI FACS 地址。引导器和内核需配套构建。内核检查布局、当前执行位置和栈范围，以及内存图中相应的 `EfiLoaderCode` 和 `EfiLoaderData` 区域。内核建立独立页表后仍保留这些区域。

显示支持可直接访问的 RGBX/BGRX 模式，按 `PixelsPerScanLine` 跨行。固件阶段用 `Stall` 校准 TSC，读盘时用定时事件更新小球，最后获取内存图之前关闭事件。内核沿用同一时间基准，不再调用固件。GOP 不可用或模式不支持时走串口，跳过动画，自检通过后输出 `AOS:HALTED` 并停机。

黑色背景上只显示白色 AOS 和 13 颗小球。小球转一圈约 960 毫秒，短启动也会显示一圈。自检完成（`AOS:KERNEL_READY`）后，小球用约 360 毫秒排成勾（`AOS:SPLASH_OK`），停留约 620 毫秒，随后进入桌面（`AOS:DESKTOP_READY`）。首次按 `Esc` 进入系统信息页（`AOS:SYSTEM_READY`）。失败时小球排成叉，保留简短原因。具体时长见 [motion.at](../drivers/motion.at)。

系统页显示用户进程采样的运行时间、页池空闲容量和实际分辨率。时钟服务停止更新时回退到内核计数。按 `F1` 查看启动日志，`F2` 查看常驻进程的状态与接收计数，`F3` 打开 Ashell，`F4` 返回桌面，`Esc` 返回。小屏幕优先显示最近的事件，串口保留完整启动记录。

## 单核启动

当前验证目标为 QEMU Q35、单核 `qemu64`、256 MiB RAM。下列检查在图形和纯串口两条启动路径上都会执行。

1. [物理页池](../kernel/pages.at) 只纳入 1 MiB 至 4 GiB 之间非运行时的 `EfiConventionalMemory`，按 4 KiB 分配，分配时清零。启动时连续分配 70 页，检查互不别名、越界或错位归还、重复归还、清零及计数恢复。
2. [四级页表](../arch/x86_64/paging.at) 恒等映射受管内存、内核各节、启动栈、交接数据、显存和中断控制器。页零保持未映射。内核代码只读可执行，数据不可执行，启用 CR0.WP 和 EFER.NXE。只支持四级分页和 NX。
3. [异常入口](../arch/x86_64/tables.at) 使用内核自己的 GDT、IDT 和内核栈。受控缺页只允许从 [probe_unmapped](../arch/x86_64/traps.at) 的指定指令恢复。其余故障记录向量、错误码、指令与栈地址，缺页另存 CR2；显示可用时显示点阵叉后停机。每个核心单独配置 GDT、TSS 和双重故障 IST1 栈。
4. [小对象堆](../kernel/heap.at) 按 16 至 2048 字节的尺寸分组，最后一个对象释放后归还整页。自检覆盖复用、清零、非法释放和计数恢复。分配器只在单核主线程运行，中断处理程序使用预分配队列。
5. [中断与时钟](../arch/x86_64/irq.at) 由 Q35 的 IOAPIC 向本地 xAPIC 传递 PIT 和 PS/2 中断。PIT 约 100 Hz，运行时间不是实时时钟。键盘沿用固件已初始化的模式。主循环使用 `sti; hlt` 等待事件。当前设备地址和中断路由针对 Q35，尚未通过 ACPI 枚举其它硬件。

## 用户进程

每个进程有独立的 4 MiB 虚拟地址窗口和页表、32 KiB 主线程用户栈及其下方的保护页，另有 16 KiB 内核栈。用户虚拟地址从 `0x8000000000` 开始，内核映射仅限特权态。GDT 包含用户代码段、数据段与 TSS，调度器切换 CR3 和 TSS.RSP0，使用 `iretq` 恢复通用寄存器上下文。

[最小运行时](../runtime/user.at) 用 `int 0x80` 调用内核。`RCX` 为调用号，`RDX` 和 `R8` 为参数，`RAX` 返回结果。基础调用包括进程号、时钟、发送、接收、休眠、退出、抢占计数和时钟采样上报。当前支持通用寄存器程序，五个固定启动槽和七个动态进程或线程槽。64 位信箱只向启动服务提供。调用号和错误码见 [calls.at](../runtime/calls.at)。

1. `CLOCK`（PID 1）等待 `PULSE`（PID 2）的请求，返回时钟计数和序号。客户端核对序号后上报结果并休眠。首次快速交换两轮，此后每秒采样。
2. `CHECK`（PID 3）是一次性自检程序。它检查无效调用和无效接收方的返回值，等时钟抢占后读取未映射的栈保护页。预期的 `AOS:USER_VECTOR=0x000000000000000e` 仅终止自检进程。内核切回自己的页表，校验回收的页数和其余进程的后续通信。不可屏蔽中断仍走内核故障流程。
3. `user-trace.txt` 保存用户异常位置。可运行 `python -B -X utf8 tools/trace_native.py <构建目录>/check.user <USER_FAULT_PC>` 复查，无需指定内核基址。

## 磁盘与 Ashell

[构建脚本](../tools/user_images.py) 分别编译 `clock.user`、`pulse.user`、`check.user`、`ashell.user` 和 `windows.user`，把完整 PE 文件放入 `programs.raw`。每次构建更新程序盘。`run` 仅在 `volumes/data.raw` 不存在时创建空白数据盘；`build` 和 `check` 只在各自的构建目录中制盘。

内核退出固件后使用 [virtio-blk 驱动](../drivers/block.at)，不再调用 UEFI 文件接口。Q35 的 `00:05.0` 是只读程序盘，`00:06.0` 是可写数据盘。当前使用 legacy PCI、128 项队列、同步轮询和固定扇区大小。只支持脚本指定的设备布局。

[AOSFS v1](../kernel/files.at) 用第一个 512 字节扇区存放 32 字节卷头和 15 个目录项。只读程序槽各 512 KiB。装载时检查 PE 结构、首选地址、入口及页面权限，再映射到各进程。数据使用独立的 [AOSFS2](../kernel/data.at)：两个 11 扇区的目录，每个目录包含一扇区卷头和 64 个 80 字节的目录项。每个文件有两组 128 KiB 数据区。先写备用数据并刷新，再提交备用目录并刷新；挂载时检查两份目录的世代、校验和与目录结构，选择最新有效副本。新写入的非空文件另带 30 位正文 CRC；旧盘格式与回滚转换见[扩展功能](EXTENSIONS.md)。

[Ashell](../user/ashell.at) 为 PID 4。`SYS_KEY` 阻塞等待键盘输入，`SYS_PRINT` 输出，`SYS_LIST`、`SYS_READ`、`SYS_WRITE` 只操作数据盘。内核逐页检查用户地址、长度及权限。终端支持美式键位的可打印 ASCII、Shift、Caps Lock、退格和回车。`help` 查看命令，`ls` 列文件，`write NAME TEXT` 保存，`cat NAME` 读取。`Esc` 后按 `F3` 可恢复当前会话；重新启动只保留文件。

## 用户态窗口与 AUI3

从桌面菜单打开便笺和秒表，单击窗口或按 `Tab` 切换焦点，按住标题栏拖动。便笺支持换行、自动折行、鼠标定位、左右移动、`Home` / `End` 跳到文本首尾、退格和删除。正文限 16 KiB，加入中文输入。秒表按空格开始、暂停或继续，也可用左右键选择按钮后按回车。`Esc` 返回首页；同次启动中再次进入可恢复窗口位置、便笺内容和计时状态。便笺不写盘。

[窗口服务](../user/windows.at) 是从程序盘装载的 Ring 3 进程 PID 5，所有桌面窗口由同一服务管理。[AUI3 原生子集](../runtime/aui3.at) 沿用左下坐标、逆绘制顺序命中和单焦点语义，提供字形、矩形裁剪、按钮和输入框。构建期生成小型字形表，AOS 内不依赖 Win32、GDI 或宿主运行时。暂不支持直接运行完整宿主 AUI3 应用。

`SYS_DISPLAY` 返回可用画布尺寸（上限 1920 × 1080，超出时居中）。`SYS_FRAME_WAIT` 提交变化区域并等待键鼠或定时事件。内核[显示接口](../kernel/display.at)核对调用方、矩形范围和画布各页的访问权限，只在提交方阻塞时按物理页读取灰度像素。用户程序不能直接访问显存。PS/2 鼠标走 IRQ12，鼠标不可用时仍可用键盘操作。无显卡时窗口服务不提交画面。

## 桌面

窗口服务使用同一份[应用目录](../user/desktop/catalog.at)生成桌面快捷方式、应用菜单和底部任务栏（升级为 Dock）。菜单关闭时，`Tab` 切换可见窗口，`F6` 最小化，`F7` 关闭。关闭窗口不终止常驻系统服务。我的电脑显示实际分辨率、空闲内存、可用文件槽和运行时间。任务管理器通过 `SYS_SYSTEM` 读取进程表，显示当前进程的 PID、镜像名、状态、私有页用量（含页表）、调度和消息计数。便笺和秒表共用窗口服务。

桌面 Ashell 用 `SYS_TYPE` 向 PID 4 送入按键，待其再次请求输入后用 `SYS_CONSOLE` 获取终端快照。窗口和 `F3` 全屏模式共享会话。文件管理器用 `SYS_DIRECTORY` 读目录，`SYS_READ`、`SYS_WRITE` 读写文件。保存前比对打开时的内容，若其它窗口已修改文件则拒绝覆盖。

`SYS_RECYCLE` 在 AOSFS2 目录项中设置或清除 `IN_BIN` 标志，`SYS_FILE_OP` 支持对已回收项目执行永久删除和清空。AOSFS1 旧数据盘迁移时保留原件及 Dock 设置，改用 `volumes/data-v2.raw`。删除后文件仍占用槽位，Ashell 无法列出、读取或覆盖该文件。回收站中按回车还原。新建日常盘默认为 `volumes/data.raw`，测试盘仅放在各次构建目录内。

## Dock 和布局

点击 Dock 四格图标或按 `F5` 展开所有应用。按应用提供的拼音或英文排序键升序排列，同键按稳定 ID 排序。方向键和 `Tab` 在列表中移动，回车启动；数字键仍对应原 ID。右侧 `+` 表示可以固定，图钉表示已固定，单击或按空格切换。折叠时只保留固定或已打开的应用，短横线标识当前活动窗口，圆点标识其余已打开窗口。

窗口服务在按下时记录候选图标，约 450 毫秒后进入拖放。提前移出 6 像素范围、切换视图、键盘操作会取消捕获。拖到空位会显示预览，松开时落格。已有快捷方式会移动，不复制第二份；被窗口遮挡或被其它图标占用的位置不可用。将桌面图标拖到“移除快捷方式”，或在列表选中应用后按 `Delete`，只删除快捷方式。

“我的电脑 → 应用管理”支持安装和卸载随系统提供的便笺、秒表。代码随 `windows.user` 提供，安装操作注册该组件，卸载会同步清除固定和快捷方式，打开的窗口须先关闭。Hello 及本地 `.aop` 原生程序包使用独立的安装与卸载路径，见 [SDK](SDK.md)。五个核心应用始终保留。

`SYS_PREFERENCES` 仅允许 PID 5 读写数据盘卷头偏移 20 至 31 的 12 个字节，不占用文件槽。格式见 [preferences.at](../user/desktop/preferences.at)：标记、版本、安装掩码、固定掩码、7 个网格坐标和校验字节。每个坐标高四位为列、低四位为行，`0xff` 表示未创建。旧盘或校验失败时采用默认值，屏幕缩小时重新安排越界位置。加载时不写盘；用户修改后沿用目录写入和刷新流程，失败时保留上次状态并提示。

右下角状态区可还原收起的窗口。`SYS_RTC` 从 Q35 的 [RTC](../arch/x86_64/rtc.at) 读取 UTC 时分，窗口服务换算到 UTC+8，正常情况下只在分钟变化时刷新时间字框。无有效采样时显示 `--:--`。小屏幕点击上箭头查看时间。点击输入法一行可切换中英文。检测到 AC97 后显示音量、静音和试听控件。

## 拼音输入与中文文本

便笺和文件正文支持离线拼音。`F9` 或 Dock 的“英／中”切换模式。组合串最多 20 个小写字母，`ü` 用 `v`。输入 `zhongwenshurufa`，首次按空格确认“中文”，再按空格确认“输入法”。下划线表示当前要确认的部分。`1` 至 `5` 或单击选词，方向键、`-` / `=` 或候选框箭头翻页。退格改拼写，`Delete` 取消，回车保留原文。组合期间 `F8` 不会保存未确认内容。切换窗口或退出桌面取消组合。无组合串时可直接输入 `，。！？、；：（）`。

输入法在 [窗口服务](../user/desktop/ime.at) 内运行。构建时 [ime_data.py](../tools/ime_data.py) 从 [单字表](../user/ime/syllables.txt) 和 [词组表](../user/ime/words.txt) 生成索引。现有 413 个单字拼写、6,763 个 GB2312 汉字及 166 个常用词组。单字表包含多音读数，来源见 [LICENSE.txt](../user/ime/LICENSE.txt)。构建与运行都不需要联网或安装拼音库。输入法先查整词，再选取后缀仍可切分的最长前缀；按账户保存 7 个学习槽，并且支持 `ime1.txt` 到 `ime4.txt` 的个人词表。

正文在 AOSFS2 上使用 UTF-8，编辑器缓冲区 16 KiB，终端可以分段读取更大文件。AUI3 按字节记录位置，按完整编码移动、删除和插入。候选超出余量时拒绝整次写入。文件名及 Ashell 命令行仍使用 ASCII；`cat` 可显示字库覆盖的正文。控制台按显示列保存会话，每个汉字占两列，窗口重新折行时不会拆开两列。

`programs.raw` 包含五个服务、三个应用和模板文件、两份示例包、四个字形分片和小编译器源码。`asset.0` 至 `asset.3` 每扇区存两个字形，每字形包括 16 字节头和 20 × 24 的 4 位覆盖率。附加字形按需读取，界面标签内置。`SYS_ASSET` 仅允许窗口服务读取完整资源扇区；内核验证目标缓冲区和分片范围。两个终端视图共用[缓存实现](../runtime/glyph_cache.at)，各自缓存 128 个扇区。字码或版本不匹配时用 `?` 占位，不修改文本。

## 测试与故障定位

| `--case` | 预期结果 |
| --- | --- |
| `normal` | 退出固件后进入内核，串口、独立栈、内存图、帧缓冲和完成画面通过 |
| `serial` | `-vga none`，出现 `AOS:SERIAL_ONLY`，内核继续接管 |
| `missing` | 启动盘上没有内核，停在 `AOS:BOOT_FAILED:KERNEL_OPEN` |
| `bad-section` | 第一节的文件偏移越界，停在 `AOS:BOOT_FAILED:KERNEL_IMAGE` |
| `bad-reloc` | 重定位目标超出镜像，停在 `AOS:BOOT_FAILED:KERNEL_IMAGE` |
| `nmi` | 进入系统页后由 QMP 注入不可屏蔽中断，向量为 2，记录现场、显示叉并停机 |
| `bad-fs` | 数据盘目录项指向非法扇区，挂载失败，盘内容不变 |
| `bad-program` | 仅改动盘上 Ashell 的代码节权限，内核拒绝装载 PID 4 |
| `desktop` | [桌面专项](../tools/desktop_check.py) 通过菜单、Dock 和快捷方式操作真实窗口，验证任务数据刷新、终端写入和文件编辑。移入回收站后另起 `recover/` 虚拟机还原，验证同名保护、文件内容及保存冲突 |
| `dock` | [Dock 专项](../tools/dock_check.py) 在 `dock/`、`dock-restore/`、`dock-install/` 三次冷启动中核对损坏配置回退、拼音排序、短按取消、长按预览、占位保护、状态区、移动与移除、固定和安装状态。比对重启前后的桌面和盘上配置以外的全部字节。此场景单独固定 RTC 起点，验证跨日显示 |
| `ime` | [中文专项](../tools/ime_check.py) 用三次启动验证键鼠选词、候选翻页、中文编辑、容量不足、连拼及 UTF-8 写盘；重启后通过编辑器和两种 Ashell 视图读回。最后只改程序盘副本的单个字形头，检查占位及原始数据。截图见 `ime/candidates.png`、`ime/split.png`、`ime-read/reopened.png`、`ime-read/console.png` 和 `ime-fallback/reopened.png` |
| `windows` | [窗口专项](../tools/window_check.py) 在默认 Q35 显示模式通过 QMP 注入键鼠，核对中文标题、多行编辑、非活动窗口输入隔离、秒表局部刷新、暂停、重置、重新进入、拖动还原、释放鼠标和点击定位。保留 `windows.png`、`later.png`、`drag.png` 和 `insert.png` 等截图 |
| `persist` | QMP 在 Ashell 新建及覆盖文件，退出 QEMU 后核对盘内容；在 `restart/` 启动新 QEMU，挂同一数据盘，核对读回的字形、错误提示及盘内容。截图为两次启动各自的 `ashell.png` |
| `migration` | 构造 AOSFS1 卷，核对两组数据区、回收站、布局和原件，再模拟世代较高但父目录缺失的副本，验证内核使用另一份有效目录 |
| `apps` | 70,000 字节文件、目录移动、只读与压缩、动态进程、互斥、线程等待、后台停止及回收 |
| `audio` | AC97 输出捕获到 WAV，检查六段实际波形、静音间隔、单声道重采样、G.711 μ-law 和双轨混音 |
| `network` | 临时 DNS 与 HTTP 服务检查请求和响应，核对 DHCP 地址、解析结果、分块重定向和两个客户端显示的随机值；还检查截断拒绝、下载、安装及运行 |
| `power` / `sleep` | 前者在同一会话观察复位和 S5 退出；后者等待 QMP 挂起事件，唤醒后检查只有一次 EFI 入口，并核对原终端和文件 |
| `hd` / `smp` / `hid` | 分别核对 1920×1080 的 GOP 输出、AP 接手下半帧、UHCI 枚举与 USB 键鼠报告 |
| `login` | 账户选择、错误密码、私有文件拒读、锁屏、解锁、两次注销、目录只读和显式授权读写 |
| `tools` / `studio` | 日历、计算器、设置落盘、拖动缩放与分屏、截图像素、目录操作、永久删除、连续帧播放暂停、桌面编译及独立程序运行 |
| `compiler` / `packages` | 解释与原生分支执行、移走源码、错误诊断；安装损坏拒绝、重复安装、应用运行、卸载 |
| `iso` / `usb` | 不挂开发盘，从独立 ISO 光驱或 USB 存储引导，内存盘可读写，原介质不变 |
| `gpt` / `sata` / `nvme` | 各用一块 GPT 磁盘，双次启动验证 VirtIO、AHCI、NVMe 读写及分区边界 |
| `release` | 离线构造两个测试版本，安装后升级、模拟 ESP 损坏、同版本恢复、回滚并保留新文档 |
| `modules` | 重复导入、递归、结构体数组、作用域和 64 位输出；移走两份源码后运行产物，核对越界、收窄溢出、缺少返回和循环导入诊断 |
| `bootstrap` | 从只读程序盘提取自举源码，构建三代 `.user`，第二代和第三代逐字节相同；第三代生成并执行含随机常量的求和程序 |
| `panels` | 安装 `counter.aop`，从列表固定，验证独立进程窗口、增量和重置；重启从 Dock 启动、关闭和卸载 |
| `multicore` | 用用户态 CPUID 观察跨核迁移，验证互斥、等待、停止、线程及页表回收 |
| `record` | AC97 虚拟静音输入，验证私有 WAV 的采样率、声道、帧数及样本 |
| `xhci` | 直接操作 xHCI 根端口，验证键鼠枚举、屏幕位移和键盘报告 |
| `gpu` | 比较标准 VGA 与 VirtIO GPU 2D 副屏的完整桌面，切换到系统页后副屏全黑 |
| `integrity` | 改变一个文件数据字节，宿主与来宾均拒绝读取或复制，其他文件可读，原盘不变 |
| `vault` | 启动两次挂载独立 LUKS 数据盘，检查正文恢复，密钥随测试结束销毁 |
| `channel` | 回环签名目录验签、损坏拒绝、软件源装包、来宾请求关机升级、切槽后读回与旧版回滚 |

交叉验证示例：`python -B -X utf8 tools/aos.py check --accel whpx --case normal --case persist --case iso --case panels --timeout 75`。若 WHPX 的 HMP 快照为 `HLT=0`，还需确认 RIP 前一条指令是实际映射内核中的 `hlt`，并检查内核栈、CR3、段、IF 和页面权限。WHPX 和 TCG 共享同一个 QEMU 设备模型。

VirtualBox：`python -B -X utf8 tools/check_vbox.py build/AOS-0.15.0/AOS-Live.iso`。测试使用临时 EFI 虚拟机，检查串口、桌面和 `Esc` 交互。`--plan` 只列出虚拟机配置。

各虚拟机场景目录中，`serial.log` 记录实际阶段，`qemu.log` 记录虚拟机诊断，`boot.json` 保存基础启动参数、编译器路径和镜像指纹，正常退出前 `registers.txt` 保存 CPU 状态。电源和恢复场景使用专门检查。进入内核后还会核对 `RIP`、`RSP`、`CR3`、GDT、IDT、写保护、NX 和 `HLT`，并用 `llvm-symbolizer` 将受控缺页及 NMI 的指令位置解析到 `trace.txt`。

`orbit.png`、`orbit-later.png` 是两次圆周运动采样，`screen.png` 是勾或叉。检查会测量小球数量、位置变化和终态形状。正常启动还保存 `desktop.png`，进入系统页后检查计时区域独立更新，通过 QMP 注入 `F1` 和 `Esc`，保存 `system.png`、`logs.png` 并检查返回后静态区域一致。手动定位时可运行 `tools/trace_native.py`，传入 `KERNEL.SYS`、`AOS:TRAP_PC` 指令地址和 `--base` 后接 `AOS:IMAGE_BASE` 的值。
