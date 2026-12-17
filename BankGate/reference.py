# 稳态基准与插值
from bisect import bisect_left
from collections import deque
from math import ceil
from statistics import fmean
from devices import readings
from parameters import integer, number, percentile, require, series
from settle import measure
def bracket(nodes, value):
    require(nodes[0] <= value <= nodes[-1], "超出标定区间")
    upper = bisect_left(nodes, value)
    if nodes[upper] == value:
        return upper, upper, 0
    lower = upper - 1
    fraction = (value - nodes[lower]) / (nodes[upper] - nodes[lower])
    return lower, upper, fraction
def closest(nodes, value):
    lower, upper, fraction = bracket(nodes, value)
    return lower if fraction < 0.5 else upper
def blend(start, end, fraction):
    return start + (end - start) * fraction
def ripple(values):
    average = fmean(values)
    require(average > 0, "稳态驱动电流必须为正")
    return (max(values) - min(values)) / average
def validate_profile(profile, period):
    for field in ("quiet_ms", "confirm_ms"):
        duration = integer(profile[field], field, period)
        require(duration % period == 0, "振动时长与采样周期不符")
    number(profile["speed"], "speed", 0.05, 0.2)
    minimum = number(profile["min_speed"], "min_speed", 0)
    require(minimum > 0, "稳态角速度必须为正")
    number(profile["max_speed"], "max_speed", minimum)
    number(profile["ripple"], "ripple", 0)
class Reference:
    def __init__(self, config, state=None):
        self.cfg = config
        self.angles = config["angles"]
        self.temps = config["temps"]
        capacity = config["bin_capacity"]
        self.light = [deque(maxlen=capacity) for _ in self.angles]
        self.load = [[deque(maxlen=capacity) for _ in self.temps] for _ in self.angles]
        self.profile = {}
        if state is not None:
            self.restore(state)
    def restore(self, state):
        validate_profile(state["profile"], self.cfg["sample_ms"])
        self.profile = state["profile"]
        capacity = self.cfg["bin_capacity"]
        channels = self.cfg["ir_count"]
        for window, records in zip(self.light, state["light"], strict=True):
            for values in series(records, "light", 1, capacity):
                series(values, "ir", channels, channels)
                window.append([number(value, "ir", 0, self.cfg["max_ir"]) for value in values])
        for windows, row in zip(self.load, state["load"], strict=True):
            for window, records in zip(windows, row, strict=True):
                for value in series(records, "load", 1, capacity):
                    require(number(value, "amps", 0, self.cfg["rated_a"]) > 0, "电流基准异常")
                    window.append(value)
        self.rebuild()
    def export(self):
        return {"profile": self.profile, "light": [list(window) for window in self.light],
                "load": [[list(window) for window in row] for row in self.load]}
    def add(self, sample, update_light=True):
        position = closest(self.angles, sample["angle"])
        temperature = closest(self.temps, sample["temp"])
        require(0 < sample["amps"] <= self.cfg["rated_a"], "电流样本不在额定范围")
        if update_light:
            self.light[position].append(sample["ir"])
        self.load[position][temperature].append(sample["amps"])
    def update(self, samples, offsets):
        # 有补偿的区段只更新负载，防止光路衰减重复计入基准
        for sample in samples:
            position = str(closest(self.angles, sample["angle"]))
            clear = min(sample["ir"]) > self.cfg["min_clear_ir"]
            self.add(sample, clear and position not in offsets)
        self.rebuild()
    def rebuild(self):
        require(all(self.light) and all(all(row) for row in self.load), "位置或温度区间缺少稳态样本")
        self.beams = []
        for window in self.light:
            row = [(fmean(channel), max(channel) - min(channel)) for channel in zip(*window, strict=True)]
            require(all(0 < mean <= self.cfg["max_ir"] for mean, _ in row), "红外基准错误")
            self.beams.append(row)
        self.current = [[fmean(window) for window in row] for row in self.load]
    def optics(self, angle):
        lower, upper, fraction = bracket(self.angles, angle)
        endpoints = zip(self.beams[lower], self.beams[upper], strict=True)
        return [(blend(start, end, fraction), blend(low, high, fraction))
                for (start, low), (end, high) in endpoints]
    def amps(self, angle, temp):
        left, right, position = bracket(self.angles, angle)
        cold, warm, temperature = bracket(self.temps, temp)
        def interpolate(row):
            return blend(row[cold], row[warm], temperature)
        return blend(interpolate(self.current[left]), interpolate(self.current[right]), position)
    def read_run(self, run, speeds, fluctuations):
        period = self.cfg["sample_ms"]
        capacity = ceil(self.cfg["settle_ms"] / period)
        direction = run["direction"]
        require(direction in ("open", "close") and run["trip_free"] is True, "行程标记无效或曾触发保护")
        sign = 1 if direction == "open" else -1
        samples = series(run["samples"], "samples", capacity + 2)
        start, end = self.angles[0], self.angles[-1]
        if sign < 0:
            start, end = end, start
        tolerance = self.cfg["limit_deg"]
        require(abs(number(samples[0]["angle"], "angle") - start) <= tolerance, "起始角度不在限位范围内")
        require(abs(number(samples[-1]["angle"], "angle") - end) <= tolerance, "终止角度不在限位范围内")
        coast = series(run["coast"], "coast", 3)
        require(abs(number(coast[0], "coast") - end) <= tolerance, "停机位置不匹配")
        currents = deque(maxlen=capacity)
        stages = {"start": 0, "cruise": 1, "brake": 2}
        last_stage = -1
        previous = None
        for raw in samples:
            sample = readings(raw, self.cfg)
            stage = stages.get(raw["stage"])
            require(stage is not None and last_stage <= stage <= last_stage + 1, "采样阶段顺序不正确")
            last_stage = stage
            if stage != stages["cruise"]:
                continue
            require(min(sample["ir"]) > self.cfg["min_clear_ir"], "稳态样本未达到光路净空要求")
            self.add(sample)
            if previous is not None:
                speed = sign * (sample["angle"] - previous) * 1000 / period
                require(speed > 0, "稳态行程方向错误")
                speeds.append(speed)
            previous = sample["angle"]
            currents.append(sample["amps"])
            if len(currents) == capacity:
                fluctuations.append(ripple(currents))
        require(last_stage == stages["brake"] and len(currents) == capacity, "稳态样本或减速段不足")
    def learn(self, data):
        runs = series(data["runs"], "runs", 4, 1000)
        speeds, fluctuations = [], []
        for run in runs:
            self.read_run(run, speeds, fluctuations)
        self.profile = measure(data["stationary"], runs, self.cfg["sample_ms"])
        self.profile.update(min_speed=min(speeds), max_speed=max(speeds), ripple=percentile(fluctuations, 0.99))
        validate_profile(self.profile, self.cfg["sample_ms"])
        self.rebuild()
        return self.profile
