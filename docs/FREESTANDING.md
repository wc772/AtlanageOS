# Atlanage 裸机编译

## 构建路径

在 `AtlanageOS/` 中执行命令。Windows x64 宿主需要 `python.exe`（3.11+）、`clang.exe`、`lld-link.exe` 和 `llvm-objdump.exe`。专项检查另需 `llvm-nm`、`llvm-readobj` 和 `llvm-symbolizer`。本机使用 Python 3.12、LLVM 20.1.2。

`toolchain/AT-V2.exe` 在解析宿主选项前分流裸机目标。原生前端读取自举编译器 `-native-tokens` 输出的词法单元，保留字面量和 `.at` 行号，用独立的静态语法和类型规则生成临时 C11，交给 Clang 生成 AMD64 COFF。LLD 用 `/nodefaultlib` 链接。编译工具在宿主运行，不放进镜像。默认的 Windows 编译、自举和 `-c` 模块 ABI 未改为裸机 ABI。

```powershell
New-Item -ItemType Directory -Path build -Force | Out-Null
.\toolchain\AT-V2.exe -freestanding -check tests/native_values.at
.\toolchain\AT-V2.exe -freestanding -S tests/native_cpu.at '-out=build/cpu.s'
.\toolchain\AT-V2.exe -target=x86_64-none -g tests/native_kernel.at '-base=0x400000' '-out=build/kernel.sys'
.\toolchain\AT-V2.exe -target=x86_64-none -g -c tests/native_kernel.at '-out=build/kernel.obj'
.\toolchain\AT-V2.exe -target=x86_64-uefi -g -c tests/native_boot.at '-out=build/boot.obj'
.\toolchain\AT-V2.exe -target=x86_64-uefi -g -link build/boot.obj build/kernel.obj '-out=build/BOOTX64.EFI'
```

| 选项 | 行为 |
| --- | --- |
| `-freestanding` | 默认 `x86_64-none`。单独使用下列任一 `-target=` 也会启用裸机模式 |
| `-target=x86_64-none` | x64 Native 子系统 PE32+，默认 `.sys`、首选基址 `0x200000`，不是 Windows 驱动或可直接启动的磁盘 |
| `-target=x86_64-uefi` | EFI Application 子系统 PE32+，默认 `.efi`，保留 DIR64 基址重定位和无 DLL 导入检查 |
| `-check`、`-c`、`-S`、`-link` | 检查但不发布产物、编译 COFF、输出 Intel 语法汇编、只链接已有 COFF。`-S` 将汇编回装为临时对象，执行与 `-c` 相同的显式入口和符号检查。默认由源码直接生成镜像 |
| `-entry=名称`、`-base=地址` | 指定入口、64 KiB 对齐的首选加载地址。可用 `入口` 属性或 `预处理.入口`；冲突报错 |
| `-O0` 至 `-O3`、`-Os` | LLVM 优化等级，默认 `-O2` |
| `-no-simd`、`-no-fp` | 默认只使用通用寄存器，关闭红区、栈保护器及宿主栈探测。大栈帧须由调用方保证空间 |
| `-simd` | 允许浮点和 SIMD，运行前由内核初始化并管理相应 CPU 状态。中断入口仍需独立以通用寄存器模式编译 |
| `-g`、`-A` | 保留 CodeView/PDB 调试信息、打印编译摘要。链接总是产生 `.map` |

同一编译单元可用逗号或空格列出多个 `.at` 文件，也可用 `导入.文件("./x.at");`。独立对象使用 `外部("符号") 声明 ...;` 声明另一单元的函数，再将对象一起链接。每份 `.obj.atmeta` 保存对象摘要、原生签名、结构及函数指针布局、入口和 SIMD 模式，请与 `.obj` 一同保存。外部工具生成的不带元数据的 COFF 只能做目标和符号检查，调用约定由提供方保证。

读取 `.atmeta` 时会核对文件摘要、元数据格式和 COFF 公开函数表。发布时最后替换主文件；如果系统因文件被占用而拒绝替换，驱动会尝试回滚已替换的 `.atmeta`、`.map` 或 `.pdb`。这不是跨文件的断电原子操作。

## 原生子集

```at
紧凑 C结构 Packet {
    kind:u8;
    value:u32;
};
编译期断言(布局.大小(Packet)==5);
编译期断言(布局.偏移(Packet,value)==1);

导出("answer") 原生 声明 答案()->i64 {
    整数 n=40;
    设 p:整数* = &n;
    返回 *p+2;
};
```

`有` 声明的值不可写。原生指针不提供内存安全保证。下面两个测试文件展示可直接编译的完整写法：[数值与 ABI](../tests/native_values.at)、[硬件与中断](../tests/native_cpu.at)。

