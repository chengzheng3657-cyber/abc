# 行程与到位确认
def remaining(frame, action, limits):
    if action == "open":
        return limits["opened"] - frame["angle"]
    return frame["angle"] - limits["closed"]
def braking_voltage(distance, config):
    ratio = min(1.0, max(0.0, distance / config["brake_deg"]))
    return config["min_v"] + (config["rated_v"] - config["min_v"]) * ratio
def at_limit(frame, action):
    return frame["upper"] if action == "open" else frame["lower"]
def finish(frame, action):
    if frame["running"] or not at_limit(frame, action):
        return "stopping", "none", False
    if action == "close" and not frame["locked"]:
        return "locking", "lock", False
    return ("opened" if action == "open" else "closed"), "none", True
