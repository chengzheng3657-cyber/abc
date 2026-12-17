# 采集许可调度
import secrets
from parameters import require
class Scheduler:
    def __init__(self):
        self.stopped_since = None
        self.previous = None
        self.clear()
    def clear(self):
        self.request = None
        self.stable_since = None
        self.ticket = None
        self.expires = 0
    def contact(self, action, now, config):
        require(action in ("open", "close"), "操作类型错误")
        require(self.request is None or now >= self.expires, "已有待处理请求")
        self.clear()
        self.request = action
        self.expires = now + config["travel_ms"] + config["capture_ms"] + config["lock_ms"]
    def step(self, frame, now, busy, profile, config):
        prior = self.previous
        self.previous = (now, frame["angle"])
        if self.request and now >= self.expires:
            self.clear()
            return "expired"
        if busy or frame["running"]:
            self.stopped_since = self.stable_since = self.ticket = None
            return "deferred" if self.request else "idle"
        if self.stopped_since is None:
            self.stopped_since = now
        if self.request is None:
            return "idle"
        if prior is None or now - self.stopped_since < profile["quiet_ms"]:
            return "quiet"
        interval = now - prior[0]
        if interval <= 0 or abs(frame["angle"] - prior[1]) * 1000 / interval >= profile["speed"]:
            self.stable_since = self.ticket = None
            return "vibration"
        if self.stable_since is None:
            self.stable_since = now
        if now - self.stable_since < profile["confirm_ms"]:
            return "confirming"
        if self.ticket is None:
            self.ticket = secrets.token_urlsafe(24)
            self.expires = min(self.expires, now + config["capture_ms"])
        return "capture"
    def take(self, token, now):
        valid = (self.ticket and now < self.expires and isinstance(token, str)
                 and token.isascii() and secrets.compare_digest(token, self.ticket))
        require(valid, "采集凭证缺失或失效")
        action = self.request
        self.clear()
        return action
