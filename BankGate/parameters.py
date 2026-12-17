# 参数校验与认证标定
import re
from bisect import bisect_left
from math import ceil, isfinite, pi
class Reject(ValueError):
    pass
def require(ok, reason):
    if not ok:
        raise Reject(reason)
def number(value, field, low=-1e12, high=1e12):
    require(type(value) in (int, float) and low <= value <= high and isfinite(value), f"{field} 超出范围或类型错误")
    return value
def integer(value, field, low=0, high=2**53 - 1):
    require(type(value) is int and low <= value <= high, f"{field} 必须为范围内的整数")
    return value
def series(value, field, size=1, limit=100000):
    require(isinstance(value, list) and size <= len(value) <= limit, f"{field} 样本数不符合要求")
    return value
def image_size(width, height):
    integer(width, "width", 16, 1024)
    integer(height, "height", 16, 1024)
    size = width * height
    require(size <= 524288, "图像超出处理上限")
    return size
def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value), "人员编号无效")
    return value
def percentile(items, p):
    return sorted(items)[max(0, ceil(len(items) * p) - 1)]
def axis(values, field):
    nodes = [number(x, field) for x in series(values, field, 2, 128)]
    require(all(a < b for a, b in zip(nodes, nodes[1:])), f"{field} 必须严格递增")
    return nodes
def thresholds(report):
    levels = axis(report["candidates"], "candidates")
    require(0 < levels[0] < levels[-1] <= 1, "候选阈值无效")
    ceiling = number(report["far_limit"], "far_limit", 0, 0.999999)
    def qualified(group):
        genuine = [number(s, "genuine", 0, 1) for s in series(group["genuine"], "genuine")]
        impostors = sorted(number(s, "impostor", 0, 1) for s in series(group["impostor"], "impostor"))
        peak = max(genuine)
        valid = set()
        for threshold in levels:
            accepted = len(impostors) - bisect_left(impostors, threshold)
            if accepted / len(impostors) <= ceiling and threshold <= peak:
                valid.add(threshold)
        return valid
    clean = qualified(report["clean"])
    require(clean, "洁净样本中没有满足认假率要求的可用阈值")
    base = min(clean)
    eligible = {t for t in levels if t <= base}
    groups = series(report["affected"], "affected", 0, 64)
    for group in groups:
        eligible &= qualified(group)
    floor = min(eligible) if groups and eligible else base
    return {"base": base, "floor": floor, "far_limit": ceiling, "adaptive": floor < base}
def settings(data):
    cfg = {}
    for name, low, high in (
        ("sample_ms", 30, 100), ("timeout_ms", 31, 200), ("ir_count", 1, 32),
        ("bin_capacity", 2, 4096), ("quality_size", 30, 100), ("trend_size", 10, 30),
        ("min_points", 3, 512), ("fail_limit", 1, 10000), ("idle_ms", 1, 86400000),
        ("clean_count", 2, 1000), ("warning_count", 1, 10000), ("drop_count", 1, 10000),
        ("capture_ms", 100, 60000), ("lock_ms", 100, 60000), ("travel_ms", 1000, 600000),
        ("ramp_ms", 300, 1000), ("settle_ms", 100, 500), ("drag_ms", 1, 60000)):
        cfg[name] = integer(data[name], name, low, high)
    for name, low, high in (
        ("min_clear_ir", 0, 1e9), ("max_ir", 1e-9, 1e9), ("rated_a", 1e-9, 1e6), ("rated_v", 1e-9, 1e6),
        ("min_v", 1e-9, 1e6), ("brake_deg", 1e-8, 1e8), ("limit_deg", 0, 1e6),
        ("ir_gain", 2, 3), ("ir_margin", 0.03, 0.08), ("trip_a", 1e-9, 1e6),
        ("rise_a_s", 1e-9, 1e9), ("drag_a", 1e-9, 1e6), ("pair_radius", 1e-9, 1),
        ("pair_angle", 1e-9, pi / 2), ("clean_level", 0, 1), ("adjust_level", 0, 1),
        ("drop_rate", 0, 1e6), ("min_loss", 1e-9, 1), ("spread", 0.03, 0.08)):
        cfg[name] = number(data[name], name, low, high)
    require(cfg["min_clear_ir"] < cfg["max_ir"], "红外标定阈值无效")
    cfg["temps"] = axis(data["temps"], "temps")
    cfg["angles"] = axis(data["angles"], "angles")
    cfg["weights"] = [number(x, "weights", 0, 1) for x in series(data["weights"], "weights", 3, 3)]
    require(abs(sum(cfg["weights"]) - 1) < 1e-8, "质量权重之和应为 1")
    require(cfg["timeout_ms"] > cfg["sample_ms"] and cfg["settle_ms"] >= 2 * cfg["sample_ms"], "采样周期和确认时长不匹配")
    require(cfg["min_v"] < cfg["rated_v"] and cfg["limit_deg"] < cfg["brake_deg"], "电压或限位设置无效")
    require(cfg["adjust_level"] <= cfg["clean_level"], "校正触发值高于洁净阈值")
    require(len(cfg["angles"]) * len(cfg["temps"]) * cfg["bin_capacity"] <= 2000000, "基准样本窗口过大")
    require(cfg["travel_ms"] > 3 * cfg["ramp_ms"] + cfg["settle_ms"], "运行时限不足以完成启动")
    cfg["match"] = thresholds(data["validation"])
    return cfg
