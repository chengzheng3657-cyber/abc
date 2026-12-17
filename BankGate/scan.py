# 指纹采集文件接入
import argparse
import re
import base64
from pathlib import Path
from parameters import image_size, require
from client import post
from protocol import MAX_BODY, encode, role
def raster(path):
    require(path.stat().st_size <= MAX_BODY, "采集文件过大")
    data = path.read_bytes()
    pos = 0
    tokens = []
    while len(tokens) < 4:
        skip = re.match(rb"(?:\s+|#[^\r\n]*(?:\r\n|\n))*", data[pos:])
        pos += skip.end()
        token = re.match(rb"[^#\s]+", data[pos:])
        require(token, "采集文件头不完整")
        tokens.append(token.group())
        pos += token.end()
    kind, width, height, depth = tokens
    require(kind in (b"P5", b"P6") and depth == b"255", "需要 8 位二进制 PGM 或 PPM")
    require(data[pos:pos + 1].isspace(), "采集文件头缺少分隔符")
    channels = 1 if kind == b"P5" else 3
    width, height = int(width), int(height)
    length = image_size(width, height) * channels
    offset = pos + 1
    if data[pos:pos + 2] == b"\r\n" and len(data) - offset == length + 1:
        offset += 1
    require(len(data) - offset == length, "采集文件尺寸不符")
    return width, height, channels, data[offset:]
def payload(path, region, temp):
    width, height, channels, pixels = raster(path)
    mask_width, mask_height, mask_channels, area = raster(region)
    require((width, height, 1) == (mask_width, mask_height, mask_channels), "掩码必须是同尺寸灰度图")
    mask = bytes(1 if value else 0 for value in area)
    return {"width": width, "height": height, "channels": channels, "temp": temp,
            "pixels": base64.b64encode(pixels).decode("ascii"), "mask": base64.b64encode(mask).decode("ascii")}
def main():
    parser = argparse.ArgumentParser(description="向本机端口提交指纹采集文件")
    parser.add_argument("image", type=Path)
    parser.add_argument("mask", type=Path)
    parser.add_argument("--temp", type=float, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--min-points", type=int)
    parser.add_argument("--level", type=int, choices=(0, 1, 2))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--analyze", action="store_true")
    mode.add_argument("--enroll")
    mode.add_argument("--ticket")
    args = parser.parse_args()
    try:
        body = {"image": payload(args.image, args.mask, args.temp)}
        if args.analyze:
            require(args.min_points is not None, "请提供 --min-points")
            route = "analyze"
            body.update(method="image", min_points=args.min_points)
        elif args.enroll:
            require(args.level is not None, "请提供 --level")
            route = "enroll"
            body.update(user=args.enroll, level=args.level)
        else:
            route = "verify"
            body.update(ticket=args.ticket)
        token = (args.data / (role(route) + ".key")).read_text(encoding="ascii").strip()
        reply = post(args.port, route, body, token)
        print(encode(reply))
        if not reply["ok"]:
            raise SystemExit(2)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
if __name__ == "__main__":
    main()
