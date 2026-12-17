# 本机门禁接口服务
import argparse
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from controller import Controller, millis
from drive import stop
from parameters import Reject, require
from protocol import MAX_BODY, ROLES, decode, encode, role
def read_keys(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    keys = {}
    for name in ROLES:
        path = root / (name + ".key")
        if not path.exists():
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii") as out:
                out.write(secrets.token_hex(32))
        key = path.read_text(encoding="ascii").strip()
        require(len(key) == 64 and key.isprintable(), "访问密钥格式错误")
        require(key not in keys.values(), "不同角色不得共用密钥")
        keys[name] = key
    return keys
class Endpoint(BaseHTTPRequestHandler):
    server_version = "DoorControl"
    sys_version = ""
    def log_message(self, *args):
        pass
    def setup(self):
        super().setup()
        self.connection.settimeout(5)
    def reply(self, status, payload):
        raw = encode(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)
    def read_body(self):
        require(self.headers.get_content_type() == "application/json", "请提交 JSON")
        lengths = self.headers.get_all("Content-Length", [])
        require("Transfer-Encoding" not in self.headers and len(lengths) == 1, "请求长度无效")
        require(lengths[0].isascii() and lengths[0].isdecimal(), "请求长度无效")
        size = int(lengths[0])
        require(0 < size <= MAX_BODY, "报文超出范围")
        raw = self.rfile.read(size)
        require(len(raw) == size, "报文不完整")
        return decode(raw)
    def dispatch(self, route):
        gate = self.server.gate
        received = millis()
        try:
            body = self.read_body()
            result = gate.execute(route, body)
            if route == "frame":
                result = gate.response(result, received)
            return 200, {"ok": True, "data": result}
        except (LookupError, ValueError, TypeError, OverflowError, RecursionError, OSError) as error:
            if route == "frame":
                gate.reject_frame()
            message = str(error) if isinstance(error, Reject) else "字段缺失、类型错误或输入超限"
            return 422, {"ok": False, "error": message, "data": stop("rejected")}
    def do_POST(self):
        route = self.path.removeprefix("/v1/")
        owner = role(route)
        if not owner or self.path != "/v1/" + route:
            return self.reply(404, {"ok": False, "error": "未知端口操作"})
        credentials = self.headers.get_all("Authorization", [])
        expected = ("Bearer " + self.server.keys[owner]).encode("ascii")
        if len(credentials) != 1 or not secrets.compare_digest(credentials[0].encode("utf-8"), expected):
            return self.reply(403, {"ok": False, "error": "访问凭据无效"})
        try:
            status, payload = self.dispatch(route)
        except Exception as error:
            self.server.gate.fail_safe()
            print("控制器已停机", type(error).__name__, file=sys.stderr, flush=True)
            status, payload = 500, {"ok": False, "error": "控制器故障", "data": stop("internal_fault")}
        try:
            self.reply(status, payload)
        except OSError:
            if route == "frame":
                self.server.gate.reject_frame()
class Service(ThreadingHTTPServer):
    daemon_threads = False
    def __init__(self, root, port):
        self.keys = read_keys(root)
        super().__init__(("127.0.0.1", port), Endpoint)
        try:
            self.gate = Controller(root / "access.sqlite3")
        except Exception:
            super().server_close()
            raise
        self.done = threading.Event()
        self.watcher = threading.Thread(target=self.watch, daemon=True)
        self.watcher.start()
    def watch(self):
        while not self.done.wait(0.02):
            try:
                self.gate.heartbeat()
            except Exception as error:
                self.gate.fail_safe()
                print("反馈监测中断", type(error).__name__, file=sys.stderr, flush=True)
                return
    def server_close(self):
        super().server_close()
        if not hasattr(self, "done") or self.done.is_set():
            return
        self.done.set()
        self.watcher.join()
        try:
            if self.gate.active:
                self.gate.execute("stop", {})
        finally:
            self.gate.db.close()
def main():
    parser = argparse.ArgumentParser(description="银行安全门门禁控制系统")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    os.umask(0o077)
    with Service(args.data, args.port) as server:
        print("门禁端口已就绪", server.server_address, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("门禁服务已停止", flush=True)
if __name__ == "__main__":
    main()
