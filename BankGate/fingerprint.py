# 指纹图像处理与模板生成
from base64 import b64decode
from binascii import Error
from math import atan2, log10, pi
from parameters import integer, require, Reject, number, image_size
def unpack(text, length):
    require(isinstance(text, str) and len(text) == 4 * ((length + 2) // 3), "图像数据长度错误")
    try:
        raw = b64decode(text, validate=True)
    except (Error, ValueError) as exc:
        raise Reject("图像编码错误") from exc
    require(len(raw) == length, "图像尺寸不一致")
    return raw
def otsu(hist):
    total = sum(hist)
    mass = sum(i * v for i, v in enumerate(hist))
    weight = part = 0
    best, cut = -1, None
    for i, count in enumerate(hist):
        weight += count
        part += i * count
        if 0 < weight < total:
            score = (part * total - mass * weight)**2 / (weight * (total - weight))
            if score > best:
                best, cut = score, i
    require(cut is not None, "指纹区域缺乏灰度变化，请重新采集")
    return cut
def ring(data, k, w):
    return (data[k - w], data[k - w + 1], data[k + 1], data[k + w + 1],
            data[k + w], data[k + w - 1], data[k - 1], data[k - w - 1])
def crossing(p):
    return sum(a != b for a, b in zip(p, p[1:] + p[:1])) // 2
def skeleton(data, w, h):
    active = {i for i, v in enumerate(data) if v}
    for _ in range(min(w, h)):
        changed = False
        for phase in (0, 1):
            remove = []
            for k in active:
                p = ring(data, k, w)
                if not 2 <= sum(p) <= 6 or crossing(p) != 1:
                    continue
                n, e, s, wside = p[::2]
                keep = (n * e * wside or n * s * wside) if phase else (n * e * s or e * s * wside)
                if not keep:
                    remove.append(k)
            if remove:
                changed = True
                active.difference_update(remove)
                for k in remove:
                    data[k] = 0
        if not changed:
            return sorted(active)
    raise Reject("脊线细化未收敛")
def direction(gray, k, w):
    xx = yy = xy = 0
    for row in range(-2, 3):
        for col in range(-2, 3):
            n, ne, e, se, s, sw, west, nw = ring(gray, k + row * w + col, w)
            gx = ne + 2 * e + se - nw - 2 * west - sw
            gy = sw + 2 * s + se - nw - 2 * n - ne
            xx += gx * gx
            yy += gy * gy
            xy += gx * gy
    return (0.5 * atan2(2 * xy, xx - yy) + pi / 2) % pi
def circle(a, b, c):
    x, y = a
    u, v = b[0] - x, b[1] - y
    r, s = c[0] - x, c[1] - y
    den = 2 * (u * s - v * r)
    if abs(den) < 1e-15:
        return None
    dx = (s * (u * u + v * v) - v * (r * r + s * s)) / den
    dy = (u * (r * r + s * s) - r * (u * u + v * v)) / den
    return x + dx, y + dy, dx * dx + dy * dy
def delaunay(points):
    nodes = [(p[0], p[1]) for p in points]
    size = len(nodes)
    nodes.extend([(-32, -16), (32, -16), (0, 32)])
    triangles = {(size, size + 1, size + 2):circle(*nodes[-3:])}
    for idx, (x, y) in enumerate(nodes[:size]):
        boundary = set()
        for triangle, (cx, cy, r2) in list(triangles.items()):
            if (cx - x)**2 + (cy - y)**2 > r2 + 1e-13:
                continue
            del triangles[triangle]
            a, b, c = triangle
            for i, j in ((a, b), (b, c), (c, a)):
                boundary.symmetric_difference_update([(min(i, j), max(i, j))])
        for a, b in sorted(boundary):
            disk = circle(nodes[a], nodes[b], nodes[idx])
            if disk is not None:
                triangles[a, b, idx] = disk
    graph = [0] * size
    for a, b, c in triangles:
        if max(a, b, c) < size:
            for i, j in ((a, b), (b, c), (c, a)):
                graph[i] |= 1 << j
                graph[j] |= 1 << i
    require(all(graph), "有效点无法形成完整三角网，请重新采集")
    return graph
def extract(data, cfg):
    width, height = data["width"], data["height"]
    size = image_size(width, height)
    channels = integer(data["channels"], "channels", 1, 3)
    require(channels in (1, 3), "仅支持灰度和 RGB")
    raw = unpack(data["pixels"], size * channels)
    mask = unpack(data["mask"], size)
    require(set(mask) == {0, 1}, "需要指纹区域及背景区域掩码")
    gray = raw
    if channels == 3:
        rgb = zip(raw[::3], raw[1::3], raw[2::3], strict=True)
        gray = bytes((299 * r + 587 * g + 114 * b + 500) // 1000 for r, g, b in rgb)
    hist = [0] * 256
    background = power = 0
    for value, valid in zip(gray, mask):
        if valid:
            hist[value] += 1
        else:
            background += value
            power += value * value
    cut = otsu(hist)
    plane = bytearray(size)
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            k = y * width + x
            plane[k] = mask[k] and gray[k] <= cut
    points = []
    for k in skeleton(plane, width, height):
        y, x = divmod(k, width)
        if not (3 <= x < width - 3 and 3 <= y < height - 3 and all(ring(mask, k, width))):
            continue
        kind = crossing(ring(plane, k, width))
        if kind in (1, 3):
            require(len(points) < 512, "特征点过多，请重新采集")
            points.append([x / width, y / height, kind, direction(gray, k, width)])
    require(cfg["min_points"] <= len(points) <= 512, "特征点数量不符合要求，请重新采集")
    foreground_size = sum(hist)
    background_size = size - foreground_size
    signal = sum(i * i * n for i, n in enumerate(hist)) / foreground_size
    contrast = abs(sum(i * n for i, n in enumerate(hist)) / foreground_size - background / background_size)
    require(power > 0 and signal > 0 and contrast > 0, "信噪比或对比度无效")
    metrics = {"snr": 10 * log10(signal * background_size / power), "count": len(points), "contrast": contrast,
               "background": background / background_size, "temp": number(data["temp"], "temp")}
    return {"points": points, "adj": delaunay(points)}, metrics
