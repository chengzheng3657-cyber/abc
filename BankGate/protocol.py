# 门禁通信协议
import json
from math import isfinite
from parameters import Reject, require
MAX_BODY = 16 * 1024 * 1024
ROLES = {
    "admin": ("analyze", "configure", "limits", "learn", "enroll", "revoke", "clean_begin"),
    "device": ("frame", "contact", "verify", "stop"),
    "monitor": ("status", "check", "events", "ack")
}
ROUTES = {name: owner for owner, names in ROLES.items() for name in names}
def role(route):
    return ROUTES.get(route)
def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
def object_fields(pairs):
    fields = {}
    for key, value in pairs:
        require(key not in fields, "JSON 字段重复")
        fields[key] = value
    return fields
def finite_value(text):
    value = float(text)
    require(isfinite(value), "JSON 数值超出范围")
    return value
def decode(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    try:
        data = json.loads(raw, object_pairs_hook=object_fields, parse_float=finite_value, parse_constant=finite_value)
    except (json.JSONDecodeError, RecursionError) as error:
        raise Reject("JSON 格式不正确或嵌套过深") from error
    require(isinstance(data, dict), "需要 JSON 对象")
    return data
