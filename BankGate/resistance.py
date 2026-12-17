# 稳态负载监测
class LoadGuard:
    def __init__(self):
        self.previous = None
        self.high_since = None
    def inspect(self, sample, now, ref):
        config = ref.cfg
        baseline = ref.amps(sample["angle"], sample["temp"])
        deviation = sample["amps"] - baseline
        if self.previous is not None:
            last_deviation, last_ms = self.previous
            if now <= last_ms:
                return "sample_time_error"
            rate = (deviation - last_deviation) * 1000 / (now - last_ms)
            if deviation > config["trip_a"] and rate > config["rise_a_s"]:
                return "impact"
        self.previous = (deviation, now)
        if deviation <= config["drag_a"]:
            self.high_since = None
        elif self.high_since is None:
            self.high_since = now
        elif now - self.high_since > config["drag_ms"]:
            return "drag"
        return ""
