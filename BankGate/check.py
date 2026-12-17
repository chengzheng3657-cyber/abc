# 本机端口与审计记录自检
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter_ns
from client import post
from parameters import percentile, require
from protocol import encode
from service import Service
@contextmanager
def opened(root):
    with Service(root, 0) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.03})
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()
def request(server, route, body, key):
    reply = post(server.server_port, route, body, server.keys[key])
    require(reply["ok"], f"{route} 调用失败")
    return reply["data"]
def check():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        with opened(root) as server:
            timings = []
            for _ in range(30):
                start = perf_counter_ns()
                result = request(server, "check", {}, "monitor")
                timings.append((perf_counter_ns() - start) / 1e6)
                require(result["sqlite"] == "ok", "数据库自检失败")
            require(not result["motor_requested"] and result["state"] == "configure", "初始状态异常")
            denied = post(server.server_port, "status", {}, server.keys["device"])
            require(not denied["ok"], "权限隔离检查失败")
            command = request(server, "stop", {}, "device")
            require(command["motor"] == "stop" and command["volts"] == 0 and not command["supply_allowed"],
                    "停止指令异常")
            events = request(server, "events", {}, "monitor")["events"]
            require(len(events) == 1 and events[0]["data"]["reason"] == "operator_stop", "停机记录缺失")
            record = events[0]["id"]
            receipt = request(server, "ack", {"through": record}, "monitor")
            repeated = request(server, "ack", {"through": record}, "monitor")
            require(receipt == repeated and receipt["through"] == record, "重复回执异常")
        with opened(root) as server:
            require(not request(server, "events", {}, "monitor")["events"], "记录回执未保留")
            restored = request(server, "events", {"after": 0}, "monitor")["events"]
            require(restored == events, "记录恢复失败")
        return {
            "scope": "localhost", "at_utc": datetime.now(timezone.utc).isoformat(),
            "requests": len(timings), "mean_ms": round(fmean(timings), 3),
            "p95_ms": round(percentile(timings, 0.95), 3), "sqlite": result["sqlite"],
            "role_isolation": not denied["ok"], "state": result["state"], "stop_command": command,
            "event_id": record, "ack_idempotent": receipt == repeated, "readback_after_restart": restored == events
        }
if __name__ == "__main__":
    print(encode(check()))
