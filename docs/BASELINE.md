# AOS 工具链

`SHA256.json` 记录 `toolchain/` 和 `tests/` 中的固定输入。校验以文件字节为准，包括换行和编码。

| 文件 | 用途 |
| --- | --- |
| `toolchain/AT-V2.exe` | Windows x64 编译器 |
| `toolchain/atl_rt.obj` | Windows 应用运行时 |
| `toolchain/atl_rt_boot.obj` | 编译器自举运行时 |
| `toolchain/self-hosted/atlv1.at` | 编译器入口 |
| `toolchain/self-hosted/atl_rt.at` | 运行时入口 |
| `toolchain/工具/at_native.py` | 裸机和 UEFI 目标构建 |

## 完整性检查

在项目根目录执行：

```powershell
python -B -X utf8 tools/check.py --verify-only
python -B -X utf8 tools/check.py
python -B -X utf8 tools/check_host_edges.py
```

第一条检查 SHA-256 及两个源码入口的依赖。第二条增加宿主编译、汇编、链接、模块、静态数值和向量测试。第三条检查整数边界、异常、引用、词法诊断及 COFF 立即数。自动调度在 OpenCL 不可用时使用 CPU。

## 构建目标

普通 Windows 程序链接 `atl_rt.obj`。`-target=x86_64-none` 和 `-target=x86_64-uefi` 使用独立的入口和原生 ABI。裸机镜像不链接 Windows 应用运行时。

[工具链重建](../toolchain/engineering/HANDOFF.md) · [裸机编译](FREESTANDING.md) · [启动与调试](BOOT.md)
