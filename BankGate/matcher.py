# 指纹拓扑匹配与身份判定
from math import hypot, pi
from parameters import require
MAX_PAIRS = 2048
MAX_SEARCH_STEPS = 200000
def maximum_pairs(pairs, probe_graph, enrolled_graph):
    size = len(pairs)
    require(size <= MAX_PAIRS, "候选点对过多，请复核容差或重采")
    links = [0] * size
    for index, (probe, enrolled) in enumerate(pairs):
        for prior in range(index):
            peer, target = pairs[prior]
            if probe == peer or enrolled == target:
                continue
            if ((probe_graph[probe] >> peer) & 1) == ((enrolled_graph[enrolled] >> target) & 1):
                links[index] |= 1 << prior
                links[prior] |= 1 << index
    # 对兼容图做着色，用颜色数限定剩余最大匹配数
    best = steps = 0
    def search(candidates, depth):
        nonlocal best, steps
        steps += 1
        require(steps <= MAX_SEARCH_STEPS, "匹配复杂度超限，请重新采集")
        best = max(best, depth)
        if depth + candidates.bit_count() <= best:
            return
        remaining = candidates
        ranking = []
        color = 0
        while remaining:
            color += 1
            group = remaining
            while group:
                bit = group & -group
                vertex = bit.bit_length() - 1
                ranking.append((color, vertex))
                remaining ^= bit
                group = (group ^ bit) & ~links[vertex]
        for bound, vertex in reversed(ranking):
            if depth + bound <= best:
                return
            search(candidates & links[vertex], depth + 1)
            candidates &= ~(1 << vertex)
    search((1 << size) - 1, 0)
    return best
def similarity(probe, enrolled, config):
    pairs = []
    for index, (x, y, kind, angle) in enumerate(probe["points"]):
        for target, (u, v, category, theta) in enumerate(enrolled["points"]):
            if kind != category or hypot(x - u, y - v) > config["pair_radius"]:
                continue
            delta = abs(theta - angle)
            if min(delta, pi - delta) <= config["pair_angle"]:
                pairs.append((index, target))
                require(len(pairs) <= MAX_PAIRS, "候选点对过多，请复核容差或重采")
    matches = maximum_pairs(pairs, probe["adj"], enrolled["adj"])
    return 2 * matches / (len(probe["points"]) + len(enrolled["points"]))
def identify(template, records, config, cutoff):
    highest = -1
    winner = None
    for uid, level, stored in records:
        score = similarity(template, stored, config)
        if score > highest:
            highest, winner = score, (uid, level)
        elif score == highest:
            winner = None
    return winner if highest >= cutoff else None
