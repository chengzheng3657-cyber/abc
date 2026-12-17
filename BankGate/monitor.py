# 本机门禁监控台
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter_ns
from client import post
from protocol import decode, encode
BIND = ("127.0.0.1", 8766)
ORIGIN = "http://%s:%s" % BIND
CONTROL_PORT = 8765
PAGE = Path(__file__).with_name("monitor.html").read_bytes()
KEY = Path("data/monitor.key")
class Monitor(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def setup(self):
        super().setup()
        self.connection.settimeout(5)
    def send(self, status, payload):
        page = isinstance(payload, bytes)
        raw = payload if page else encode(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if page else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if page:
            nonce = self.nonce
            self.send_header("Content-Security-Policy", f"default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(raw)
    def local(self):
        return self.headers.get_all("Host") == [ORIGIN[7:]]
    def do_GET(self):
        if not self.local() or self.path != "/":
            return self.send(404, {"error": "页面不存在"})
        self.nonce = secrets.token_urlsafe(18)
        self.send(200, PAGE.replace(b"__NONCE__", self.nonce.encode("ascii")))
    def do_POST(self):
        if not self.local() or self.headers.get_all("Origin") != [ORIGIN] or self.headers.get("X-BankGate") != "monitor":
            return self.send(403, {"error": "请从本机监控台发起请求"})
        route = self.path.removeprefix("/api/")
        if route not in ("check", "events", "ack") or self.path != "/api/" + route:
            return self.send(404, {"error": "未知监控接口"})
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not lengths[0].isdecimal():
                raise ValueError
            size = int(lengths[0])
            if not 0 < size <= 256 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = decode(self.rfile.read(size))
            fields = {"check": set(), "events": {"after", "limit"}, "ack": {"through"}}
            if body.keys() - fields[route] or (route == "ack" and "through" not in body):
                raise ValueError
        except ValueError:
            return self.send(400, {"error": "请求格式无效"})
        try:
            token = KEY.read_text(encoding="ascii").strip()
            start = perf_counter_ns()
            reply = post(CONTROL_PORT, route, body, token)
            elapsed = (perf_counter_ns() - start) / 1e6
        except (OSError, ValueError):
            return self.send(503, {"error": "控制服务未连接"})
        self.send(200 if reply["ok"] else 422, {"reply": reply, "elapsed_ms": round(elapsed, 3)})
if __name__ == "__main__":
    with ThreadingHTTPServer(BIND, Monitor) as server:
        print("门禁监控台已就绪", ORIGIN, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("门禁监控台已停止", flush=True)
