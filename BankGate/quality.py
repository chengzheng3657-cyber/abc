# 指纹质量与认证阈值
from statistics import fmean
from compensation import reset, update
from optics import classify
def initial(config):
    return {
        "clean": None, "health": None, "quality": [], "trend": [], "samples": [],
        "offsets": {}, "ir_clean": {}, "kind": "unknown", "spots": 0, "declines": 0,
        "cutoff": config["match"]["base"], "learning": False, "previous_ms": None
    }
def refresh(state, ref):
    samples = state["samples"]
    clean = {key: fmean(sample[key] for sample in samples) for key in ("snr", "count", "contrast")}
    for key in ("background", "temp"):
        values = [sample[key] for sample in samples]
        clean[key] = [min(values), max(values)]
    state.update(clean=clean, health=1.0, quality=[], trend=[], samples=[], declines=0,
                 learning=False, cutoff=ref.cfg["match"]["base"], previous_ms=None)
    reset(state, ref)
def cutoff(state, config, idle_ms):
    if state["learning"] or not state["clean"]:
        return config["match"]["base"]
    if idle_ms >= config["idle_ms"] and state["health"] >= config["clean_level"]:
        return config["match"]["base"]
    return state["cutoff"]
def quality_factors(metrics, clean):
    amplitude = 10 ** ((metrics["snr"] - clean["snr"]) / 20)
    return [min(1, amplitude), min(1, metrics["count"] / clean["count"]),
            min(1, metrics["contrast"] / clean["contrast"])]
def assess(state, metrics, uid, now, frame, ref):
    config = ref.cfg
    if state["learning"]:
        if uid:
            state["samples"].append(metrics)
            if len(state["samples"]) >= config["clean_count"]:
                refresh(state, ref)
        return []
    if not state["clean"]:
        return []
    factors = quality_factors(metrics, state["clean"])
    score = sum(value * weight for value, weight in zip(factors, config["weights"], strict=True))
    history = state["quality"]
    history.append(score)
    del history[:-config["quality_size"]]
    health = min(1.0, fmean(history))
    previous, timestamp = state["health"], state["previous_ms"]
    state["declines"] = state["declines"] + 1 if health < previous else 0
    alerts = []
    if timestamp is not None and now > timestamp and state["declines"] >= config["drop_count"]:
        rate = (previous - health) * 1000 / (now - timestamp)
        if rate > config["drop_rate"]:
            alerts.append("clean_fast_decline")
    match = config["match"]
    state["cutoff"] = match["floor"] + health * (match["base"] - match["floor"])
    state["previous_ms"], state["health"] = now, health
    kind = classify(state, metrics, factors, uid, config)
    alerts.extend(update(state, kind, frame, ref, bool(uid)))
    if uid and kind == "clear" and health >= config["clean_level"]:
        state["samples"].append(metrics)
        if len(state["samples"]) >= config["clean_count"]:
            refresh(state, ref)
    else:
        state["samples"].clear()
    if not match["adaptive"] and health < config["adjust_level"]:
        alerts.append("clean_required")
    return alerts
