# 外设自检与限位校验
from parameters import number, integer, require, series
DEVICES = ("fingerprint", "encoder", "beam", "edge", "estop", "lock", "speaker", "buzzer", "temperature", "network")
SWITCHES = ("emergency", "fire", "locked", "running", "edge", "overcurrent", "upper", "lower")
def limits(data, config):
    start = number(data["encoder_min"], "encoder_min")
    end = number(data["encoder_max"], "encoder_max")
    bottom = number(data["closed"], "closed", start, end)
    top = number(data["opened"], "opened", start, end)
    require(top - bottom > 2 * config["brake_deg"], "上下限位或减速行程无效")
    require(config["angles"][0] == bottom and config["angles"][-1] == top, "位置节点必须覆盖标定全行程")
    return {"closed": bottom, "opened": top}
def readings(data, config):
    size = config["ir_count"]
    channels = series(data["ir"], "ir", size, size)
    return {"angle": number(data["angle"], "angle"), "temp": number(data["temp"], "temp"),
            "amps": number(data["amps"], "amps", 0, 1e6),
            "ir": [number(value, "ir", 0, config["max_ir"]) for value in channels]}
def parse_frame(data, config, previous):
    frame = readings(data, config)
    frame["seq"] = integer(data["seq"], "seq", 1)
    frame["sample_time_ms"] = integer(data["sample_time_ms"], "sample_time_ms")
    require(frame["seq"] > previous, "帧序号过期")
    links = data["online"]
    require(isinstance(links, dict), "设备状态格式错误")
    frame["offline"] = [name for name in DEVICES if links.get(name) is not True]
    for name in SWITCHES:
        require(type(data[name]) is bool, f"{name} 必须为布尔值")
        frame[name] = data[name]
    return frame
def fault(frame, config, limits):
    if frame["emergency"]:
        return "emergency_stop"
    if frame["overcurrent"]:
        return "hardware_overcurrent"
    if frame["edge"]:
        return "edge_trip"
    if frame["offline"]:
        return "offline:" + ",".join(frame["offline"])
    angle = frame["angle"]
    if not limits["closed"] <= angle <= limits["opened"]:
        return "position_range"
    if not config["temps"][0] <= frame["temp"] <= config["temps"][-1]:
        return "temperature_range"
    if frame["upper"] and frame["lower"]:
        return "limit_conflict"
    for switch, target in (("upper", "opened"), ("lower", "closed")):
        if frame[switch] and abs(limits[target] - angle) > config["limit_deg"]:
            return "limit_mismatch"
    if frame["running"] and frame["locked"]:
        return "lock_conflict"
    return ""
