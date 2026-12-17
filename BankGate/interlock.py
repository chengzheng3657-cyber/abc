# 操作权限与联锁
from travel import at_limit, remaining
REQUIRED_LEVEL = {"open": 1, "close": 2}
def permitted(level, action, frame, limits=None):
    if action not in REQUIRED_LEVEL or level < REQUIRED_LEVEL[action]:
        return "permission_denied"
    if frame["emergency"]:
        return "emergency_stop"
    if frame["running"]:
        return "busy"
    if frame["locked"] and not frame["fire"]:
        return "locked"
    if at_limit(frame, action):
        return "already_at_limit"
    if limits and remaining(frame, action, limits) <= 0:
        return "limit_mismatch"
    return ""
