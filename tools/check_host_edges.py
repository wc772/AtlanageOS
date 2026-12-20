"""Focused Windows code-generation and diagnostic checks, with independent expectations."""
import argparse
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "toolchain/AT-V2.exe"


def divrem(n, d):
    q = (-1 if (n < 0) != (d < 0) else 1) * (abs(n) // abs(d))
    return f"{q} {n-q*d}"


class HostEdges(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="host-edge-", dir=ROOT / "build")
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def build(self, code, *flags, reject=False):
        path = self.work / "example.at"
        path.write_bytes(code if isinstance(code, bytes) else code.encode("utf-8"))
        proc = subprocess.run([CC, "-check" if reject else "-exe", path, *flags],
                              cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(proc.returncode, int(reject), (code[:160], proc.stderr.decode("utf8", "replace")[:500]))
        return path.with_suffix(".exe")

    def output(self, code, *flags):
        result = subprocess.run([self.build(code, *flags)], cwd=self.work, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", "replace")[:500])
        return result.stdout.decode("utf8").splitlines()

    def test_literal_divisors(self):
        divisors = [1, 2, 7, 1 << 29, 1 << 30, 1 << 31, 1 << 32, 1 << 33, 1 << 40, 1 << 62]
        divisors += [-d for d in divisors]
        body = "".join(f"输出(x/{d},x%{d});" for d in divisors)
        values = (-2147483648, -1234567, -1, 0, 1, 2147483647)
        code = "calc(input){整数 x=input;" + body + "}开始(){" + "".join(
            f"calc({n});" for n in values) + "}"
        expected = [divrem(n, d) for n in values for d in divisors]
        for flags in ((), ("-pro",)):
            with self.subTest(flags=flags):
                got = self.output(code, *flags)
                self.assertEqual(len(got), len(expected))
                self.assertEqual([(values[i//len(divisors)], divisors[i % len(divisors)], x, y)
                                  for i, (x, y) in enumerate(zip(got, expected)) if x != y], [])

    def test_signed_division_differential(self):
        rng = random.Random(20261219)
        limit = 1 << 63
        pairs = [(n, d) for n in (-limit, -limit + 1, limit - 1, -(1 << 40), 1 << 40)
                 for d in (-limit, -4294967297, -2, 2, 4294967297, limit - 1)]
        pairs.extend((rng.randrange(-limit, limit), rng.randrange(-limit, limit) or 1)
                     for _ in range(100))

        def literal(n):
            return "(0-9223372036854775807-1)" if n == -limit else str(n)

        calls = "".join(f"calc({literal(n)},{literal(d)});" for n, d in pairs)
        code = "calc(x,y){输出(x/y,x%y);}开始(){" + calls + "}"
        expected = [divrem(n, d) for n, d in pairs]
        for flags in ((), ("-pro",), ("-Flash=R", "-O3")):
            with self.subTest(flags=flags):
                self.assertEqual(self.output(code, *flags), expected)

    def test_static_div_zero(self):
        for op in ("/", "%"):
            with self.subTest(op=op):
                code = ("calc(divisor){整数 x=37,r=9,z=divisor;尝试{r=x" + op + "z;输出(0);}"
                        "捕获(e){输出(1);};输出(r);尝试{x" + op + "=z;输出(0);}"
                        "捕获(e){输出(2);};输出(x);}开始(){calc(0);}")
                self.assertEqual(self.output(code), ["1", "9", "2", "37"])
            for expr in (f"x{op}0", f"x{op}=0"):
                with self.subTest(expr=expr):
                    self.build("开始(){整数 x=37;" + expr + ";}", reject=True)

    def test_int64_edges(self):
        for expr, value in (("x/y", "caught"), ("x%y", "0"), ("-x", "caught")):
            for flags in ((), ("-pro",)):
                with self.subTest(expr=expr, flags=flags):
                    code = ("calc(x,y){尝试{输出(" + expr + ");}捕获(e){输出(\"caught\");};}"
                            "开始(){calc(0-9223372036854775807-1,-1);}")
                    self.assertEqual(self.output(code, *flags), [value])

    def test_arithmetic_in_callee(self):
        code = ("multiply(a,b){返回 a*b;}divide(a,b){返回 a/b;}"
                "开始(){设 x=9223372036854775807;"
                "尝试{输出(multiply(x,2));}捕获(e){输出(1);};"
                "尝试{输出(divide(x,0));}捕获(e){输出(2);};"
                "尝试{输出(divide(0-x-1,-1));}捕获(e){输出(3);};"
                "输出(divide(-42,-1),multiply(6,7));}")
        for flags in (("-O0", "-Flash=R"), ("-O3", "-Flash=R"), ("-pro",), ()):
            with self.subTest(flags=flags):
                self.assertEqual(self.output(code, *flags), ["1", "2", "3", "42 42"])

    def test_constant_evaluation_errors(self):
        for expression in ("9223372036854775807+1", "(0-9223372036854775807-1)/(-1)",
                           "4294967296*4294967296", "1/0"):
            with self.subTest(expression=expression):
                self.build("预处理.如果(" + expression + "): 输出(1);\n输出(2);", reject=True)

    def test_eval_order(self):
        for decl in ("整数", "设"):
            with self.subTest(decl=decl):
                code = f"开始(){{{decl} a=3;{decl} b=a+a++;输出(a,b);}}"
                self.assertEqual(self.output(code), ["4 6"])

    def test_loop_width_and_unwind(self):
        code = ("预处理.数长(短)\n开始(){整数 i=32765,s=10;"
                "尝试{循环(i=32765;i<32768;i++){s+=1;}}捕获(e){输出(i,s);};"
                "整数 n=16,b=32760;尝试{循环(整数 j=0;j<n;j++){b+=j;}}"
                "捕获(e){输出(j,b);};}")
        self.assertEqual(self.output(code), ["32767 13", "4 32766"])

    def test_vector_reductions(self):
        code = ("calc(input){整数 n=input,s=-19;浮数 a=2.0,b=0.5;"
                "循环(整数 i=0;i<n;i++){s+=i&31;};"
                "循环(整数 j=0;j<n;j++){a-=0.25;b-=1.0;};输出(i,j,s,a,b);}")
        counts = [-3, 0, 1, 7, 8, 9, 16, 17, 31, 33, 1025, 65537]
        code += "开始(){" + "".join(f"calc({n});" for n in counts) + "}"
        expected = [f"{n} {n} {sum(i & 31 for i in range(n))-19} {2-n/4:.6f} {0.5-n:.6f}"
                    for n in (max(n, 0) for n in counts)]
        self.assertEqual(self.output(code), expected)

    def test_atm_assignment_type(self):
        for prefix in ("", "预处理.ATM(4)\n", "预处理.ATM+(c:4;g:20)\n"):
            for stmt in ("整数 x=0;x=1.5+0.5;", "浮数 f=0.5;整数 x=f+1;",
                         "整数 x=0;x=2147483647+1;"):
                with self.subTest(prefix=prefix, stmt=stmt):
                    self.build(prefix + "开始(){" + stmt + "设 y=2*5;输出(x,y);}", reject=True)

    def test_reject_incomplete_tokens(self):
        for code in ("输出(42); /* 未闭合", "输出(42); @", "输出(0x);", "输出(42); /*",
                     "输出(42); \x00输出(1);", "输出(42); $", "输出(1.0e+);", '输出(42); "',
                     "输出(42); /*\n", "输出(42); // \x00\n输出(1);"):
            with self.subTest(code=code):
                self.build(code, reject=True)

    def test_failed_compile_keeps_previous_exe(self):
        exe = self.build("输出(42);")
        before = exe.read_bytes()
        path = exe.with_suffix(".at")
        for source, message in (("输出(7); /*", "块注释未结束"),
                                ("开始(){整数 n=2;n%=0;}", "常量 0"),
                                ("预处理.ATM(4)\n开始(){整数 a=0;a=1.5+2;设 b=2*5;}", "类型不匹配")):
            with self.subTest(source=source):
                path.write_text(source, encoding="utf-8")
                proc = subprocess.run([CC, "-exe", path, "-pro"], cwd=self.work,
                                      capture_output=True, timeout=40)
                self.assertEqual(proc.returncode, 1)
                self.assertIn(message, proc.stderr.decode("utf-8", "replace"))
                self.assertEqual(exe.read_bytes(), before)
        self.assertEqual(subprocess.check_output([exe], cwd=self.work, timeout=10).splitlines(), [b"42"])

    def test_source_bytes(self):
        for invalid in (b"\xff", b"\xc0\x80", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xe8\xaa"):
            with self.subTest(invalid=invalid):
                self.build("输出(1);//".encode() + invalid, reject=True)
        (self.work / "included.at").write_bytes(b"// abc\r\n\x00")
        self.build('导入.文件("./included.at");\n输出(1);', reject=True)

    def test_include_stack(self):
        (self.work / "leaf.at").write_text("输出(21);", encoding="utf-8")
        (self.work / "second.at").write_text('导入.文件("leaf.at");', encoding="utf-8")
        self.assertEqual(self.output('导入.文件("leaf.at");\n导入.文件("second.at");'), ["21", "21"])
        (self.work / "leaf.at").write_text('导入.文件("second.at");', encoding="utf-8")
        self.build('导入.文件("second.at");', reject=True)

    def test_include_ranges(self):
        (self.work / "lines.at").write_text("输出(10);\n输出(20);\n输出(30);", encoding="utf-8")
        self.assertEqual(self.output('引用.文件("lines.at"[2~2]);'), ["20"])
        for bounds in ("[1]", "[1~]", "[3~2]", "[1~2", "[111111111111111111111~2]"):
            with self.subTest(bounds=bounds):
                self.build(f'引用.文件("lines.at"{bounds});', reject=True)

    def test_valid_tokens(self):
        code = '\ufeff\ufeff输出（“@$”，0X2a，1.0e+1）； // @\n/* $ */'
        self.assertEqual(self.output(code), ["@$ 42 10.000000"])

    def test_hex_width(self):
        self.assertEqual(self.output("输出(0x00000000000000002A,0x7fffffffffffffff);"),
                         ["42 9223372036854775807"])
        for value in ("0x10000000000000001", "-0x8000000000000000", "0xfffffffffffffffff",
                      "9223372036854775808", "-9223372036854775808"):
            with self.subTest(value=value):
                self.build(f"开始(){{整数 x={value};输出(x);}}", reject=True)

    def test_bigint_sign(self):
        code = ("开始(){设 x=1234567890123456789012345;"
                "输出(-x,-(-x),-(2**80));"
                "输出(大数从整数(0-9223372036854775807-1));}")
        for flags in ((), ("-pro",)):
            with self.subTest(flags=flags):
                self.assertEqual(self.output(code, *flags),
                                 ["-1234567890123456789012345 1234567890123456789012345 -1208925819614629174706176",
                                  "-9223372036854775808"])

    def test_min_literal(self):
        code = ("minimum(){返回 -9223372036854775808;}"
                "开始(){设 v=minimum();输出(v,v%(-1));"
                "尝试{输出(-v);}捕获(e){输出(42);};}")
        self.assertEqual(self.output(code), ["-9223372036854775808 0", "42"])

    def test_asm_literals(self):
        asm = self.work / "bounds.asm"
        for index, value in enumerate(("-9223372036854775808", "0x8000000000000000", "0x10000000000000000")):
            with self.subTest(value=value):
                obj = self.work / f"bounds{index}.obj"
                asm.write_text(f"section .text\nglobal get\nget:\nmov rax, {value}\nret\n", encoding="ascii")
                p = subprocess.run([CC, "-obj", asm, f"-out={obj}"], cwd=self.work,
                                   capture_output=True, timeout=20)
                if index < 2:
                    self.assertEqual(p.returncode, 0, p.stderr.decode("utf8", "replace"))
                    self.assertIn(bytes.fromhex("48 b8 00 00 00 00 00 00 00 80 c3"), obj.read_bytes())
                else:
                    self.assertEqual(p.returncode, 1)
                    self.assertFalse(obj.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", type=Path, default=CC)
    opts, remaining = parser.parse_known_args()
    CC = opts.cc.resolve(strict=True)
    (ROOT / "build").mkdir(exist_ok=True)
    unittest.main(argv=[__file__, *remaining], verbosity=2)
