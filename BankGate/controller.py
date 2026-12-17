# 银行安全门门禁控制系统
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
import quality
from calibration import analyze
from capture import Scheduler
from devices import fault, limits, parse_frame
from drive import Drive, stop
from fingerprint import extract
from interlock import permitted
from journal import Journal
from matcher import identify
from parameters import Reject, identifier, integer, require, settings
from reference import Reference
def millis():
    return time.monotonic_ns() // 1000000
@dataclass(frozen=True)
class Authorization:
    user: str
    action: str
    expires_ms: int
class Controller:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = Journal(path)
        self.config = self.db.read("settings")
        self.limits = self.db.read("limits")
        self.ref = None
        self.active = self.pending = self.frame = self.last_contact = None
        self.scheduler = Scheduler()
        self.processing = self.broken = self.hold_open = False
        self.seq = self.epoch = 0
        self.received_ms = self.device_ms = 0
        self.failures = self.db.read("failures", 0)
        self.reason = "await_frame"
        self.state = None
        self.restore()
    def restore(self):
        with self.db.conn:
            if self.config:
                self.state = self.db.read("quality") or quality.initial(self.config)
                self.state["previous_ms"] = None
                self.state["declines"] = 0
                self.state["cutoff"] = self.config["match"]["base"]
                if not self.state["learning"]:
                    self.state["samples"] = []
            if self.config and self.limits:
                try:
                    saved = self.db.read("reference")
                    if saved is not None:
                        self.ref = Reference(self.config, saved)
                except (ValueError, TypeError, KeyError, IndexError, OverflowError):
                    self.db.event("alarm", reason="invalid_reference")
            interrupted = self.db.read("motion")
            if interrupted:
                self.db.event("alarm", reason="interrupted_motion", operation=interrupted)
                self.db.save("motion", None)
    def needed(self):
        if self.broken:
            return "internal_fault"
        if not self.config:
            return "configure"
        if not self.limits:
            return "limits"
        if not self.ref:
            return "learn"
        if not self.db.count():
            return "enroll"
        return self.reason or "ready"
    def status(self):
        learning = bool(self.state and self.state["learning"])
        return {
            "state": self.needed(), "users": self.db.count(), "seq": self.seq,
            "configured": bool(self.config), "limits_ready": bool(self.limits), "reference_ready": bool(self.ref),
            "stage": self.active.stage if self.active else "idle",
            "motor_requested": bool(self.active and self.active.motor_requested),
            "capture_pending": bool(self.scheduler.request), "authorization_pending": bool(self.pending),
            "failure_count": self.failures, "health": self.state["health"] if self.state else None,
            "clean_ready": bool(self.state and self.state["clean"] and not learning),
            "clean_learning": learning, "clean_remaining": self.clean_remaining(),
            "fault": self.reason, "alarm": self.broken or self.reason not in ("", "await_frame")
        }
    def clean_remaining(self):
        if self.state and self.state["learning"]:
            return self.config["clean_count"] - len(self.state["samples"])
        return 0
    def ensure_idle(self):
        require(not self.active and not self.pending and not self.processing, "控制器正在执行任务")
        require(not self.frame or not self.frame["running"], "门体正在运行")
    def invalidate(self):
        self.scheduler = Scheduler()
        self.pending = None
        self.epoch += 1
    def end(self, result):
        task = self.active
        duration = self.device_ms - task.issued
        if result == "frame_timeout":
            duration += max(0, millis() - self.received_ms)
        record = self.db.event(
            "access", user=task.uid, action=task.action, fire=task.fire, start_angle=task.origin,
            end_angle=self.frame["angle"], duration_ms=duration, result=result,
            health=self.state["health"], condition=self.state["kind"],
            idle_ms=millis() - self.last_contact if self.last_contact is not None else None
        )
        self.db.save("motion", None)
        self.hold_open = result == "success" and task.action == "open" and not self.frame["locked"]
        self.active = None
        if result == "success" and task.samples:
            self.ref.update(task.samples, self.state["offsets"])
            self.db.save("reference", self.ref.export())
        return record
    def trip(self, reason):
        output = stop(reason)
        if self.active:
            output.update(result=reason, event_id=self.end(reason))
        if reason != self.reason:
            self.db.event("alarm", reason=reason)
        self.reason = reason
        self.hold_open = False
        self.invalidate()
        return output
    def expire(self):
        if not self.frame or not self.config:
            return
        if millis() - self.received_ms >= self.config["timeout_ms"]:
            self.trip("frame_timeout")
            self.frame = None
    def heartbeat(self):
        with self.lock, self.db.conn:
            if not self.broken:
                self.expire()
    @contextmanager
    def background_job(self):
        with self.lock, self.db.conn:
            self.expire()
            self.ensure_idle()
            require(not self.broken, "控制器处于故障状态")
            self.processing = True
            epoch = self.epoch
        try:
            yield epoch
        finally:
            with self.lock:
                self.processing = False
    def recheck(self, epoch):
        self.expire()
        require(not self.broken and self.epoch == epoch, "处理期间设备状态改变，请重试")
    def learn(self, body):
        with self.background_job() as epoch:
            with self.lock:
                self.check_learning_conditions()
                reference = Reference(self.config)
            profile = reference.learn(body)
            with self.lock, self.db.conn:
                self.recheck(epoch)
                self.check_learning_conditions()
                self.db.save("reference", reference.export())
                self.ref = reference
                self.state = quality.initial(self.config)
                self.db.save("quality", self.state)
                self.invalidate()
                self.db.event("maintenance", operation="learn", detail=profile)
                return {"profile": profile, "next": "enroll" if not self.db.count() else "ready"}
    def check_learning_conditions(self):
        require(self.limits and self.frame and not self.reason, "请先提交通过自检的设备帧及限位数据")
        require(not self.frame["locked"] and not self.frame["running"], "基准学习需要停机并解锁")
        require(min(self.frame["ir"]) > self.config["min_clear_ir"], "红外光路未达到净空要求")
    def setup(self, route, body):
        self.ensure_idle()
        if route == "configure":
            config = settings(body)
            self.db.save("settings", config)
            self.config = config
            self.limits = None
            reply = {"next": "limits", "matching": config["match"]}
        elif route == "limits":
            require(self.config, "尚未完成配置")
            self.limits = limits(body, self.config)
            reply = {"next": "learn", "bounds": self.limits}
        elif route == "clean_begin":
            require(self.ref and self.db.count(), "需要完成基准学习和人员登记")
            require(body["confirmed"] is True, "需现场确认传感器洁净")
            self.state.update(learning=True, samples=[], cutoff=self.config["match"]["base"])
            reply = {"required": self.config["clean_count"], "mode": "clean"}
        else:
            raise Reject("未知管理操作")
        if route in ("configure", "limits"):
            self.hold_open = False
            self.reason = "await_frame"
            self.frame = self.ref = None
            self.state = quality.initial(self.config)
            self.db.save("limits", self.limits)
            self.db.save("reference", None)
        self.db.save("quality", self.state)
        self.invalidate()
        self.db.event("maintenance", operation=route, detail=reply)
        return reply
    def revoke(self, body):
        uid = identifier(body["user"])
        self.db.revoke(uid)
        if self.active and self.active.uid == uid:
            self.trip("permission_revoked")
        elif self.processing or (self.pending and self.pending.user == uid):
            self.invalidate()
        self.db.event("maintenance", operation="revoke", user=uid)
        return {"revoked": uid}
    def authorize(self, frame, received):
        grant, self.pending = self.pending, None
        reason = permitted(self.db.level(grant.user), grant.action, frame, self.limits)
        if received >= grant.expires_ms:
            reason = "authorization_expired"
        if reason:
            self.db.event("denied", user=grant.user, action=grant.action, reason=reason)
            return stop(reason)
        self.hold_open = False
        self.active = Drive(grant.user, grant.action, frame, self.device_ms, self.ref, self.state)
        self.db.save("motion", {"user": grant.user, "action": grant.action, "seq": self.seq})
    def step(self, frame, received):
        self.frame = frame
        self.received_ms = received
        self.seq = frame["seq"]
        self.device_ms = frame["sample_time_ms"]
        reason = fault(frame, self.config, self.limits)
        if reason:
            return self.trip(reason)
        if not self.active and frame["running"]:
            return self.trip("unexpected_motion")
        self.reason = ""
        if not self.ref:
            return stop("learning_required")
        if self.pending:
            refusal = self.authorize(frame, received)
            if refusal:
                return refusal
        if self.active:
            output = self.active.step(frame, self.device_ms, self.limits)
            result = self.active.result
            if result and result != "success":
                return self.trip(result)
            if result:
                output.update(result=result, event_id=self.end(result))
        else:
            output = stop("idle", "idle")
            self.hold_open = self.hold_open and frame["upper"] and not frame["locked"]
            output["supply_allowed"] = self.hold_open
        stage = self.scheduler.step(frame, self.device_ms, bool(self.active), self.ref.profile, self.config)
        output["acquisition"] = stage
        if stage == "capture":
            output["ticket"] = self.scheduler.ticket
        return output
    def feedback(self, body):
        if not self.config or not self.limits:
            return {**stop(self.needed()), "seq": self.seq, "alarm": True, "valid_for_ms": 0}
        try:
            frame = parse_frame(body, self.config, self.seq)
            if self.frame:
                elapsed = frame["sample_time_ms"] - self.device_ms
                require(0 < elapsed <= self.config["timeout_ms"], "采样时间不连续")
        except (LookupError, TypeError, Reject):
            return {**self.trip("invalid_frame"), "valid_for_ms": 0, "seq": self.seq, "alarm": True}
        output = self.step(frame, millis())
        return {**output, "seq": self.seq, "valid_for_ms": self.config["timeout_ms"], "alarm": bool(self.reason)}
    def reject_frame(self):
        with self.lock, self.db.conn:
            if not self.broken:
                self.trip("invalid_frame")
    def response(self, output, received):
        with self.lock, self.db.conn:
            life = output["valid_for_ms"] - (millis() - received)
            if output["seq"] != self.seq:
                return {**stop("superseded"), "seq": output["seq"], "valid_for_ms": 0, "alarm": True}
            if not output["alarm"] and (self.reason or life <= 0):
                if not self.reason:
                    self.trip("response_timeout")
                return {**stop(self.reason), "seq": self.seq, "valid_for_ms": 0, "alarm": True}
            return {**output, "valid_for_ms": max(0, life)}
    def contact(self, body):
        require(self.needed() == "ready" and self.frame, "未就绪或反馈超时")
        require(not self.pending and not self.processing, "认证处理中")
        self.scheduler.contact(body["action"], self.device_ms, self.config)
        return {"acquisition": "deferred" if self.active else "waiting"}
    def enroll(self, body):
        uid = identifier(body["user"])
        level = integer(body["level"], "level", 0, 2)
        with self.background_job() as epoch:
            require(self.ref, "尚未完成基准学习")
            template, metrics = extract(body["image"], self.config)
            with self.lock, self.db.conn:
                self.recheck(epoch)
                self.db.enroll(uid, level, template)
                self.db.event("enroll", user=uid, level=level)
                self.invalidate()
                return {"user": uid, "points": metrics["count"], "level": level}
    def verify(self, body):
        with self.background_job() as epoch:
            with self.lock:
                self.recheck(epoch)
                require(self.ref and self.frame and not self.reason, "需要有效现场反馈")
                captured = millis()
                age = captured - self.received_ms
                action = self.scheduler.take(body["ticket"], self.device_ms + age)
                frame = self.frame
                idle = captured - self.last_contact if self.last_contact is not None else self.config["idle_ms"]
                threshold = quality.cutoff(self.state, self.config, idle)
                records = list(self.db.templates())
            # 图像处理期间允许设备帧与停机指令继续进入
            template, metrics = extract(body["image"], self.config)
            winner = identify(template, records, self.config, threshold)
            with self.lock, self.db.conn:
                self.recheck(epoch)
                require(self.frame and not self.reason and millis() - captured <= self.config["capture_ms"], "认证超时")
                self.last_contact = captured
                return self.record_auth(winner, action, metrics, frame)
    def record_auth(self, winner, action, metrics, captured_frame):
        uid = winner[0] if winner else None
        self.failures = 0 if uid else self.failures + 1
        self.db.save("failures", self.failures)
        learning = self.state["learning"]
        warnings = quality.assess(self.state, metrics, uid, self.last_contact, captured_frame, self.ref)
        self.db.save("quality", self.state)
        if not uid and self.failures >= self.config["fail_limit"]:
            warnings.append("repeated_rejection")
        for note in warnings:
            self.db.event("alarm", reason=note)
        reason = "authentication_failed"
        if uid:
            reason = "clean_capture" if learning else permitted(self.db.level(uid), action, self.frame, self.limits)
            if not reason:
                self.pending = Authorization(uid, action, millis() + self.config["timeout_ms"])
        self.db.event("authentication", user=uid, action=action, accepted=bool(uid), reason=reason)
        return {"authenticated": bool(uid), "user": uid, "action": action, "decision": reason or "await_frame",
                "alerts": warnings, "health": self.state["health"], "condition": self.state["kind"],
                "clean_remaining": self.clean_remaining()}
    def execute(self, route, body):
        if route == "analyze":
            with self.background_job():
                return analyze(body)
        if route == "learn":
            return self.learn(body)
        if route == "enroll":
            return self.enroll(body)
        if route == "verify":
            return self.verify(body)
        with self.lock, self.db.conn:
            self.expire()
            if route == "status":
                return self.status()
            require(not self.broken, "控制器故障，请检查后重启")
            if route == "check":
                self.ensure_idle()
                return {**self.status(), "sqlite": self.db.check()}
            if route == "frame":
                return self.feedback(body)
            if route == "contact":
                return self.contact(body)
            if route == "stop":
                return self.trip("operator_stop")
            if route == "events":
                return {"events": self.db.events(body)}
            if route == "ack":
                return self.db.ack(body)
            if route == "revoke":
                return self.revoke(body)
            return self.setup(route, body)
    def fail_safe(self):
        with self.lock:
            self.broken = True
            self.active = None
            self.hold_open = False
            self.invalidate()
            self.reason = "internal_fault"
