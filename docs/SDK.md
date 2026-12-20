# AOS 应用开发

## 来宾内编译

按 `2` 进入文件管理器，`N` 新建 `math.at`，回车进入正文。可直接输入英文 `i32` 和数字运算，中文关键字通过 `F9` 拼音输入，输入代码标点时切回英文。保存用 `F8`。

```text
开始(){
    整数 i=1;
    整数 n=0;
    假如(i<=10){
        n=n+i;
        i=i+1;
    }
    如果(n==55){打印("total",n);}否则{打印("wrong");}
};
```

文件列表选中源码后按 `X` 运行，或 `B` 编译。也可在 Ashell 运行：

```text
run math.at
compile math.at
run math.user
```

两条运行路径都应输出 `total 55`。`compile` 只创建新文件，不覆盖已有程序；再次构建请先移动旧输出。`math.user` 生成后无需 `math.at` 即可单独运行。编译到文件时使用系统模板的可执行代码区和只读常量，装载时应用普通用户程序的 PE 与页面权限检查。

[前端](../user/atvm.at) 接受可选的 `开始(){ ... };` 包裹、`//` 行注释、赋值、括号、加减乘除余、比较、带花括号的 `如果` / `否则` 和 `假如`、`打印` / `输出`。输出项可使用字符串、转义引号、反斜线、`\n` 和 `\t`。变量可写 `i32 x=1;` 或 `设 x:i32=1;`。整数包括 `整数`（i32）、`i8/u8` 至 `i64/u64`、`isize/usize`，另有 `bool`、`真`、`假`。支持十进制和 `0x` 字面量。除法向零截断；赋值收窄溢出、除零、下标越界或非法语法会结束当前应用。

`run file.at` 先完成语法检查再执行中间指令，单次最多 100 万步。[原生代码生成器](../user/native.at) 将变量、算术、条件跳转与输出调用写成 AMD64 机器指令，使用 `atbase.user` 的 64 KiB 预留区，运行时不解释中间指令。生成程序没有解释器的步数限制，可用 `start` 后台运行，必要时在 Ashell 执行 `kill PID`。

同目录创建 `lib.at`：

```text
声明 fact(n:i32)->i32 {
    如果(n<=1){返回 1;}
    返回 n*fact(n-1);
};
```

主文件 `main.at`：

```text
导入.文件("lib.at");
C结构 Item { amount:i32; values:u16[3]; };
开始(){
    Item rows[2];
    rows[1].amount=fact(6);
    rows[1].values[2]=42;
    打印(rows[1].amount,rows[1].values[2]);
};
```

运行和编译后执行均输出 `720 42`。模块路径相对于导入文件，限入口源码所在树内的可读 `.at`，禁止 `..` 和绝对路径。重复导入只处理一次，循环导入报错。函数可前向调用和递归，最多 12 个标量参数，返回标量或 `void`。数组与结构体使用帧内槽位，不承诺 C ABI 布局。局部变量遵循块作用域。每个文件最多 16 KiB；总上限为 16 个文件、64 个函数、32 种结构体、每种 16 个字段、每帧 192 个名字和 768 个值槽、64 层调用帧、8,192 条中间指令。表达式与块嵌套分别限制为 16 和 12。原生代码和常量共用 64 KiB，超出时不发布输出。

### 小编译器自举

在 Ashell 的空目录执行：

```text
example seed.at
cp seed.at second.at
cp seed.at third.at
compile seed.at
compile second.at seed.user
compile third.at second.user
```

`example` 将随系统携带的 [bootstrap.at](../user/bootstrap.at) 复制为私有源码。`compile 源码.at 编译器.user` 仅授予当前账户私有编译器读取指定源码、获取模板和新建同名 `.user` 的权限。小编译器使用保留导入 `builder.at` 的 B/E/P/G/S/X 接口，分别读取源字节、追加机器码、回填 32 位相对位移、读取和写入工作槽、结束编译。其语法是 `i32`、单个小写字母变量、英文函数名、最多三个参数、条件、循环及单整数打印。仅用于自举示例。`--case bootstrap` 检查第二、三代完整 PE 相同，再用第三代构建独立的递归程序。完整宿主工具链、PE 模板、内核和引导器仍由 Windows 构建。

