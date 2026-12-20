"""签名软件源。Ed25519 操作交给 OpenSSL 3；信任的公钥只从本机指定路径读取。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

import data_volume


MAX_PACKAGE = 16 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,62}\.(?:aop|aos)")


def openssl(*args):
    binary = shutil.which("openssl")
    if not binary:
        git = shutil.which("git")
        if git:
            binary = Path(git).parents[1]/"mingw64/bin/openssl.exe"
    if not binary or not Path(binary).is_file():
        raise RuntimeError("签名和验签需要 OpenSSL 3（也可用 Git for Windows 自带版本）")
    result = subprocess.run([binary, *args], capture_output=True, timeout=20, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"OpenSSL {args[0]} 未通过，请核对签名、文件及密钥")
    return result.stdout


def create_keypair(directory):
    directory.mkdir(mode=0o700)
    private, public = directory/"sign.pem", directory/"trust.pem"
    openssl("genpkey", "-algorithm", "Ed25519", "-out", private)
    openssl("pkey", "-in", private, "-pubout", "-out", public)
    return private, public


def describe(name, data):
    if (not NAME.fullmatch(name) or not data or
            len(data) > (data_volume.LIMIT if name.endswith(".aop") else MAX_PACKAGE)):
        raise ValueError("非法软件包名称或容量")
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def publish(output, key, packages):
    files = {}
    output.mkdir(parents=True)
    for path in packages:
        content = path.read_bytes()
        files[path.name] = describe(path.name, content)
        with (output/path.name).open("xb") as dest:
            dest.write(content)
    if not files or sum(n.endswith(".aos") for n in files) > 1:
        raise ValueError("每个软件源可有一个系统包和多个应用包")
    index = output/"index.json"
    index.write_text(json.dumps({"aos": 1, "files": files}, sort_keys=True), encoding="ascii")
    openssl("pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", index, "-out", output/"index.sig")


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_url(base, name, bound):
    origin = urlsplit(base)
    if (not origin.hostname or origin.query or origin.fragment or origin.username is not None or
            (origin.scheme != "https" and not (
                origin.scheme == "http" and origin.hostname in ("127.0.0.1", "::1")))):
        raise ValueError("软件源需要 HTTPS；仅回环地址允许 HTTP")
    with build_opener(Direct()).open(base.rstrip("/")+"/"+name, timeout=20) as source:
        data = source.read(bound+1)
        if source.status != 200 or len(data) > bound:
            raise ValueError("软件源响应状态或长度错误")
        return data


def catalog(base, trust, destination):
    encoded = openssl("pkey", "-pubin", "-in", trust, "-outform", "DER")
    if len(encoded) != 44 or not encoded.startswith(bytes.fromhex("302a300506032b6570032100")):
        raise ValueError("软件源要求 Ed25519 公钥")
    with tempfile.TemporaryDirectory(dir=destination) as temp:
        folder = Path(temp)
        raw = read_url(base, "index.json", 65536)
        index, signature = folder/"index.json", folder/"index.sig"
        index.write_bytes(raw)
        signature.write_bytes(read_url(base, "index.sig", 64))
        openssl("pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", trust,
                "-in", index, "-sigfile", signature)
        manifest = json.loads(raw)
        if manifest.get("aos") != 1 or not isinstance(manifest.get("files"), dict):
            raise ValueError("不支持的签名目录")
        return manifest["files"]


def download(base, trust, destination, name=None, files=None):
    if files is None:
        files = catalog(base, trust, destination)
    if name is None:
        systems = [item for item in files if item.endswith(".aos")]
        if len(systems) != 1:
            raise ValueError("软件源中没有唯一的系统包")
        name = systems[0]
    if name not in files or not NAME.fullmatch(name):
        raise ValueError("软件源未收录此包")
    with tempfile.TemporaryDirectory(dir=destination) as temp:
        folder = Path(temp)
        data = read_url(base, name, data_volume.LIMIT if name.endswith(".aop") else MAX_PACKAGE)
        if describe(name, data) != files[name]:
            raise ValueError("下载文件与签名目录不符")
        stage = folder/"verified"
        stage.write_bytes(data)
        os.link(stage, destination/name)
        return destination/name


def prepare(base, trust, work):
    files = catalog(base, trust, work)
    args = []
    if any(n.endswith(".aos") for n in files):
        args += ["-fw_cfg", "name=opt/aos/update,string=1"]
    apps = [n for n in files if n.endswith(".aop")]
    if len(apps) > 64:
        raise ValueError("软件源超过 64 个应用")
    for name in apps:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,18}\.aop", name):
            raise ValueError("软件源应用名不符合 SDK 规范")
        path = download(base, trust, work, name, files)
        if path.read_bytes()[16:40].split(b"\0", 1)[0] != (path.stem+".user").encode():
            raise ValueError("软件源应用与包名不匹配")
        args += ["-fw_cfg", f"name=opt/aos/app/{name},file={name}"]
    return args


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    keygen = actions.add_parser("keygen")
    keygen.add_argument("directory", type=Path)
    sign = actions.add_parser("publish")
    sign.add_argument("output", type=Path)
    sign.add_argument("private", type=Path)
    sign.add_argument("packages", type=Path, nargs="+")
    get = actions.add_parser("get")
    get.add_argument("url")
    get.add_argument("trust", type=Path)
    get.add_argument("destination", type=Path)
    get.add_argument("name")
    args = parser.parse_args()
    if args.action == "keygen":
        print(create_keypair(args.directory)[1])
    elif args.action == "publish":
        publish(args.output, args.private, args.packages)
        print(args.output)
    else:
        print(download(args.url, args.trust, args.destination, args.name))
