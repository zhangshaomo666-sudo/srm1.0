#!/usr/bin/env python3
"""Portable SRM HTTP CLI; Python 3.11+, no third-party dependencies.

The server remains the source of truth for access control and redaction.
This script never reads local databases, imports backend code, or retries writes.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import socket
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_API_BASE = "http://127.0.0.1:8001"
DEFAULT_DEMO_USER_ID = "EMP008"
MAX_CONFIG_BYTES = 64 * 1024
MAX_ID = 9223372036854775807
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_ALL_PAGES = 10000
SUPPLIER_FIELDS = ("supplier_name", "supplier_type", "sub_category", "grade", "stage", "contact_name",
                   "contact_info", "source_channel", "lead_time_days", "payment_terms", "estimated_annual_amount",
                   "qualification_expire_at", "next_followup_at", "remark", "extra_fields")
ITEM_FIELDS = ("sku_code", "item_name", "spec", "available_stock", "moq", "lead_time_days",
               "completion_time_metric", "unit_cost", "status")


class CliError(Exception):
    def __init__(self, code: str, message: str, status: int | None = None):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


def write_json(value: Any, stream) -> None:
    print(json.dumps(value, ensure_ascii=False, allow_nan=False), file=stream)


def error_json(error: CliError, request_user_id: str | None = None) -> dict:
    detail = {"code": error.code, "message": error.message}
    if error.status is not None:
        detail["status"] = error.status
    result = {"error": detail}
    if request_user_id is not None:
        result["request_user_id"] = request_user_id
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        write_json(error_json(CliError("invalid_arguments", message)), sys.stderr)
        raise SystemExit(2)


def integer_between(low: int, high: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError("必须为整数") from exc
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"必须介于 {low} 与 {high} 之间")
        return number
    return parse


def text_between(low: int, high: int):
    def parse(value: str) -> str:
        result = value.strip()
        if not low <= len(result) <= high:
            raise argparse.ArgumentTypeError(f"文本长度必须介于 {low} 与 {high} 之间")
        return result
    return parse


def parse_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("超时必须为秒数") from exc
    if not math.isfinite(timeout) or not 0 < timeout <= 120:
        raise argparse.ArgumentTypeError("超时必须大于 0 且不超过 120 秒")
    return timeout


def parse_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise argparse.ArgumentTypeError("日期格式必须为 YYYY-MM-DD") from exc


def parse_datetime(value: str) -> str:
    try:
        # Preserve an explicit timezone; naive dates use the server's UTC contract.
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    except ValueError as exc:
        raise argparse.ArgumentTypeError("时间必须为 ISO 8601 日期时间") from exc


def validate_identity(value: str) -> str:
    if not isinstance(value, str):
        raise CliError("configuration_error", "员工身份必须为字符串工号或本地数字 ID")
    identity = value.strip()
    if not identity or len(identity) > 30 or any(ord(c) < 33 or ord(c) > 126 for c in identity):
        raise CliError("configuration_error", "员工身份必须为不含空白的 ASCII 工号或本地数字 ID")
    if identity.isdigit() and not 0 < int(identity) <= MAX_ID:
        raise CliError("configuration_error", "员工数字 ID 超出有效范围")
    return identity


def validate_api_base(value: str) -> str:
    if not isinstance(value, str):
        raise CliError("configuration_error", "SRM API 地址必须为字符串")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise CliError("configuration_error", "SRM API 地址不可包含控制字符")
    value = value.strip()
    try:
        parsed = urlsplit(value)
        port = parsed.port
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or "?" in value or "#" in value
                or any(char.isspace() for char in value)
                or (port is not None and not 1 <= port <= 65535)):
            raise ValueError("invalid URL")
        value.encode("ascii")
    except (ValueError, UnicodeError) as exc:
        raise CliError("configuration_error", "SRM API 地址须为不含账号、查询或片段的 HTTP(S) 地址") from exc
    return value.rstrip("/")


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward an employee identity to another URL, even on the same host.
        return None


def reject_json_constant(_value: str):
    raise ValueError("non-finite JSON number")


def load_local_config() -> dict:
    config_path = Path(__file__).resolve().with_name("config.json")
    try:
        with config_path.open("rb") as config_file:
            raw = config_file.read(MAX_CONFIG_BYTES + 1)
        if len(raw) > MAX_CONFIG_BYTES:
            raise ValueError("configuration too large")
        config = json.loads(raw.decode("utf-8-sig"), parse_constant=reject_json_constant)
        if not isinstance(config, dict):
            raise ValueError("configuration must be an object")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise CliError("configuration_error", "脚本同级的 config.json 必须是可读取的 UTF-8 JSON 对象，大小不超过 64 KiB") from exc
    return config


class SrmClient:
    def __init__(self, api_base: str, user_id: str, timeout: float, switch_token: str | None):
        self.api_base = validate_api_base(api_base)
        self.user_id = validate_identity(user_id)
        self.switch_token = switch_token
        self.authentication = {}
        self.timeout = timeout
        self.opener = build_opener(NoRedirects())

    def check_credentials(self):
        if self.user_id != DEFAULT_DEMO_USER_ID and not self.switch_token:
            raise CliError("switch_token_required", "切换到非默认工号需要 SRM 短时令牌，请提供 --switch-token", 403)
        if self.switch_token and (len(self.switch_token) > 128 or any(not 33 <= ord(c) <= 126 for c in self.switch_token)):
            raise CliError("invalid_switch_token", "SRM 短时令牌格式无效")

    def read_authentication(self, headers):
        self.authentication = {}
        mode = headers.get("X-SRM-Auth-Mode")
        if mode == "default":
            self.authentication = {"authentication_method": "default"}
        elif mode == "switch_token":
            token_id = headers.get("X-SRM-Switch-Token-Id", "")
            if token_id.isascii() and token_id.isdigit() and len(token_id) <= 19 and 0 < int(token_id) <= MAX_ID:
                self.authentication = {"authentication_method": "switch_token", "token_id": int(token_id)}

    def request(self, method: str, path: str, params: dict | None = None, payload: dict | None = None):
        # Commands construct paths from fixed endpoints and validated IDs.
        self.authentication = {}
        url = self.api_base + path
        values = {key: (str(value).lower() if isinstance(value, bool) else value)
                  for key, value in (params or {}).items() if value is not None}
        if values:
            url += "?" + urlencode(values, doseq=True)
        headers = {"X-User-Id": self.user_id, "X-Client-Source": "ai_skill", "Accept": "application/json"}
        if self.switch_token:
            headers["X-Demo-Switch-Token"] = self.switch_token
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                self.read_authentication(response.headers)
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise CliError("invalid_response", "SRM 响应过大，请缩小筛选范围")
                try:
                    declared_length = int(response.headers.get("Content-Length", ""))
                except ValueError:
                    declared_length = -1
                if declared_length > MAX_RESPONSE_BYTES:
                    raise CliError("invalid_response", "SRM 响应过大，请缩小筛选范围")
                if declared_length >= 0 and len(raw) < declared_length:
                    raise CliError("connection_error", "SRM 响应传输中断；写入未自动重试，请先核实结果")
                try:
                    decoded = json.loads(raw.decode("utf-8"), parse_constant=reject_json_constant)
                except (UnicodeError, ValueError, RecursionError) as exc:
                    raise CliError("invalid_response", "SRM 未返回有效 UTF-8 JSON") from exc
                if not isinstance(decoded, (dict, list)):
                    raise CliError("invalid_response", "SRM 返回的 JSON 结构无效")
                return decoded
        except HTTPError as exc:
            self.read_authentication(exc.headers)
            if 300 <= exc.code < 400:
                message = "SRM 返回重定向；为保护员工身份，CLI 不会跟随重定向"
                code = "redirect_refused"
            elif exc.code == 403 and exc.headers.get("X-SRM-Switch-Rejected") == "1":
                code = "switch_token_rejected"
                message = "SRM 拒绝短时令牌，请核对目标工号与有效期"
            else:
                code = "http_error"
                message = {401: "员工身份无效或演示认证已关闭", 403: "当前员工无此操作权限",
                           404: "供应商不存在或当前员工不可见", 409: "数据冲突，请核对后重试",
                           422: "请求字段不符合 SRM 接口要求"}.get(exc.code, "SRM HTTP 请求失败")
            # Do not echo arbitrary error bodies, URLs, headers, or submitted text.
            exc.close()
            raise CliError(code, message, exc.code) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise CliError("timeout", "SRM 请求超时；写入未自动重试，请先核实结果") from exc
        except (URLError, OSError, ValueError, HTTPException) as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise CliError("timeout", "SRM 请求超时；写入未自动重试，请先核实结果") from exc
            raise CliError("connection_error", "无法连接 SRM 服务，请检查服务地址、网络和证书") from exc


def page_result(data, expected_page: int, expected_size: int) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise CliError("invalid_response", "SRM 分页响应缺少 items")
    for key in ("total", "page", "page_size"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < (0 if key == "total" else 1):
            raise CliError("invalid_response", "SRM 分页响应参数无效")
    if not all(isinstance(row, dict) for row in data["items"]):
        raise CliError("invalid_response", "SRM 分页记录格式无效")
    if data["page"] != expected_page or data["page_size"] != expected_size:
        raise CliError("invalid_response", "SRM 返回了错误的分页范围")
    identities = [row.get("id") for row in data["items"]]
    if any(isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_ID for value in identities):
        raise CliError("invalid_response", "SRM 分页记录 ID 无效")
    if len(set(identities)) != len(identities):
        raise CliError("invalid_response", "SRM 分页包含重复记录")
    if len(identities) > expected_size or len(identities) > data["total"]:
        raise CliError("invalid_response", "SRM 分页数量与总数不符")
    return data


def fetch_pages(client: SrmClient, path: str, params: dict, fetch_all: bool = False) -> dict:
    page_size = params.get("page_size", 20)
    initial = page_result(client.request("GET", path, params), params.get("page", 1), page_size)
    if not fetch_all:
        return initial
    if params.get("page", 1) != 1:
        raise CliError("invalid_arguments", "--all 必须从第 1 页开始")
    initial_total = initial["total"]
    pages = max(1, (initial_total + page_size - 1) // page_size)
    if pages > MAX_ALL_PAGES:
        raise CliError("result_limit", "匹配结果过多，请缩小筛选范围或手动分页")
    items = list(initial["items"])
    seen = {row["id"] for row in items}
    for page in range(2, pages + 1):
        response = page_result(client.request("GET", path, {**params, "page": page}), page, page_size)
        if response["total"] != initial_total:
            raise CliError("result_changed", "分页期间数据总数发生变化，请重新查询")
        identities = {row["id"] for row in response["items"]}
        if seen & identities:
            raise CliError("result_changed", "分页期间出现重复记录，请重新查询")
        seen.update(identities)
        items.extend(response["items"])
    if len(items) != initial_total:
        raise CliError("invalid_response", "SRM 分页数据不完整，请重新查询")
    return {**initial, "items": items, "all_pages": True, "pages_fetched": pages}


def supplier_detail(client: SrmClient, args):
    supplier_id = args.supplier_id
    if supplier_id is None:
        term = args.code if args.code is not None else args.name
        key = "supplier_code" if args.code is not None else "supplier_name"
        data = fetch_pages(client, "/api/suppliers", {"keyword": term, "page": 1, "page_size": 100}, True)
        matches = [row for row in data["items"] if row.get(key) == term]
        if not matches:
            raise CliError("not_found", "未找到精确匹配且当前员工可见的供应商")
        if len(matches) != 1:
            raise CliError("ambiguous", "存在多个同名供应商，请使用唯一业务编码或本地 ID 查询")
        supplier_id = matches[0].get("id")
        if isinstance(supplier_id, bool) or not isinstance(supplier_id, int) or not 0 < supplier_id <= MAX_ID:
            raise CliError("invalid_response", "SRM 返回的供应商 ID 无效")
    data = client.request("GET", f"/api/suppliers/{supplier_id}")
    if not isinstance(data, dict):
        raise CliError("invalid_response", "SRM 详情结构无效")
    if "followups" in data:
        if not isinstance(data["followups"], list) or not all(isinstance(row, dict) for row in data["followups"]):
            raise CliError("invalid_response", "SRM 跟进记录格式无效")
        # The backend already orders by communication time; do not synthesize hidden data.
        data["followups"] = data["followups"][:5]
    return data


def audit_logs(client: SrmClient, args):
    data = fetch_pages(client, "/api/audit-logs", {
        "page": args.page, "page_size": args.limit, "days": args.days, "action": args.action,
    })
    if client.authentication.get("authentication_method") != "switch_token":
        raise CliError("switch_token_required", "SRM 未确认审计查询使用了有效的短时切换令牌", 403)
    fields = ("id", "created_at", "user_id", "client_source", "action", "target_type",
              "target_id", "department_id", "switch_token_id")
    items = []
    for row in data["items"]:
        diff = row.get("changes_json")
        if not isinstance(diff, dict):
            raise CliError("invalid_response", "SRM 审计记录缺少字段变更明细")
        # Audit values can contain both commercial data and arbitrary free text.
        items.append({**{field: row[field] for field in fields if field in row},
                      "changed_fields": sorted(diff)})
    return {"items": items, "total": data["total"], "page": data["page"], "page_size": data["page_size"]}


def catalog_query(args):
    return {key: [part for group in value for part in group] if isinstance(value, list) else value
            for key in ("supplier_type", "sub_category", "stage", "qualification_status", "item_status", "owner_id", "grade", "pool")
            if (value := getattr(args, key)) is not None}


def product_schema(client):
    data = client.request("GET", "/api/meta/schema")
    if not isinstance(data, dict) or not isinstance(data.get("stages"), list) or not isinstance(data.get("dictionaries"), list):
        raise CliError("invalid_response", "SRM 元数据格式无效")
    return data


def execute(client: SrmClient, args):
    if args.command == "get-schema":
        return product_schema(client)
    if args.command == "search-suppliers":
        return fetch_pages(client, "/api/suppliers", {
            **catalog_query(args), "keyword": args.keyword,
            "page": args.page, "page_size": args.page_size,
        }, args.all)
    if args.command == "check-inventory":
        return fetch_pages(client, "/api/suppliers/inventory", {
            **catalog_query(args), "sku": args.sku, "keyword": args.keyword, "only_qualified": args.only_qualified,
            "page": args.page, "page_size": args.page_size,
        }, args.all)
    if args.command == "get-supplier-detail":
        return supplier_detail(client, args)
    if args.command == "get-supplier-alerts":
        return client.request("GET", "/api/suppliers/alerts", {"expire_days": args.expire_days})
    if args.command == "get-supplier-summary":
        data = client.request("GET", "/api/suppliers/summary")
        if args.dimension is not None:
            if not isinstance(data, dict) or f"by_{args.dimension}" not in data:
                raise CliError("invalid_response", "SRM 看板缺少请求的统计维度")
            data = {**data, "dimension": args.dimension, "distribution": data[f"by_{args.dimension}"]}
        return data
    if args.command == "audit-logs":
        return audit_logs(client, args)
    if args.command == "add-supplier-followup":
        payload = {"followup_method": args.method, "content": args.content, "result": args.result}
        for field in ("followup_date", "next_plan", "next_followup_at", "stage_after"):
            if getattr(args, field) is not None:
                payload[field] = getattr(args, field)
        return client.request("POST", f"/api/suppliers/{args.supplier_id}/followups", payload=payload)
    if args.command == "update-supplier-stage":
        return client.request("POST", f"/api/suppliers/{args.supplier_id}/stage", payload={"stage": args.stage})
    if args.command == "create-supplier":
        payload = write_fields(args, (*SUPPLIER_FIELDS, "owner_id"))
        duplicate = client.request("GET", "/api/suppliers/duplicates", {
            "supplier_name": payload["supplier_name"], "contact_info": payload["contact_info"],
        })
        if (not isinstance(duplicate, dict) or not isinstance(duplicate.get("matches"), list)
                or not isinstance(duplicate.get("restricted_match"), bool)):
            raise CliError("invalid_response", "SRM 查重响应格式无效，未提交建档")
        if duplicate["matches"] or duplicate["restricted_match"]:
            raise CliError("duplicate_supplier", "可能存在重复档案，请核对后再提交", 409)
        if not args.confirm:
            return {"confirmation_required": True, "message": "查重未命中，确认档案内容后以 --confirm 提交"}
        return client.request("POST", "/api/suppliers", payload=payload)
    if args.command == "edit-supplier":
        return client.request("PATCH", f"/api/suppliers/{args.supplier_id}", payload=write_fields(args, SUPPLIER_FIELDS))
    if args.command in {"add-supplier-item", "edit-supplier-item"}:
        path = f"/api/suppliers/{args.supplier_id}/items"
        payload = write_fields(args, ITEM_FIELDS)
        if args.command == "edit-supplier-item":
            return client.request("PATCH", f"{path}/{args.item_id}", payload=payload)
        return client.request("POST", path, payload=payload)
    raise CliError("invalid_arguments", "未知命令")


def write_fields(args, fields):
    payload = {field: getattr(args, field) for field in fields if hasattr(args, field)}
    if not payload:
        raise CliError("invalid_arguments", "请至少指定一个要保存的字段")
    return payload


def present_catalog_timing(value):
    if isinstance(value, list):
        return [present_catalog_timing(row) for row in value]
    if not isinstance(value, dict):
        return value
    result = {key: field if key == "extra_fields" else present_catalog_timing(field) for key, field in value.items()}
    if result.get("timing_mode") == "metric":
        result.pop("lead_time_days", None)
    elif result.get("timing_mode") == "days":
        result.pop("completion_time_metric", None)
    return result


def parse_extra_fields(value):
    try:
        data = json.loads(value, parse_constant=reject_json_constant)
    except ValueError:
        raise argparse.ArgumentTypeError("扩展字段须为 JSON 对象") from None
    if not isinstance(data, dict) or len(data) > 32:
        raise argparse.ArgumentTypeError("扩展字段须为最多 32 项的 JSON 对象")
    return data


def supplier_write_options(command, *, creating=False):
    command.add_argument("--name", dest="supplier_name", required=creating, type=text_between(1, 200))
    command.add_argument("--type", dest="supplier_type", required=creating, type=text_between(1, 100))
    category = command.add_mutually_exclusive_group()
    category.add_argument("--sub-category", type=text_between(1, 100))
    category.add_argument("--clear-sub-category", dest="sub_category", action="store_const", const=None)
    command.add_argument("--grade", type=text_between(1, 100))
    command.add_argument("--stage", type=text_between(1, 100))
    command.add_argument("--contact-name", required=creating, type=text_between(1, 100))
    command.add_argument("--contact-info", required=creating, type=text_between(1, 200))
    command.add_argument("--source-channel", required=creating, type=text_between(1, 100))
    command.add_argument("--lead-time-days", type=integer_between(1, 36500))
    command.add_argument("--payment-terms", type=text_between(0, 300))
    command.add_argument("--estimated-annual-amount")
    command.add_argument("--qualification-expire-at", type=parse_date)
    command.add_argument("--next-followup-at", type=parse_date)
    command.add_argument("--remark", type=text_between(0, 10000))
    command.add_argument("--extra-fields", type=parse_extra_fields, help="模板扩展字段 JSON 对象，null 清空对应字段")


def item_write_options(command, *, creating=False):
    command.add_argument("--supplier-id", type=integer_between(1, MAX_ID), required=True)
    command.add_argument("--sku", dest="sku_code", required=creating, type=text_between(5, 60))
    command.add_argument("--name", dest="item_name", required=creating, type=text_between(1, 200))
    command.add_argument("--spec", type=text_between(0, 300))
    command.add_argument("--available-stock", type=integer_between(0, MAX_ID))
    command.add_argument("--moq", type=integer_between(1, MAX_ID))
    command.add_argument("--lead-time-days", type=integer_between(1, 36500), help="类别要求数值时填写交付时效（天）")
    metric = command.add_mutually_exclusive_group()
    metric.add_argument("--completion-time-metric", type=text_between(1, 200), help="类别要求文本时填写完成时间指标")
    metric.add_argument("--clear-completion-time-metric", dest="completion_time_metric", action="store_const", const=None)
    command.add_argument("--unit-cost")
    command.add_argument("--status", type=text_between(1, 100))


def catalog_options(command):
    def many(parse):
        return lambda value: [parse(part.strip()) for part in value.split(",")]

    command.add_argument("--type", dest="supplier_type", action="append", type=many(text_between(1, 100)))
    command.add_argument("--sub-category", action="append", type=many(text_between(1, 100)))
    command.add_argument("--stage", action="append", type=many(text_between(1, 100)))
    command.add_argument("--qualification-status", action="append", type=many(text_between(1, 100)))
    command.add_argument("--item-status", action="append", type=many(text_between(1, 100)))
    command.add_argument("--owner-id", action="append", type=many(integer_between(1, MAX_ID)))
    command.add_argument("--grade", action="append", type=many(text_between(1, 100)))
    command.add_argument("--pool", type=text_between(1, 100))


def build_parser() -> Parser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--api-base", default=argparse.SUPPRESS,
                        help="SRM 服务根地址；依次读取 SRM_API_BASE、config.json 或本机 8001")
    common.add_argument("--user-id", default=argparse.SUPPRESS,
                        help="已确认的员工工号/本地 ID；依次读取 SRM_USER_ID、config.json 或只读服务身份 EMP008")
    common.add_argument("--switch-token", default=argparse.SUPPRESS, metavar="TOKEN",
                        help="SRM 短时切换令牌；优先于 SRM_SWITCH_TOKEN")
    common.add_argument("--timeout", type=parse_timeout, default=argparse.SUPPRESS,
                        help="HTTP 超时秒数，默认 15，最大 120")
    parser = Parser(description="独立 SRM HTTP CLI，所有请求固定使用 ai_skill 来源", parents=[common])
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, help_text: str, **kwargs):
        return commands.add_parser(name, help=help_text, parents=[common], **kwargs)

    def pagination(command_parser):
        command_parser.add_argument("--page", type=integer_between(1, 1000000), default=1)
        command_parser.add_argument("--page-size", type=integer_between(1, 100), default=20)
        command_parser.add_argument("--all", action="store_true", help="读取所有分页；须从第 1 页开始")

    command("get-schema", "读取当前 SRM 模板、启用功能、字典和权限")

    search = command("search-suppliers", "按权限检索供应商")
    search.add_argument("--keyword", type=text_between(1, 200))
    catalog_options(search)
    pagination(search)

    inventory = command("check-inventory", "按 SKU 或品名查参考库存与交期")
    selector = inventory.add_mutually_exclusive_group(required=True)
    selector.add_argument("--sku", type=text_between(1, 80))
    selector.add_argument("--keyword", type=text_between(1, 200))
    qualification = inventory.add_mutually_exclusive_group()
    qualification.add_argument("--only-qualified", dest="only_qualified", action="store_true",
                               help="仅合格准入且未暂停供货")
    qualification.add_argument("--all-stages", dest="only_qualified", action="store_false",
                               help="保留所有合作阶段（默认）")
    inventory.set_defaults(only_qualified=False)
    catalog_options(inventory)
    pagination(inventory)

    detail = command("get-supplier-detail", "精确查唯一供应商，最多返回最近五条跟进")
    selector = detail.add_mutually_exclusive_group(required=True)
    selector.add_argument("--code", type=text_between(1, 200))
    selector.add_argument("--name", type=text_between(1, 200))
    selector.add_argument("--supplier-id", type=integer_between(1, MAX_ID))

    alerts = command("get-supplier-alerts", "查询可见供应商预警")
    alerts.add_argument("--expire-days", type=integer_between(0, 365), help="省略时使用当前模板规则")

    summary = command("get-supplier-summary", "查询后端授权的看板汇总")
    summary.add_argument("--dimension", choices=("type", "stage", "grade"))

    audit = command("audit-logs", "只读查询授权范围内的审计日志")
    audit.add_argument("--days", type=integer_between(1, 3650), help="最近 N 个 UTC 自然日，含当天")
    audit.add_argument("--action", type=text_between(1, 60), help="精确匹配操作类型，例如 update")
    audit.add_argument("--page", type=integer_between(1, 1000000), default=1)
    audit.add_argument("--limit", "--page-size", type=integer_between(1, 100), default=20,
                       help="每页条数，默认 20，最多 100")

    followup = command("add-supplier-followup", "追加考察/沟通记录")
    followup.add_argument("--supplier-id", type=integer_between(1, MAX_ID), required=True)
    followup.add_argument("--method", type=text_between(1, 100), required=True)
    followup.add_argument("--content", type=text_between(1, 20000), required=True)
    followup.add_argument("--result", type=text_between(1, 100), required=True)
    followup.add_argument("--followup-date", type=parse_datetime)
    followup.add_argument("--next-plan", type=text_between(1, 500))
    followup.add_argument("--next-followup-at", type=parse_date)
    followup.add_argument("--stage-after", type=text_between(1, 100))

    stage = command("update-supplier-stage", "更新常规合作阶段，禁止冻结停用")
    stage.add_argument("--supplier-id", type=integer_between(1, MAX_ID), required=True)
    stage.add_argument("--stage", type=text_between(1, 100), required=True)

    create = command("create-supplier", "查重新建供应商，提交须显式确认", argument_default=argparse.SUPPRESS)
    supplier_write_options(create, creating=True)
    create.add_argument("--owner-id", type=integer_between(1, MAX_ID), default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)
    create.add_argument("--confirm", action="store_true", default=False)
    edit = command("edit-supplier", "按白名单更新供应商基础档案", argument_default=argparse.SUPPRESS)
    edit.add_argument("--supplier-id", type=integer_between(1, MAX_ID), required=True)
    supplier_write_options(edit)
    item_write_options(command("add-supplier-item", "新增供货物料或服务", argument_default=argparse.SUPPRESS), creating=True)
    edit_item = command("edit-supplier-item", "编辑供货物料或服务", argument_default=argparse.SUPPRESS)
    item_write_options(edit_item)
    edit_item.add_argument("--item-id", type=integer_between(1, MAX_ID), required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    # UTF-8 output stays machine-readable under Windows and from any directory.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="strict")
    args = build_parser().parse_args(argv)
    client = None
    try:
        if getattr(args, "all", False) and args.page != 1:
            raise CliError("invalid_arguments", "--all 必须从第 1 页开始")
        api_base = getattr(args, "api_base", os.environ.get("SRM_API_BASE"))
        user_id = getattr(args, "user_id", os.environ.get("SRM_USER_ID"))
        if api_base is None or user_id is None:
            config = load_local_config()
            if api_base is None:
                api_base = config.get("api_base_url", DEFAULT_API_BASE)
            if user_id is None:
                user_id = config.get("default_user_id")
                if user_id is None:
                    user_id = DEFAULT_DEMO_USER_ID
        switch_token = getattr(args, "switch_token", os.environ.get("SRM_SWITCH_TOKEN"))
        client = SrmClient(api_base, user_id, getattr(args, "timeout", 15.0), switch_token)
        client.check_credentials()
        result = execute(client, args)
        if isinstance(result, list):
            result = {"items": result}
        output = present_catalog_timing(result)
        output.pop("authentication_method", None)
        output.pop("token_id", None)
        write_json({**output, "request_user_id": client.user_id, **client.authentication}, sys.stdout)
        return 0
    except CliError as exc:
        details = error_json(exc, client.user_id if client is not None else None)
        write_json({**details, **(client.authentication if client else {})}, sys.stderr)
        return 2 if exc.code == "invalid_arguments" else 1
    except BrokenPipeError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
