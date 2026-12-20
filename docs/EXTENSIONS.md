# AOS 扩展功能

从 `AtlanageOS` 运行以下 PowerShell 命令。基础操作见 [PREVIEW.md](PREVIEW.md)，编译器、应用面板和自举示例见 [SDK.md](SDK.md)。

## 启动、显示和输入

```powershell
python -B -X utf8 tools/aos.py run --cpus 2 --xhci
python -B -X utf8 tools/aos.py run --gpu
python -B -X utf8 tools/aos.py run --accel whpx
```

`--xhci` 使用 QEMU xHCI 根端口 1、2 的键盘和鼠标。`--usb` 使用 UHCI，二选一。`--gpu` 增加 VirtIO GPU 2D 副屏，只显示桌面；系统页、登录和终端全屏时副屏清空。界面仍由 CPU 绘制。两个选项均不能与 `--s3` 合用。`--accel whpx` 要求 Windows Hypervisor Platform 可用，默认仍是 TCG。

使用标准 VGA 时，桌面按 `8` 进入设置，按 `6` 或点击分辨率切换 1280×800、1600×900、1920×1080。仅对当前会话生效，副屏模式不开放此项。按 `4` 切换桌面中英文，按 `F5` 查看应用。安装后的 `.aop` 按英文名参加排序，长按、拖放和固定方式与内置应用一致。按方向键跨页，或点击列表标题的左右两半翻页。

要添加自定义拼音词组，在根目录新建 `ime1.txt`（UID 2 至 4 相应使用 `ime2.txt` 至 `ime4.txt`），每行写一个小写拼写、一个空格和 1 至 10 个汉字，例如 `os 操作系统开发`。保存后在便笺中按 `F9`、输入 `os`、按空格。只读取本人所有的词表；同一拼写最多采用 128 条，建议用 `private ime1.txt` 保护词表。内置字库之外的汉字仍可能显示为占位符。

## 登录、授权和加密数据盘

`lock` 保留当前会话，只允许本人解锁。`logout yes` 或设置中的“注销”二次确认会关闭应用、清空便笺和终端，回到登录页。先保存工作。`Tab` 选账户，回车登录。单次开机可多次换用户，后台程序不会继承新用户权限。

```text
mkdir docs
write docs/report sample
private docs
acl docs 2 r
acl docs
acl docs 2 rw
acl docs 2 none
acl docs 2 default
```

只有所有者能更改属性和授权。每个 UID 的 `none` / `r` / `rw` 显式覆盖公共或私有默认值；`default` 清除例外。读取路径要求每一级可读，修改要求每一级可写。`readonly` 优先于 `rw`。安装文件不能另行授权；普通用户可把能读的文件复制为自己的副本。

`tools/vault.py` 需要与 QEMU 配套的 `qemu-img.exe`。以下命令从已有 `build/users.raw` 创建另一份加密数据盘。`--from-raw` 省略时创建空盘。密钥由用户独立保存，示例路径需换成自己的文件；密钥不在命令参数中展开。加密由宿主 QEMU 提供，适用于开发数据盘，不包括 GPT 安装盘、串口、截图和宿主原盘。

```powershell
python -B tools/vault.py volumes/users.luks --key-file D:\keys\aos.key --from-raw build/users.raw
python -B -X utf8 tools/aos.py run --data volumes/users.luks --key-file D:\keys\aos.key
```

新写入的非空文件使用目录项中 `bank` 的位 31 标记校验，位 1..30 保存 CRC32 低 30 位，位 0 选择副本。原来的 0/1 仍有效。`flags` 的位 8..15 保存四个 UID 的权限，安装记录以位 16、17 和 18..25 分别保存固定、快捷方式有效和网格坐标。切勿直接将新盘交给旧内核。`release.py rollback` 在切回 0.10.x 前检查正文并转换目录；遇到无法保留的权限或应用布局会停止。独立盘升级前应保留原盘副本。

## 音频和网络

`play FILE.wav` 支持 RIFF WAV 内的 8/16 位 PCM、8 位 G.711 A-law 和 μ-law，单声道或双声道，8 至 96 kHz，转换到 48 kHz 双声道。`mix A.wav B.wav` 同时播放两个文件，逐样本相加并限幅，较长音轨保留至末尾。`record voice.wav` 从 AC97 录入半秒，保存为新的私有 PCM WAV。输入需实际支持录音的后端；默认 SDL 禁用了输入，测试后端仅产生静音。没有声卡或录音未完成会返回失败。

```text
net
browse 10.0.2.2 /index.html 8080
fetch 10.0.2.2 /demo.aop 8080 demo.aop
install demo.aop
run demo.user
```

`fetch HOST /path PORT FILE` 只接受完整的 200 响应和非空正文，只新建私有文件。上限为 128 KiB。浏览器和终端共享 HTTP 客户端，支持 `Content-Length`、分块传输、最多四次同站根相对跳转。要求连接关闭，不支持压缩响应。文本视图最多显示约 16 KiB，忽略脚本与样式，不执行脚本。手工下载与安装不验证发布者，签名软件源见下节。

## 签名软件源和 A/B 更新

使用 OpenSSL 3，优先在 PATH 中查找，也支持 Git for Windows 自带版本。示例使用回环地址。发布者使用新目录生成 Ed25519 密钥，`sign.pem` 为私钥，仅把 `trust.pem` 通过独立渠道交给使用者。不要把私钥放进站点目录。发布操作只生成本地文件。

```powershell
python -B tools/channel.py keygen build/dev-keys
python -B tools/sdk.py user/counter.at counter build/counter-sdk
python -B tools/channel.py publish build/site build/dev-keys/sign.pem build/counter-sdk/counter.aop build/preview/AOS-0.11.0.aos
python -B -m http.server 8080 --bind 127.0.0.1 --directory build/site
```

另开 PowerShell 运行以下命令。`build/my-aos` 是由 `release.py install` 建立的 GPT 安装目录。每个软件源允许一个系统包和最多 64 个 SDK 应用包；只发布应用时省略 `.aos`。

```powershell
python -B tools/release.py run build/my-aos --channel http://127.0.0.1:8080 --trust build/dev-keys/trust.pem
```

宿主在开机前下载并验证 `index.json`、`index.sig`，按已签名目录中的大小和 SHA-256 核对每个应用，使用 QEMU `fw_cfg` 提供只读快照。Ashell 输入 `store` 查看列表，`store counter.aop` 安装。关机重开后刷新列表。宿主只允许 HTTPS 源和回环 HTTP 源，拒绝重定向；来宾中禁用网络会关闭 `store` 和更新入口。

若启用了包含系统包的软件源，UID 1 在 Ashell 执行 `update yes` 将请求关机。QEMU 正常退出后，宿主重新取得并验证签名目录和系统包，校验新版本严格高于当前版本，写入另一槽，再切换状态。普通关机不会更新。升级结束后再次运行 `release.py run`。当前版本已是最新时，宿主会拒绝重复升级。也可在关闭虚拟机后直接运行：

```powershell
python -B tools/release.py online build/my-aos http://127.0.0.1:8080 build/dev-keys/trust.pem
python -B tools/release.py status build/my-aos
```

签名保护软件源目录与目录指定的包内容；它不提供 UEFI Secure Boot、来宾原生 TLS 或离线裸 `.aop` 的独立签名。`channel` 测试用临时密钥和回环服务器，分别检查签名、目录、应用、系统包损坏时拒绝操作，再执行安装、关机升级及旧版回滚。
