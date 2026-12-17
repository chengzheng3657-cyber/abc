# 现场标定数据分析
from statistics import fmean
from math import ceil, pi
from parameters import Reject, number, integer, percentile, thresholds, require, series
from settle import measure
from fingerprint import extract
from matcher import similarity
def observed(data, key, lower=0):
    return [number(value, key, lower) for value in series(data[key], key, 2)]
def boundary(data, normal, abnormal):
    low = percentile(observed(data, normal, -1e9), 0.99)
    high = percentile(observed(data, abnormal, -1e9), 0.05)
    require(low < high, "正常数据与异常数据重叠，请重新标定")
    threshold = (low + high) / 2
    require(threshold > 0, "标定结果不满足正向偏差要求")
    return threshold
def motor(data):
    peak = number(data["max_start_a"], "max_start_a", 0)
    acceleration = number(data["max_accel"], "max_accel", 0)
    groups = {}
    for run in series(data["starts"], "starts", 2):
        ramp = integer(run["ramp_ms"], "ramp_ms", 300, 1000)
        groups.setdefault(ramp, []).append((number(run["peak_a"], "peak_a", 0),
            number(run["accel"], "accel", 0), number(run["stable_after_ms"], "stable_after_ms", 0)))
    for ramp, runs in sorted(groups.items()):
        if len(runs) >= 2 and all(a <= peak and g <= acceleration for a, g, _ in runs):
            interval = ceil(percentile([t for _, _, t in runs], 0.99))
            if 100 <= interval <= 500:
                return {"ramp_ms": ramp, "settle_ms": interval}
    raise Reject("启动试验缺少满足峰值与稳定窗口要求的参数")
def infrared(data):
    ranges = []
    for row in series(data["zones"], "zones", 1, 4096):
        base = number(row["reference"], "reference", 1e-12)
        envelope = number(row["envelope"], "envelope", 0)
        normal = percentile(observed(row, "normal"), 0.99)
        blocked = percentile(observed(row, "blocked"), 0.05)
        ranges.append((base, envelope, normal, blocked))
    valid = []
    for option in series(data["options"], "options", 1, 512):
        gain = number(option["ir_gain"], "ir_gain", 2, 3)
        margin = number(option["ir_margin"], "ir_margin", 0.03, 0.08)
        if all(low < gain * spread + margin * base < high for base, spread, low, high in ranges):
            valid.append((fmean(gain * spread + margin * base for base, spread, _, _ in ranges), gain, margin))
    require(valid, "红外验证区间没有可用参数组合")
    _, gain, margin = min(valid)
    return {"ir_gain": gain, "ir_margin": margin}
def analyze(body):
    mode = body["method"]
    if mode == "match":
        return thresholds(body)
    if mode == "motor":
        return motor(body)
    if mode == "infrared":
        return infrared(body)
    if mode == "load":
        return {"trip_a": boundary(body, "normal_a", "impact_a"), "rise_a_s": boundary(body, "normal_rate", "impact_rate")}
    if mode == "coast":
        runs = series(body["runs"], "runs", 4, 1000)
        return measure(body["stationary"], runs, integer(body["sample_ms"], "sample_ms", 30, 100))
    if mode == "image":
        cfg = {"min_points": integer(body["min_points"], "min_points", 3, 512)}
        template, metrics = extract(body["image"], cfg)
        if "reference_image" in body:
            cfg["pair_radius"] = number(body["pair_radius"], "pair_radius", 1e-9, 1)
            cfg["pair_angle"] = number(body["pair_angle"], "pair_angle", 1e-9, pi / 2)
            other, _ = extract(body["reference_image"], cfg)
            metrics["similarity"] = similarity(template, other, cfg)
        return metrics
    if mode == "clean":
        return {"clean_level": percentile([number(v, "health", 0, 1) for v in series(body["health"], "health", 2)], 0.05),
                "drop_rate": percentile(observed(body, "rates"), 0.99),
                "drop_count": 1 + integer(body["longest_decline"], "longest_decline", 0, 9999),
                "warning_count": 1 + integer(body["longest_spot"], "longest_spot", 0, 9999)}
    raise Reject("标定方法无效")
