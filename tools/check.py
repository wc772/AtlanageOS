"""Check the copied host toolchain without installing it or building an OS."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = ROOT / "toolchain"


def verify_snapshot():
    manifest = json.loads((ROOT / "SHA256.json").read_text(encoding="utf-8"))
    failures = []
    for name, expected in manifest.items():
        path = ROOT / name
        if not path.is_file():
            failures.append(f"Missing: {name}")
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                failures.append(f"SHA-256 mismatch: {name}")
    if failures:
        raise SystemExit("\n".join(failures))
    print(f"SHA-256 OK: {len(manifest)} files")

    # Resolve references from the snapshot, not the current working directory.
    sys.path.insert(0, str(TOOLCHAIN))
    import atcli_discover

    discovered = set()
    for entry in ("self-hosted/atlv1.at", "self-hosted/atl_rt.at"):
        graph = atcli_discover.discover(entry)
        outside = [name for name in graph["inputs"] if f"toolchain/{name}" not in manifest]
        if graph["missing"] or outside:
            raise SystemExit(f"{entry}: missing={graph['missing']}, unpinned={outside}")
        discovered.update(f"toolchain/{name}" for name in graph["inputs"])
        print(f"Dependencies OK: {entry} ({len(graph['inputs'])} files)")
    undiscovered = {name for name in manifest if name.startswith("toolchain/self-hosted/")} - discovered
    if undiscovered:
        raise SystemExit(f"Unresolved self-hosted inputs: {sorted(undiscovered)}")


def smoke(work):
    cc = TOOLCHAIN / "AT-V2.exe"

    def run(*args):
        return subprocess.run(args, cwd=work, check=True, stdout=subprocess.PIPE, timeout=30).stdout

    for source in ("smoke.at", "dep_chain_leaf_v1.at", "static_numeric.at", "atm_static.at"):
        shutil.copyfile(ROOT / "tests" / source, work / source)
    run(cc, "-exe", "smoke.at", "-out=direct.exe")
    (work / "smoke.asm").write_bytes(run(cc, "smoke.at"))
    run(cc, "-obj", "smoke.asm", "-out=smoke.obj")
    run(cc, "-link", "smoke.obj", "-out=staged.exe")
    for name in ("direct.exe", "staged.exe"):
        if run(work / name).splitlines() != [b"42"]:
            raise SystemExit(f"Unexpected output from {name}")
    print("Host smoke OK: direct=42, staged=42")

    run(cc, "-c", "dep_chain_leaf_v1.at", "-out=leaf.obj")
    for name in ("leaf.obj", "smoke.obj"):
        machine, sections = struct.unpack_from("<HH", (work / name).read_bytes())
        if machine != 0x8664 or not sections:
            raise SystemExit(f"Expected AMD64 COFF: {name}")
    metadata = (work / "leaf.obj.atmeta").read_text(encoding="utf-8").splitlines()
    if metadata[:2] != ["ATMODULE|1", "MODULE|叶子"]:
        raise SystemExit("Unexpected module metadata")
    print("Host module OK: AMD64 COFF + .atmeta")

    asm = run(cc, "static_numeric.at")
    if b"paddq " not in asm or b"addpd " not in asm:
        raise SystemExit("Missing integer or double SIMD instructions")
    run(cc, "-exe", "static_numeric.at", "-out=static_numeric.exe")
    actual = run(work / "static_numeric.exe").decode("utf-8").splitlines()
    if actual != ["7476 250.250000 501.500000 1001 1001", "越界后保留原值: 2147483647"]:
        raise SystemExit(f"Unexpected static numeric output: {actual}")
    print("Static numeric OK: SSE2 integer + double, checked overflow")

    run(cc, "-exe", "atm_static.at", "-out=atm_static.exe")
    rows = run(work / "atm_static.exe").decode("utf-8").splitlines()
    expected = ["6 -24570 8193 0", "3 -24573 8193 0"]
    backends = []
    for line, values in zip(rows, expected, strict=True):
        backend, _, result = line.partition(" ")
        if backend not in ("CPU", "GPU", "CPU+GPU") or result != values:
            raise SystemExit(f"Unexpected ATM+ output: {rows}")
        backends.append(backend)
    print(f"ATM+ OK: broadcast={backends[0]}, addition={backends[1]}, 8193 elements each")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify-only", action="store_true", help="skip native compilation and execution")
    verify_only = cli.parse_args().verify_only
    verify_snapshot()
    if not verify_only:
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build, prefix="smoke-") as temp:
            smoke(Path(temp))
