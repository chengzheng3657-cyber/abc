# 电机驱动与运行保护
from collections import deque
from math import ceil, expm1
from beam import inspect as check_beam
from reference import ripple
from resistance import LoadGuard
from travel import at_limit, braking_voltage, finish, remaining
def stop(reason, stage="stopped", lock="none"):
    return {"motor": "stop", "volts": 0, "stage": stage, "reason": reason,
            "lock_cmd": lock, "supply_allowed": False}
class Drive:
    def __init__(self, user, action, frame, now, ref, state):
        self.uid = user
        self.action = action
        self.ref = ref
        self.state = state
        self.config = ref.cfg
        self.issued = self.started = now
        self.fire = frame["fire"]
        self.origin = frame["angle"]
        self.stage = "unlocking" if frame["locked"] else "start"
        self.arrived = None
        self.previous = (self.origin, now)
        self.settling_since = None
        capacity = ceil(self.config["settle_ms"] / self.config["sample_ms"])
        self.currents = deque(maxlen=capacity)
        self.guard = LoadGuard()
        self.samples = []
        self.result = None
        self.moved = False
        self.motor_requested = False
    def abort(self, reason):
        self.result = reason
        self.motor_requested = False
        return stop(reason)
    def command(self, voltage):
        self.motor_requested = True
        return {"motor": self.action, "volts": round(voltage, 6), "stage": self.stage,
                "lock_cmd": "none", "supply_allowed": True, "reason": ""}
    def arrival(self, frame, now, distance):
        self.motor_requested = False
        if self.arrived is None:
            self.arrived = now
        if distance > self.config["limit_deg"] or now - self.arrived > self.config["lock_ms"]:
            return self.abort("arrival_failed")
        if not self.moved:
            return self.abort("motor_feedback")
        if self.action == "open" and frame["locked"]:
            return self.abort("lock_conflict")
        self.stage, lock, done = finish(frame, self.action)
        output = stop("arrival", self.stage, lock)
        if done:
            self.result = "success"
            output["supply_allowed"] = self.action == "open"
        return output
    def stable(self, speed):
        profile = self.ref.profile
        if len(self.currents) < self.currents.maxlen or min(self.currents) <= 0:
            return False
        return (profile["min_speed"] <= speed <= profile["max_speed"]
                and ripple(self.currents) <= profile["ripple"])
    def step(self, frame, now, limits):
        config = self.config
        if now - self.issued > config["travel_ms"]:
            return self.abort("travel_timeout")
        obstruction = check_beam(frame, self.ref, self.state)
        if obstruction:
            return self.abort(obstruction)
        if self.stage == "unlocking":
            if not frame["fire"] or frame["running"] or now - self.issued > config["lock_ms"]:
                return self.abort("unlock_failed")
            if frame["locked"]:
                return stop("await_unlock", "unlocking", "unlock")
            self.stage, self.started = "start", now
            self.previous = (frame["angle"], now)
        distance = remaining(frame, self.action, limits)
        if distance <= 0 or at_limit(frame, self.action) or self.arrived is not None:
            return self.arrival(frame, now, distance)
        if frame["locked"]:
            return self.abort("lock_conflict")
        previous_angle, previous_ms = self.previous
        self.previous = (frame["angle"], now)
        progress = (frame["angle"] - previous_angle) * (1 if self.action == "open" else -1)
        if progress < -config["limit_deg"]:
            return self.abort("reverse_motion")
        elapsed = now - self.started
        ramp = config["ramp_ms"]
        if frame["running"]:
            self.moved = True
        elif self.moved or elapsed >= 3 * ramp:
            return self.abort("motor_feedback")
        # 短行程同时受启动斜率和剩余行程限制
        voltage = config["rated_v"]
        if elapsed < 3 * ramp:
            voltage *= expm1(-elapsed / ramp) / expm1(-3)
        if distance <= config["brake_deg"] or self.stage == "brake":
            self.stage = "brake"
            return self.command(min(voltage, braking_voltage(distance, config)))
        if elapsed < 3 * ramp:
            return self.command(voltage)
        if self.stage == "start":
            self.stage, self.settling_since = "settling", now
        if self.stage == "settling":
            self.currents.append(frame["amps"])
            if now - self.settling_since < config["settle_ms"]:
                return self.command(voltage)
            speed = 1000 * progress / (now - previous_ms) if now > previous_ms else 0
            if not self.stable(speed):
                return self.abort("unstable_start")
            self.stage = "cruise"
        reason = self.guard.inspect(frame, now, self.ref)
        if reason:
            return self.abort(reason)
        if 0 < frame["amps"] <= config["rated_a"]:
            self.samples.append({key: frame[key] for key in ("angle", "temp", "ir", "amps")})
        return self.command(voltage)