## 宿主 SDK

`runtime/app.at` 和 `runtime/user.at` 提供最小运行时。示例：[sample.at](../user/sample.at)。在 `AtlanageOS/user/` 新建独立源文件时可从以下内容开始：

```text
导入.文件("../runtime/app.at");
入口 不返回 声明 main()->void {
    print_text(转换(u8*,"AOS application\n"));
    terminate(0);
};
```

```powershell
python -B -X utf8 tools/sdk.py user/sample.at mydemo build/mydemo
python -B -X utf8 tools/aos.py run --data build/mydemo/data.raw
```

SDK 创建新的输出目录，内含 `mydemo.user`、`mydemo.aop` 和一块只预置该包的测试数据盘。在来宾终端执行：

```text
install mydemo.aop
run mydemo.user threads
uninstall mydemo.user
```

示例在两个线程中分别执行 128 次带互斥锁的递增，验证两个退出码并输出 `Joined 2 threads: 256`。`SYS_THREAD` 接收可执行入口地址和一个 `usize` 参数，返回线程 ID。入口按 Microsoft x64 调用约定接收参数，调用 `terminate` 退出；创建者通过 `SYS_JOIN` 取得一次退出码。线程共享页表，各自拥有 16 KiB 用户栈与下方的保护页。主进程退出时释放组内全部映射。

### 独立图形应用

在 Ashell 输入 `install counter.aop`，返回桌面展开 `F5`，选 `counter` 启动。`Add one` 递增，`Reset` 清零，`Done` 正常退出，关闭按钮或 `F7` 停止进程。`uninstall counter.user` 可卸载。源码见 [counter.at](../user/counter.at)，运行时见 [panel.at](../runtime/panel.at)。

`A3_开始面板` 清空本地面板，`A3_面板项(x,y,width,label,kind)` 追加标签（0）或按钮（1）并返回从 1 开始的编号。`A3_提交面板` 提交值快照，`A3_等待按钮` 等待对应编号。内容区 360×234，原点在左下，控件高 34，最多八项，标签最多 63 字节。每个动态主进程可有一个面板，窗口服务通过快照序号投递点击，退出时撤销窗口。当前实现支持标签和按钮，不包含完整的 Windows AUI3 控件、图形和脚本运行时。

### 文件格式与权限

- 进程映像：`AT-V2.exe -freestanding -target=x86_64-none -base=0x8000000000` 生成的 AMD64 Native PE32+。最大虚拟映像 `0x3c0000` 字节。无 DLL 导入、TLS 和运行时动态重定位，不允许可写且可执行的节。系统按通用寄存器 ABI 调度。
- `AOSAPP1`：64 字节头后接单个原生 PE 文件。小端 `<8sII24s24x`，依次为 `AOSAPP1\0`、正文长度、从偏移 16 开始的 Adler-32、以零结尾的 `.user` 文件名和保留区。包总长不超过 128 KiB。校验和用于检测损坏，不认证来源。
- 安装时拒绝无效程序、越界、同名或受保护的运行时名称；卸载只接受当前用户安装且未运行的项目。安装目标位于根目录，运行时可写绝对路径，例如 `run /mydemo.user`。
- 动态应用可以输出、取得参数、查询时间、休眠、退出、创建和等待线程；主进程可以读取以参数显式指定且当前用户可读的文件，提交自己的面板。系统编译器另有源码导入权限。普通应用不能任意写盘、改桌面、操作电源或访问网卡。启动服务和动态任务共 12 个槽，其中 7 个供进程与线程共享。调用号和结构以 [calls.at](../runtime/calls.at) 为准。
