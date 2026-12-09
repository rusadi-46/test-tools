"""Proxy HTTP forward sangat sederhana (hanya http://, tanpa CONNECT) untuk menguji mode proxy.

  python -m demo.mini_proxy 8888
Menambahkan header 'Via: mini-proxy' agar server tujuan tahu request lewat proxy.
"""
import http.client
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HOP = {"proxy-connection", "connection", "keep-alive", "transfer-encoding", "te", "upgrade", "proxy-authorization"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _forward(self):
        u = urlsplit(self.path)
        if not u.hostname:
            self.send_error(400, "butuh absolute-URI")
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP | {"host"}}
        headers["Via"] = "1.1 mini-proxy"
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=30)
        try:
            conn.request(self.command, (u.path or "/") + (f"?{u.query}" if u.query else ""), body, headers)
            r = conn.getresponse()
            data = r.read()
        except OSError as exc:
            self.send_error(502, str(exc))
            return
        finally:
            conn.close()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in HOP | {"content-length"}:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _forward

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8888
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
