# 采集与监控客户端
import argparse
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from parameters import require
from protocol import MAX_BODY, ROUTES, decode, encode, role
def post(port, route, body, token):
    require(route in ROUTES, "未知操作")
    raw = encode(body).encode("utf-8")
    require(len(raw) <= MAX_BODY, "报文超出范围")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token}
    connection = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request("POST", "/v1/" + route, raw, headers)
        response = connection.getresponse()
        result = decode(response.read())
        require(result.get("ok") is (response.status == 200), "接口返回状态不一致")
        return result
    except HTTPException as error:
        raise OSError("端口响应不完整") from error
    finally:
        connection.close()
def main():
    parser = argparse.ArgumentParser(description="门禁端口客户端")
    parser.add_argument("route", choices=sorted(ROUTES))
    parser.add_argument("file", nargs="?")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    if args.stream and args.file:
        parser.error("连续输入只从标准输入读取")
    key_path = args.data / (role(args.route) + ".key")
    try:
        token = key_path.read_text(encoding="ascii").strip()
        if args.stream:
            for line in sys.stdin.buffer:
                reply = post(args.port, args.route, decode(line), token)
                print(encode(reply), flush=True)
                if not reply["ok"]:
                    raise SystemExit(2)
            return
        if args.file == "-":
            body = decode(sys.stdin.buffer.read(MAX_BODY + 1))
        elif args.file:
            body = decode(Path(args.file).read_bytes())
        else:
            body = {}
        reply = post(args.port, args.route, body, token)
        print(encode(reply))
        if not reply["ok"]:
            raise SystemExit(2)
    except (OSError, ValueError) as error:
        raise SystemExit("请求失败，请检查服务、密钥和输入格式。" + str(error)) from None
if __name__ == "__main__":
    main()
