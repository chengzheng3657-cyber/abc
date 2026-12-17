# 红外漂移补偿与清洁预警
from reference import bracket, blend, closest
def bias(state, ref, angle):
    position = str(closest(ref.angles, angle))
    return state["offsets"].get(position, [0] * ref.cfg["ir_count"])
def clean_readings(state, ref, angle):
    lower, upper, fraction = bracket(ref.angles, angle)
    clean = state["ir_clean"]
    if str(lower) not in clean or str(upper) not in clean:
        return [value for value, _ in ref.optics(angle)]
    channels = zip(clean[str(lower)], clean[str(upper)], strict=True)
    return [blend(start, end, fraction) for start, end in channels]
def update(state, kind, frame, ref, authenticated):
    config = ref.cfg
    if kind in ("excluded", "collecting", "unconfirmed"):
        state["spots"] = 0
        return []
    state["kind"] = kind
    state["spots"] = state["spots"] + 1 if kind == "spot" else 0
    if kind == "spot" and state["spots"] == (config["warning_count"] + 1) // 2:
        return ["clean_local_obstruction"]
    if kind != "film" or state["health"] >= config["adjust_level"] or not authenticated:
        return []
    if frame["running"] or frame["edge"] or min(frame["ir"]) <= config["min_clear_ir"]:
        return ["check_optical_path"]
    angle = frame["angle"]
    position = str(closest(ref.angles, angle))
    baseline = clean_readings(state, ref, angle)
    state["offsets"][position] = [value - raw for value, raw in zip(baseline, frame["ir"], strict=True)]
    return []
def reset(state, ref):
    state["offsets"] = {}
    state["ir_clean"] = {str(index): [value for value, _ in row] for index, row in enumerate(ref.beams)}
    state["kind"] = "clear"
    state["spots"] = 0
