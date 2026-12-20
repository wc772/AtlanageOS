"""为新数据盘配置登录账户。只创建新文件；密码不经命令行或配置文件。"""
import argparse
import getpass
import hashlib
from pathlib import Path
import re
import secrets
import struct

import data_volume as vol


def provision(raw, users, rounds=600_000):
    if not 1 <= len(users) <= 4 or len({name for name, _ in users}) != len(users):
        raise ValueError("需要 1 至 4 个不同名称的账户")
    _, _, meta = vol.current(raw)
    if any(meta[160:512]):
        raise ValueError("数据盘已有账户")
    for i, (name, password) in enumerate(users):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,23}", name) or not re.fullmatch(r"[ -~]{12,64}", password):
            raise ValueError("用户名限 1..23 个字母、数字、- 或 _，密码需 12..64 个可打印 ASCII 字符")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("ascii"), salt, rounds)
        struct.pack_into("<24s16s32sI12x", meta, 160+88*i, name.encode(), salt, digest, rounds)
    vol.seal(meta)
    image = bytearray(raw)
    image[:vol.META] = image[vol.META:2*vol.META] = meta
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("names", nargs="+")
    args = parser.parse_args()
    accounts = []
    for account in args.names:
        password = getpass.getpass(f"{account} 密码：")
        if getpass.getpass("请再次输入：") != password:
            raise SystemExit("两次输入不一致")
        accounts.append((account, password))
    result = provision(vol.blank(), accounts)
    with args.output.open("xb") as target:
        target.write(result)
