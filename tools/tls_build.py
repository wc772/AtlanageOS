from pathlib import Path
import hashlib, subprocess, tarfile, tempfile, concurrent.futures
ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/'tools/tls'
FLAGS=['clang','--target=x86_64-pc-windows-msvc','-ffreestanding','-fno-builtin','-mno-red-zone','-mgeneral-regs-only','-mno-stack-arg-probe','-fno-stack-protector','-ffunction-sections','-fdata-sections','-Oz','-DBR_USE_WIN32_RAND=0','-DBR_USE_WIN32_TIME=0','-DBR_RDRAND=0','-DBR_AES_X86NI=0','-DBR_SSE2=0','-DBR_POWER8=0','-DBR_64=1','-DBR_USE_URANDOM=0','-DBR_USE_UNIX_TIME=0','-I',SRC,'-Iinc','-Isrc','-c']
def library():
    archive=ROOT/'vendor/bearssl-0.6.tar.gz'
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest!='6705bba1714961b41a728dfc5debbe348d2966c117649392f8c8139efc83ff14':raise ValueError('BearSSL digest')
    key=hashlib.sha256(Path(__file__).read_bytes()+(SRC/'string.h').read_bytes()+subprocess.check_output(['clang','--version'])).hexdigest()[:16]
    dest=ROOT/'build'/('bearssl-'+key+'.lib')
    if dest.exists():return dest
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        with tarfile.open(archive) as z:z.extractall(tmp,filter='data')
        base=Path(tmp)/'bearssl-0.6'
        def compile_one(f):
            if b'#define BR_ENABLE_INTRINSICS' in f.read_bytes():
                f.write_bytes(f.read_bytes().replace(b'#define BR_ENABLE_INTRINSICS   1',b'#define BR_ENABLE_INTRINSICS   0'))
            obj=f.stem+'.obj'
            r=subprocess.run([*FLAGS,f.relative_to(base),'-o',obj],cwd=base,capture_output=True)
            if r.returncode:print(r.stderr.decode(errors="replace")[:500],flush=True);return None
            return obj
        with concurrent.futures.ThreadPoolExecutor(6) as pool:objs=list(pool.map(compile_one,sorted((base/'src').rglob('*.c'))))
        assert None not in objs and len(set(objs))==len(objs)
        subprocess.run(['llvm-ar','rcs','bear.lib',*objs],cwd=base,check=True)
        (base/'bear.lib').replace(dest)
    return dest
if __name__=='__main__':print(library())
