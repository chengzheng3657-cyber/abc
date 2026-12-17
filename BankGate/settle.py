# 停机振动标定
from parameters import number, percentile, require, series
def measure(still, runs, sample_ms):
    angles = [number(value, "stationary") for value in series(still, "stationary", 3)]
    rates = [abs(current - prior) * 1000 / sample_ms for prior, current in zip(angles, angles[1:])]
    noise = percentile(rates, 0.99)
    require(noise <= 0.2, "静止角速度噪声过大，请检查编码器后重新标定")
    speed = max(0.05, noise)
    counts = {"open": 0, "close": 0}
    quiet_ms = 0
    confirm_ms = sample_ms
    for run in runs:
        direction = run["direction"]
        require(direction in counts, "停机方向无效")
        counts[direction] += 1
        trace = [number(value, "coast") for value in series(run["coast"], "coast", 3)]
        first_quiet = next((index for index in range(1, len(trace))
                            if abs(trace[index] - trace[index - 1]) * 1000 / sample_ms < speed), None)
        require(first_quiet is not None, "未测得振动衰减达标时间")
        quiet_ms = max(quiet_ms, first_quiet * sample_ms)
        for sign in (1, -1):
            previous = None
            for index in range(1, len(trace) - 1):
                peak = sign * trace[index]
                if peak > sign * trace[index - 1] and peak > sign * trace[index + 1]:
                    if previous is not None:
                        confirm_ms = max(confirm_ms, (index - previous) * sample_ms)
                    previous = index
    require(min(counts.values()) >= 2, "上行和下行均需重复测量")
    return {"quiet_ms": quiet_ms, "confirm_ms": confirm_ms, "speed": speed}
