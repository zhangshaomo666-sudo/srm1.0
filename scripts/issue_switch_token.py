"""Local PIN-authorized SRM token administration."""

import argparse
from http.client import HTTPException
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from skill.srm_query import CliError, NoRedirects, integer_between, validate_api_base


def local_settings(explicit_base):
    pin_names = ("DEMO_SWITCH_PIN", "SRM_DEMO_SWITCH_PIN")
    pin = next((os.environ[key] for key in pin_names if key in os.environ), None)
    base = explicit_base or os.environ.get("SRM_API_BASE")
    if base is None or pin is None:
        file = dotenv_values(ROOT / "backend" / ".env", verbose=False, interpolate=False)
        if pin is None:
            pin = next((file[key] for key in pin_names if key in file), None)
        if base is None:
            port = os.environ.get("SRM_PORT", file.get("SRM_PORT") or "8001")
            base = file.get("SRM_API_BASE") or f"http://127.0.0.1:{port}"
    if not pin or not pin.strip() or len(pin) > 1024 or any(not 32 <= ord(c) <= 126 for c in pin):
        raise CliError("configuration_error", "请配置有效的 DEMO_SWITCH_PIN")
    base = validate_api_base(base)
    address = urlsplit(base)
    if address.scheme == "http" and address.hostname not in {"127.0.0.1", "::1", "localhost"}:
        raise CliError("configuration_error", "非本机令牌管理地址须使用 HTTPS")
    return base, pin


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", help="SRM 根地址，默认从本地配置读取或连接 127.0.0.1:8001")
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue")
    issue.add_argument("--target", required=True, metavar="EMPxxx")
    issue.add_argument("--reason", required=True)
    issue.add_argument("--ttl", type=integer_between(1, 60), metavar="MINUTES")
    revoke = commands.add_parser("revoke")
    selector = revoke.add_mutually_exclusive_group(required=True)
    selector.add_argument("--token-id", type=integer_between(1, 9223372036854775807))
    selector.add_argument("--token")
    args = parser.parse_args()
    try:
        base, pin = local_settings(args.api_base)
        path = "/api/demo/switch-tokens"
        if args.command == "issue":
            payload = {"target_user_id": args.target, "reason": args.reason}
            if args.ttl is not None:
                payload["ttl_minutes"] = args.ttl
            fields = ("token", "token_id", "target_user_id", "expires_at")
        else:
            path += "/revoke"
            payload = {"token_id": args.token_id} if args.token_id is not None else {"token": args.token}
            fields = ("token_id", "revoked_at")
        request = Request(base + path, method="POST", data=json.dumps(payload).encode("utf-8"),
                          headers={"X-Demo-Switch-Pin": pin, "Content-Type": "application/json"})
        with build_opener(ProxyHandler({}), NoRedirects()).open(request, timeout=15) as response:
            result = json.loads(response.read(16 * 1024).decode("utf-8"))
        output = {key: result[key] for key in fields}
        if any(isinstance(value, str) and value == pin for value in output.values()):
            raise ValueError("invalid credential response")
        print(json.dumps(output, ensure_ascii=False))
        return 0
    except CliError as error:
        print(error.message, file=sys.stderr)
    except HTTPError as error:
        print(f"SRM 令牌操作失败（HTTP {error.code}）", file=sys.stderr)
        error.close()
    except (URLError, OSError, HTTPException, ValueError, TypeError, KeyError):
        print("SRM 令牌操作未确认，请核实服务与结果", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
