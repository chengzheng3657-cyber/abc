# 红外防夹
from compensation import bias
def inspect(frame, ref, state):
    config = ref.cfg
    position = frame["angle"]
    offsets = bias(state, ref, position)
    readings = zip(ref.optics(position), frame["ir"], offsets, strict=True)
    for channel, ((baseline, envelope), raw, correction) in enumerate(readings):
        adjusted = min(config["max_ir"], max(0, raw + correction))
        threshold = config["ir_gain"] * envelope + config["ir_margin"] * baseline
        if raw <= config["min_clear_ir"] or abs(adjusted - baseline) > threshold:
            return f"beam_trip:{channel}"
    return ""
