"""在回环地址提供一次性 DNS 和 HTTP 应答，仅用于 QEMU 用户网络验收。"""
from contextlib import contextmanager
from socketserver import UDPServer, BaseRequestHandler
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import secrets
import struct


@contextmanager
def services(package):
    marker = secrets.token_hex(5)
    received = []

    class Resolver(BaseRequestHandler):
        def handle(self):
            data, sock = self.request
            if data[12:] == b"\x03aos\x04test\0\0\1\0\1":
                received.append("dns")
                answer = data[:2] + struct.pack("!HHHHH", 0x8180, 1, 1, 0, 0) + data[12:]
                answer += struct.pack("!HHHIH4B", 0xc00c, 1, 1, 60, 4, 192, 0, 2, 73)
                sock.sendto(answer, self.client_address)

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"10.0.2.2:{site.server_port}":
                self.send_error(400)
                return
            received.append(self.path)
            if self.path == "/next":
                body = f"Next visit {received.count('/next')}".encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/test":
                self.send_response(302)
                self.send_header("Location", "/page")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == "/broken":
                self.send_response(200)
                self.send_header("Content-Length", "200")
                self.end_headers()
                self.wfile.write(b"short")
                return
            if self.path not in ("/page", "/demo.aop"):
                self.send_error(404)
                return
            self.protocol_version = "HTTP/1.1"
            self.send_response(200)
            if self.path == "/page":
                self.send_header("Content-Type", "text/html; charset=utf-8")
                body = (b"<body><!--"+b"x"*2500+b"--><script>ignored</script><h1>AOS "+
                        marker.encode()+b" &amp; OK</h1><a href='//other'>Ignored</a>"
                        b"<a title='href=/broken' HREF = '/next'>Continue</a></body>")
            else:
                body = package
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            for i in range(0, len(body), 237):
                chunk = body[i:i+237]
                self.wfile.write(f"{len(chunk):X};part=1\r\n".encode()+chunk+b"\r\n")
            self.wfile.write(b"0\r\nX-End: ok\r\n\r\n")

    with UDPServer(("127.0.0.1", 0), Resolver) as dns, HTTPServer(("127.0.0.1", 0), Site) as site:
        threads = [Thread(target=s.serve_forever, daemon=True) for s in (dns, site)]
        for thread in threads:
            thread.start()
        try:
            yield ("net", f"dns aos.test 10.0.2.2 {dns.server_address[1]}",
                   f"fetch 10.0.2.2 /broken {site.server_port} broken.aop",
                   f"fetch 10.0.2.2 /demo.aop {site.server_port} demo.aop",
                   "install demo.aop", "run demo.user",
                   f"browse 10.0.2.2 /test {site.server_port}"), marker
            if received != ["dns", "/broken", "/demo.aop", "/test", "/page", "/test", "/page",
                            "/next", "/test", "/page", "/next", "/next"]:
                raise RuntimeError(f"服务端收到的请求不完整：{received}")
        finally:
            dns.shutdown()
            site.shutdown()
            for thread in threads:
                thread.join(2)
