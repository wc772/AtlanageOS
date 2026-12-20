"""仅用回环服务器和一次性密钥测试签名软件源、来宾安装以及关机升级。"""
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
import json
from pathlib import Path
import tempfile
import threading

import channel
import data_volume
import release
import sdk
import window_check


def verify(work, path, args, machine, capture, read_frame):
    root, web = path/"target", path/"repository"
    old, new = path/"old.aos", path/"current.aos"
    app = path/"online.aop"
    original = (work/"sample.user").read_bytes()
    app.write_bytes(sdk.pack_app("online", original))
    release.package(work, old, "0.10.2")
    release.package(work, new, release.VERSION)
    seed = data_volume.seed(data_volume.blank(), {b"note": (b"before upgrade", 4, 1)})
    disk = release.switch(root, old, "virtio", seed)
    with tempfile.TemporaryDirectory(dir=path) as temp:
        key, trust = channel.create_keypair(Path(temp)/"key")
        channel.publish(web, key, [new, app])
        handler = partial(SimpleHTTPRequestHandler, directory=str(web))
        with HTTPServer(("127.0.0.1", 0), handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                before = (root/"current.json").read_bytes()
                for filename in ("index.sig", "index.json", new.name, app.name):
                    file = web/filename
                    good = file.read_bytes()
                    file.write_bytes(bytes([good[0]^1])+good[1:])
                    try:
                        if filename == app.name:
                            channel.download(url, trust, Path(temp), filename)
                        else:
                            release.online_update(root, url, trust)
                    except ValueError:
                        pass
                    else:
                        raise RuntimeError(f"未拒绝损坏的 {filename}")
                    finally:
                        file.write_bytes(good)
                    if before != (root/"current.json").read_bytes() or (root/"B.img").exists():
                        raise RuntimeError("验证失败后安装槽发生改变")
                command = machine(args, path, "channel", disk)
                command += channel.prepare(url, trust, path/"target")
                for i, arg in enumerate(command):
                    if arg.startswith("name=opt/aos/app/"):
                        command[i] = arg.replace("file=", "file=target/")
                log = path/"boot.json"
                log.write_text(json.dumps({**json.loads(log.read_text()), "command": command}, indent=2))
                text = capture(path, command, args.timeout, True)
                if not release.update_requested(text.splitlines()):
                    raise RuntimeError(f"来宾未请求更新：{text[-650:]}")
                width, _, pixels = read_frame(path/"store.ppm")
                window_check.text_position(pixels, width, "Hello from PID 6")
                image, _, version = release.online_update(root, url, trust)
                start = release.DATA_START*512
                data = image.read_bytes()[start:start+data_volume.SIZE]
                if (version != release.VERSION or image.name != "B.img" or data_volume.entries(data) != {
                        b"note": (b"before upgrade", 4, 1), b"online.user": (original, 22, 1)}):
                    raise RuntimeError("升级后的版本、应用或数据异常")
                release.switch(root)
                previous, _, version = release.active_image(root)
                restored = previous.read_bytes()[start:start+data_volume.SIZE]
                if (version != "0.10.2" or data_volume.entries(data) != data_volume.entries(restored) or
                        data_volume.ENTRY.unpack_from(data_volume.current(restored)[2], 592)[2] > 1):
                    raise RuntimeError("降级没有转换目录或保留文件")
            finally:
                server.shutdown()
                thread.join(2)
    print("channel: signed app + guest update + tamper rejection OK", flush=True)
