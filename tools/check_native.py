"""Build and exercise freestanding objects without executing kernel code on Windows."""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from trace_native import Image


ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "toolchain" / "AT-V2.exe"
TESTS = ROOT / "tests"
BUILD = ROOT / "build"


def run(*args, cwd, success=True):
    result = subprocess.run(args, capture_output=True, cwd=cwd, timeout=90)
    text = (result.stdout + result.stderr).decode("utf-8", "replace")
    if result.returncode != (0 if success else 1):
        raise AssertionError(f"{args}: {result.returncode}\n{text}")
    return text


def native(*args, cwd, success=True, cc=None):
    return run(cc or CC, "-freestanding", *args, cwd=cwd, success=success)


def build_boot(work, cc=None):
    native("-target=x86_64-uefi", "-c", "-g", TESTS / "native_boot.at", "-out=boot.obj", cwd=work, cc=cc)
    native("-target=x86_64-none", "-c", "-g", TESTS / "native_kernel.at", "-out=kernel.obj", cwd=work, cc=cc)
    native("-target=x86_64-uefi", "-link", "-g", "boot.obj", "kernel.obj",
           "-out=BOOTX64.EFI", cwd=work, cc=cc)
    return work / "BOOTX64.EFI"


class Native(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="裸机 检查 ", dir=BUILD)
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def source(self, text, name="main.at"):
        path = self.work / name
        path.write_text(text, encoding="utf-8")
        return path

    def cc(self, *args, success=True):
        return native(*args, cwd=self.work, success=success)

    def tool(self, *args):
        return run(*args, cwd=self.work)

    def caller(self, obj, code):
        self.source(code, "caller.c")
        self.tool("clang", "--target=x86_64-pc-windows-msvc", "-ffreestanding",
                  "-fno-stack-protector", "-nostdinc", "-c", "caller.c", "-o", "caller.obj")
        self.tool("lld-link", "/nodefaultlib", "/entry:call_test", "/subsystem:console",
                  "/out:caller.exe", "caller.obj", obj)
        result = subprocess.run([self.work / "caller.exe"], cwd=self.work, timeout=10)
        self.assertEqual(result.returncode, 42)

    def test_independent_c_abi(self):
        self.cc("-c", TESTS / "native_values.at", "-out=values.obj")
        self.assertFalse(self.tool("llvm-nm", "-u", "values.obj").strip())
        self.caller("values.obj", """
            typedef unsigned long long U;
            typedef long long I;
            I answer(void);
            I bridge(I, I);
            I verify_widths(signed char,unsigned char,short,unsigned short,int,unsigned,I,U);
            unsigned check_data(unsigned char*,U);
            _Bool exchange(U*,U,U);
            int call_test(void) {
                unsigned char bytes[5]={1,2,3,0,5};
                U value=17;
                if (check_data(bytes,5)!=11+0x302) return 1;
                if (exchange(&value,1,9) || !exchange(&value,17,9) || value!=9) return 2;
                if (verify_widths(-1,255,-2,65535,-3,1,-4,2)!=65783) return 3;
                if (bridge(30,12)!=42) return 4;
                return (int)answer();
            }
        """)

    def test_original_module(self):
        self.cc("-c", TESTS / "dep_chain_leaf_v1.at", "-out=leaf.obj")
        self.assertFalse(self.tool("llvm-nm", "-u", "leaf.obj").strip())
        self.assertIn("at_utf8_e580bc", self.tool("llvm-nm", "leaf.obj"))
        self.caller("leaf.obj", "long long at_utf8_e580bc(void);"
                    "int call_test(void){return (int)at_utf8_e580bc()+41;}")

    def test_registers(self):
        self.cc("-c", TESTS / "native_cpu.at", "-out=cpu.obj")
        asm = self.tool("llvm-objdump", "-dr", "cpu.obj")
        for op in ("iretq", "cpuid", "hlt", "inb", "outb", "cr3", "lgdt", "lidt", "invlpg", "rdtsc"):
            self.assertIn(op, asm)
        self.assertNotRegex(asm, r"\b[xzy]mm[0-9]+")
        self.assertFalse(self.tool("llvm-nm", "-u", "cpu.obj").strip())

    def test_float_opt_in(self):
        src = self.source("声明 multiply(a:f64,b:f32)->f64{返回 a*b;}")
        self.cc("-check", src, success=False)
        self.cc("-simd", "-c", src, "-out=math.obj")
        self.assertIn("mulsd", self.tool("llvm-objdump", "-d", "math.obj"))
        self.caller("math.obj", "double multiply(double,float);"
                    "int call_test(void){return (int)multiply(6.0,7.0f);}")
        self.cc("-link", "math.obj", "-entry=multiply", "-out=wrong.sys", success=False)

    def test_images(self):
        build_boot(self.work)
        self.cc("-target=x86_64-uefi", "-g", TESTS / "native_boot.at", "kernel.obj", "-out=direct.efi")
        self.cc("-target=x86_64-none", "-base=0x400000", "-g",
                TESTS / "native_kernel.at", "-out=kernel.sys")
        for path in ("BOOTX64.EFI", "direct.efi", "kernel.sys"):
            header = self.tool("llvm-readobj", "--file-headers", "--coff-imports",
                               "--coff-basereloc", "--sections", path)
            self.assertIn("IMAGE_SUBSYSTEM_" + ("NATIVE" if path.endswith("sys")
                                               else "EFI_APPLICATION"), header)
            self.assertIn("Type: DIR64", header)
            self.assertIn("ImportTableRVA: 0x0", header)
            self.assertNotIn(".dll", header.lower())
            self.assertIn(".kernel", header)
            self.assertIn(".pdata", header)
            self.assertTrue((self.work / (path + ".map")).is_file())
            data = (self.work / path).read_bytes()
            optional = struct.unpack_from("<I", data, 60)[0] + 24
            rva, base = struct.unpack_from("<I4xQ", data, optional + 16)
            self.assertEqual(base, 0x400000 if path.endswith("sys") else 0)
            source = self.tool("llvm-symbolizer", "--obj=" + path, hex(base + rva))
            self.assertIn("native_kernel.at:" if path.endswith("sys") else "native_boot.at:", source)

    def test_language(self):
        self.source("预处理.有 limit 6\n声明 mul(x:i32)->i32{返回 x*limit;}", "乘法.at")
        src = self.source('导入.文件("./乘法.at");\n'
                          '预处理.入口 运行()\n原生 声明 运行()->i32{'
                          '有 整数 x=7;整数 i=0,r=0;'
                          '若{i++;如果(i<2)继续;r+=i;}假如(i<3);'
                          '判断(r){是 5: 跳出; 不是: 返回 1;};'
                          '假如(i>0){i--;};来到 done;返回 2;done:返回 mul(x)+i;}')
        self.cc("-c", src, "-out=language.obj")
        meta = json.loads((self.work / "language.obj.atmeta").read_text(encoding="utf-8"))
        self.assertEqual(meta["entry"], "运行")
        self.cc("-link", "language.obj", "-out=language.sys")
        self.caller("language.obj", "int at_utf8_e8bf90e8a18c(void);"
                    "int call_test(void){return at_utf8_e8bf90e8a18c();}")

    def test_memory(self):
        src = self.source("声明 kernel_main(dst:p,n:usize)->usize{"
                          "u8 buf[8192];内存.复制(dst,buf,n);内存.易失写32(dst,42);"
                          "内存.屏障();返回 内存.易失读32(dst);}")
        self.cc("-O0", src, "-out=memory.sys")
        self.assertNotIn(".dll", self.tool("llvm-readobj", "--coff-imports", "memory.sys").lower())
        self.cc("-S", src, "-out=memory.s")
        self.assertNotIn("xmm", (self.work / "memory.s").read_text(encoding="utf-8"))

    def test_invalid_source(self):
        cases = [
            '开始(){输出(42);}', '开始(){设 x=1;返回 x;}', '预处理.ATM(2)\n开始(){返回 2;}',
            '开始(){整数 x=2147483648; 返回 x;}', '开始(){u8 x=256;返回 x;}',
            '开始(){硬件.停机();返回 0;}', '开始(){汇编("cli");返回 0;}',
            '开始(){循环(真){}返回 0;}', '开始(){假如(真){结束;};返回 0;}',
            '开始(){有 x=3;x=4;返回 x;}', '编译期断言(布局.大小(u64)==4);',
            '开始(){返回 1;} /*', '开始(){返回 @1;}', '开始(){返回 1/0;}',
            '开始(){返回 1.0;}', '开始(){返回 未定义(1);}', '开始(){返回 1;} 开始(){返回 2;}',
            '开始(){返回 0;} 入口 声明 other()->void{返回;} 预处理.入口 开始()',
            '开始(){不安全{汇编("pxor xmm0, xmm0");} 返回 1;}',
            '开始(){返回 42;}\x00开始(){返回 17;}',
            '外部("atl_malloc") 声明 alloc(n:usize)->p;',
            '预处理.有 x 1\n预处理.结束\n开始(){返回 x;}',
        ]
        for index, code in enumerate(cases):
            with self.subTest(code=code):
                path = self.source(code)
                dest = self.work / f"invalid{index}.obj"
                output = self.cc("-c", path, "-out=" + str(dest), success=False)
                self.assertNotIn("Traceback", output)
                self.assertFalse(dest.exists())

    def test_invalid_link(self):
        self.cc("-c", self.source('外部("sum") 声明 sum(x:u64)->u64;'
                                  '开始(){返回 i64(sum(2));}'), "-out=a.obj")
        self.cc("-c", self.source("声明 sum(x:i32)->i32{返回 x;}"), "-out=b.obj")
        for args in (("-link", "a.obj"), ("-link", "a.obj", "b.obj"),
                     ("-link", "-entry=absent", "b.obj"), ("-target=x86_64-uefi", "-link",
                                                          "-entry=sum", "b.obj")):
            with self.subTest(args=args):
                self.cc(*args, "-out=bad.efi", success=False)
                self.assertFalse((self.work / "bad.efi").exists())
        shutil.copyfile(self.work / "a.obj", self.work / "b.obj")
        self.assertIn("元数据", self.cc("-link", "b.obj", success=False))

    def test_layout_mismatch(self):
        for first, second in (
            ("C结构 A{x:u32;};", "C结构 A{x:u64;};"),
            ("函数指针 A(u32)->u64;", "函数指针 A(u32)->u32;"),
        ):
            self.cc("-c", self.source(first + "开始(){返回 0;}"), "-out=a.obj")
            self.cc("-c", self.source(second + "other(){返回 1;}"), "-out=b.obj")
            self.assertIn("布局", self.cc("-link", "a.obj", "b.obj", success=False))

    def test_pointer_and_loop(self):
        src = self.source("声明 sum(p:u32*)->u32{循环(整数 i=0;i<2;i++){p[i]+=1;}"
                          "返回 *p+p[1]+u32(i);}")
        self.cc("-c", src, "-out=ptr.obj")
        self.caller("ptr.obj", "unsigned sum(unsigned*);"
                    "int call_test(void){unsigned a[]={12,26};return sum(a);}")

    def test_loop_headers(self):
        src = self.source("声明 calc()->i32{整数 s=36;"
                          "循环(整数 i=0,i<4,i++){如果(i==1)继续;s+=i;}"
                          "循环(i=0;i<1,){i++;s++;}返回 s;}")
        self.cc("-c", src, "-out=loop.obj")
        self.caller("loop.obj", "int calc(void);int call_test(void){return calc();}")
        for header in (";;", "整数 i=0;;i++", ";1;", "整数 i;i<3;i++", "整数 i=0;i<3;"):
            with self.subTest(header=header):
                loop = "开始(){循环(" + header + "){跳出;};返回 0;}"
                self.cc("-check", self.source(loop), success=header == "整数 i=0;i<3;")

    def test_constants(self):
        src = self.source("编译期断言(-9223372036854775808<0);"
                          "预处理.有 n 6*7\n编译期断言(n==42);"
                          "声明 answer()->i64{返回 n;}")
        self.cc("-c", src, "-out=number.obj")
        self.caller("number.obj", "long long answer(void);int call_test(void){return (int)answer();}")

    def test_nonconstant_directive(self):
        for value in ("counter++", "counter", "read()"):
            with self.subTest(value=value):
                src = self.source("整数 counter=0;\nread(){counter++;返回 counter;}\n"
                                  "预处理.有 next " + value + "\n开始(){返回 next;}")
                self.cc("-check", src, success=False)

    def test_entry_consistency(self):
        src = self.source("开始(){返回 42;}")
        for mode in ("-check", "-c", "-S"):
            with self.subTest(mode=mode):
                self.cc(mode, "-entry=missing", src, "-out=bad.s", success=False)
                self.assertFalse((self.work / "bad.s").exists())

    def test_bad_metadata(self):
        self.cc("-c", self.source("开始(){返回 42;}"), "-out=valid.obj")
        path = self.work / "valid.obj.atmeta"
        original = json.loads(path.read_text(encoding="utf-8"))
        for key, value in (("layouts", []), ("layouts", {"s_C": ["struct"]}),
                           ("simd", "false"), ("functions", [{}]), ("functions", []), ("entry", 5)):
            with self.subTest(key=key, value=value):
                path.write_text(json.dumps({**original, key: value}), encoding="utf-8")
                text = self.cc("-link", "valid.obj", "-out=bad.sys", success=False)
                self.assertNotIn("Traceback", text)
                self.assertIn("元数据", text)
                self.assertFalse((self.work / "bad.sys").exists())

    def test_failed_publish(self):
        src = self.source("开始(){返回 42;}")
        (self.work / "busy.obj").mkdir()
        sidecar = self.work / "busy.obj.atmeta"
        sidecar.write_bytes(b"old metadata")
        self.cc("-c", src, "-out=busy.obj", success=False)
        self.assertEqual(sidecar.read_bytes(), b"old metadata")

    @unittest.skipUnless(os.name == "nt", "Windows denies replacement of an open object")
    def test_locked_object(self):
        self.cc("-c", self.source("开始(){返回 42;}"), "-out=existing.obj")
        obj = self.work / "existing.obj"
        meta = self.work / "existing.obj.atmeta"
        old_obj, old_meta = obj.read_bytes(), meta.read_bytes()
        with obj.open("rb"):
            self.cc("-c", self.source("开始(){返回 7;}"), "-out=existing.obj", success=False)
        self.assertEqual(obj.read_bytes(), old_obj)
        self.assertEqual(meta.read_bytes(), old_meta)
        self.cc("-link", obj, "-out=existing.sys")

    def test_trace(self):
        src = self.source("声明 a(x:u64)->u64{返回 x+1;}\n"
                          "入口 声明 b(x:u64)->u64{返回 a(x);}")
        self.cc("-O0", "-g", src, "-out=trace.sys")
        image = Image(self.work / "trace.sys", 0x10000000)
        addr = {}
        for line in (self.work / "trace.sys.map").read_text(encoding="utf8").splitlines():
            row = line.split()
            if len(row) >= 3 and row[1] in ("a", "b"):
                addr[row[1]] = int(row[2], 16) - image.preferred + image.base
        pcs = []
        for name in ("a", "b"):
            _, _, info = next(f for f in image.functions if f[0] == addr[name] - image.base)
            pcs.append(addr[name] + image.data[image.offset(info)+1])
        # Simulate a saved frame in a bounded stack dump; use the real PE unwind data.
        stack = bytearray(512)
        fp, parent = 0x1080, 0x1180
        saved, ret = image.frame(pcs[0], fp)
        struct.pack_into("<Q", stack, saved-0x1000, parent)
        struct.pack_into("<Q", stack, ret-0x1000, pcs[1]+1)
        self.assertEqual(list(image.unwind(pcs[0], fp, stack, 0x1000)), pcs)
        self.assertIn("main.at:", image.resolve(pcs[1]))
        with self.assertRaises(ValueError):
            list(image.unwind(pcs[0], fp, stack[:8], 0x1000))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cc", type=Path, default=CC)
    opts, remaining = cli.parse_known_args()
    CC = opts.cc.resolve(strict=True)
    BUILD.mkdir(exist_ok=True)
    unittest.main(argv=[__file__, *remaining], verbosity=2)
