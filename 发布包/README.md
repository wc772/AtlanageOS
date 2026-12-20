# AtlanageOS 0.15.0

| 文件 | 内容 |
| --- | --- |
| `AOS-Live.iso` | x86-64 UEFI 启动镜像 |
| `AOS-0.15.0-source.zip` | 源码、工具链和构建脚本。入口文档：`AtlanageOS/README.md` |
| `SHA256SUMS` | 镜像和源码包的 SHA-256 |

虚拟机配置：Q35、OVMF、标准 VGA、256 MiB 内存。挂载 ISO，从虚拟光驱启动。Live 模式关机后清空临时数据。

`F5` 打开应用菜单，`Ctrl+I` 打开设置，`F3` 进入 Ashell。

在 PowerShell 中核对文件：

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\AOS-Live.iso, .\AOS-0.15.0-source.zip
Get-Content .\SHA256SUMS
```
