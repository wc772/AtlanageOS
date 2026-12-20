from pathlib import Path
import subprocess,tarfile,hashlib
from tls_build import ROOT, SRC, FLAGS, library
from check_native import native

def link(work,cc,extra_root=None):
    work=work.resolve()
    lib=library()
    with tarfile.open(ROOT/'vendor/bearssl-0.6.tar.gz') as z:
        for m in z:
            if m.name.startswith('bearssl-0.6/inc/') and m.isfile():
                (work/Path(m.name).name).write_bytes(z.extractfile(m).read())
    roots=[]
    for name,digest in [('isrg1391.der','96bcec06264976f37460779acf28c5a7cfe8a3c0aae11a8ffcee05c0bddf08c6'),('isrg543.der','69729b8e15a86efc177a57afb7171dfc64add28c2fca8cf1507e34453ccb1470')]:
        data=(ROOT/'vendor'/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('root hash')
        roots.append(data)
    if extra_root is not None:roots.append(extra_root)
    with (work/'roots.h').open('w',encoding='ascii') as out:
        print('#define ROOT_COUNT',len(roots),file=out)
        for i,data in enumerate(roots):print('static const unsigned char root%d[]={'%i+','.join(map(str,data))+'};',file=out)
        print('static const unsigned char *roots[]={'+','.join('root%d'%i for i in range(len(roots)))+'};',file=out)
        print('static const unsigned root_lengths[]={'+','.join(str(len(d)) for d in roots)+'};',file=out)
    native('-target=x86_64-none','-c','-g',ROOT/'user/ashell.at','-out=ashell.obj',cwd=work,cc=cc)
    for src,obj in [(SRC/'client.c','tls.obj'),(ROOT/'toolchain/工具/at_native_memory.c','mem.obj')]:
        subprocess.run([*FLAGS,'-I.',src,'-o',obj],cwd=work,check=True)
    subprocess.run(['lld-link','/machine:x64','/nodefaultlib','/fixed:no','/dynamicbase','/timestamp:0','/opt:ref','/entry:ashell_main','/subsystem:native','/base:0x8000000000','/out:ashell.user','/map:ashell.user.map','/debug:full','/pdb:ashell.user.pdb','/pdbaltpath:ashell.user.pdb','ashell.obj','mem.obj','tls.obj',lib],cwd=work,check=True)