- 参数使用 `名:类型`，返回类型使用 `->类型`，省略返回类型默认为 `i64`，无返回值写 `->void`。函数名可省略 `声明` 前缀。`原生` 在此目标隐含生效。
- `i8/u8`、`i16/u16`、`i32/u32`、`i64/u64`、`isize/usize`、`bool`、`p`（空类型指针）、`T*`、`函数指针`、`C结构`、定长数组。`整数` 默认 `i32`，`预处理.数长(短)` 使用 `i16`。`-simd` 允许 `f32/f64`、`浮数/浮点数`。`设` 必须写明类型。未初始化的原生变量与部分初始化的数组其余元素补零。
- `&`、`*`、`[]`、`.`、`->`、指针加减、`转换(类型,值)` 和数值类型转换。整数提升、混合有符号比较、无符号回绕和显式截断按 Clang C11 规则。常量越界报错；有符号加减乘溢出、非法移位、整数除零与会丢失有效位的隐式整数截断可产生硬件陷阱，不调用宿主异常运行时。
- `紧凑` 与 `对齐(n)` 在 `C结构` 上表示最大字段对齐；全局变量和函数上的 `对齐(n)` 指定额外对齐。`布局.大小(T)`、`布局.对齐(T)`、`布局.偏移(T,字段)`、`编译期断言(条件,"信息")` 可在生成机器码前核对布局。
- `如果/又如果/否则`、`判断/是/不是`、`循环(初始化;条件;步进)`、`假如`、`若...假如`、`继续;`、`跳出;`、`来到`。循环头要求初始化赋值和条件，步进可省略，两个分隔符均可写 `;` 或 `,`。不接受旧循环或独立 `结束;`。
- 支持预处理入口、整数位宽和常量。`预处理.有` 要求能在编译期求值，不能用可变全局量、带副作用的表达式或普通函数调用充当常量。不支持宿主动态对象、GC、AMM、任务运行时、ATM、异常捕获、宿主 I/O、动态库加载和宿主包。
- `调用约定(win64)` 为默认值，`efiapi` 同为 Microsoft x64，`sysv` 用于另行声明的函数。入口不可采用 SysV 或中断 ABI。EFI 入口有两个指针宽度参数并返回 64 位状态。默认查找 `efi_main`、`EfiMain`、`开始`；内核目标查找 `kernel_main`、`_start`、`开始`。中文符号默认按 UTF-8 转十六进制加 `at_utf8_` 前缀，可用 `导出("name")` 指定 ASCII 名称。
- `段(".kernel")`、`不返回`、`裸函数`、`中断`。裸函数只允许基本汇编，须自行维护栈和返回。中断入口使用专用 ABI，按是否有硬件错误码选择一或两个参数，返回指令为 `iretq`。端口、控制寄存器与 `汇编("指令","被修改的寄存器")` 需放在 `不安全{...}` 中。只在具备相应权限的目标环境执行。

## 内建与错误处理

| 接口 | 用法 |
| --- | --- |
| `内存.复制/移动/填充/清零` | 目标指针、来源指针或填充值、字节数。清零只传目标和字节数。重叠区域用移动 |
| `内存.读32/写32`、`内存.易失读32/易失写32` | 另有 8、16、64 位；易失访问须满足设备要求与对齐约束 |
| `内存.屏障()`、`内存.编译屏障()` | 顺序一致的硬件屏障、只约束编译器的屏障 |
| `原子.读取/写入/交换/加/比较交换` | 对齐整数地址，顺序一致。加法返回旧值。比较交换传入地址、预期值的地址、新值，返回是否成功 |
| `硬件.读端口8/写端口8` | 另有 16、32 位。提供 `关中断`、`开中断`、`停机`、`暂停`、`读取时钟`、`刷新页`、`装载GDT`、`装载IDT` |
| `硬件.读CR3/写CR3` | 另有 CR0、CR4、CR8、只读 CR2；支持 `CPUID`、`读MSR/写MSR`、`读取标志/写入标志`、`断点` |
| `调试.故障(code)`、`调试.帧指针()` | 故障码置于 RAX 后执行 `ud2`，或获取当前帧指针。异常接管和日志输出仍需内核实现 |

`工具/at_native.h` 提供无操作系统依赖的内建，编译器生成的聚合初始化等如需 `memcpy/memmove/memset/memcmp`，链接器会使用 `工具/at_native_memory.c`。不提供隐式堆分配器。原生指针、外部对象及内联汇编只适用于受信任的代码。

## 测试与调试

```powershell
python -B -X utf8 tools/check.py
python -B -X utf8 tools/check_native.py
python -B -X utf8 tools/check_boot.py
```

`check_native.py` 用独立 C 调用方验证原生返回 `42` 和多参数 ABI，检查 COFF、导入表、指令、类型错误、跨单元签名、调试行号和栈展开。含特权指令的对象只做反汇编，不在宿主用户态执行。

`check_boot.py` 默认查找`build/qemu/qemu-system-x86_64.exe` 或 PATH 中的 QEMU。也可传 `--qemu <程序> --code <OVMF_CODE.fd> --vars <OVMF_VARS.fd>`。每轮使用独立变量区副本、只读 FAT 测试目录、单核 TCG 和禁用网络的虚拟机。测试镜像中[固件入口](../tests/native_boot.at)读取内存图，成功退出启动服务后调用独立编译的[内核测试入口](../tests/native_kernel.at)。检查串口顺序 `AOS:EFI_ENTRY`、`AOS:KERNEL_ENTRY` 和 QEMU 退出码 33。`build/boot-*/` 保留镜像、命令、指纹与日志。仅用于虚拟机测试，程序写入 QEMU 的 `0xf4` 测试端口，不要用于真机。

`-g` 构建后保留同目录 `.pdb`。`tools/trace_native.py <镜像> <异常PC> --base <实际加载基址>` 用 `llvm-symbolizer` 定位 `.at` 行号。可追加 `--rbp <帧指针> --stack <原始栈快照> --stack-base <快照起始地址>`。展开器读取 PE 的 `.pdata` 和展开记录，只处理同一镜像内、序言完成后且未进入尾声的普通 RBP 固定栈帧，最多 64 层。它不解析裸函数、跨中断切栈、链式展开和损坏的帧。单独的 `.map` 也可以查看符号地址。
