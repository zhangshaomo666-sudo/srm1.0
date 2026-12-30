"""Exercise the portable CLI over real HTTP, including role and wire contracts.

All writes use an ephemeral port and a temporary database. The user's running
SRM service and the demonstration database are never touched by this suite.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from sqlalchemy import select
import uvicorn

from backend.core.config import Settings
from backend.app import create_app
from backend.models import AuditLog, Supplier, SupplierFollowup
from backend.seed_data import seed_database
from backend.services.switch_tokens import issue


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "skill" / "srm_query.py"
SENSITIVE = {"unit_cost", "payment_terms", "estimated_annual_amount", "contact_info", "remark", "support_detail"}
ISSUER_TEST_PIN = "srm-cli-test-only-5234"


class LiveApiURL(str):
    pass


def business_audits():
    return select(AuditLog).where(AuditLog.target_type != "demo_switch_token").order_by(AuditLog.id)


@pytest.fixture
def live_srm(tmp_path):
    app = create_app(Settings(_env_file=None, port=8001, ai_role_switch_strict=True, demo_switch_pin=ISSUER_TEST_PIN,
                              database_url=f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"))
    requests = []

    @app.middleware("http")
    async def observe_request(request, call_next):
        requests.append({"method": request.method, "path": request.url.path,
                         "query": dict(request.query_params), "headers": dict(request.headers)})
        return await call_next(request)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                          log_level="error", access_log=False, timeout_graceful_shutdown=2))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started, "temporary SRM server did not start"
        url = LiveApiURL(f"http://127.0.0.1:{port}")
        with app.state.session_factory() as session:
            seed_database(session)
            url.tokens = {user: issue(session, user, "CLI 回归", 15)["token"]
                          for user in ("EMP002", "EMP003", "EMP004", "EMP005", "EMP006", "EMP010", "EMP011")}
            session.commit()
        yield {"url": url, "app": app,
               "requests": requests, "cwd": tmp_path}
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive(), "temporary SRM server did not stop"


def run_cli(args, *, url=None, user="EMP003", cwd=None, environment=None, script=CLI, python_args=()):
    env = os.environ.copy()
    env.pop("SRM_API_BASE", None)
    env.pop("SRM_USER_ID", None)
    env.pop("SRM_SWITCH_TOKEN", None)
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if url is not None:
        env["SRM_API_BASE"] = url
    if user is not None:
        env["SRM_USER_ID"] = user
        if user != "EMP008":
            env["SRM_SWITCH_TOKEN"] = getattr(url, "tokens", {}).get(user, "http-test-placeholder")
    if environment:
        env.update(environment)
    # A copy can use an adjacent fixture config without opening the real user's local config.
    with TemporaryDirectory(prefix="srm-test-cli-") as temporary:
        if script == CLI:
            isolated = Path(temporary) / CLI.name
            isolated.write_bytes(CLI.read_bytes())
            script = isolated
        return subprocess.run([sys.executable, *python_args, str(script), *args], env=env, cwd=cwd,
                              capture_output=True, text=True, encoding="utf-8", timeout=15)


def success(process):
    assert process.returncode == 0, process.stderr
    assert process.stderr == ""
    return json.loads(process.stdout)


def failure(process, *, status=None):
    assert process.returncode == 1, (process.returncode, process.stdout, process.stderr)
    assert process.stdout == ""
    error = json.loads(process.stderr)["error"]
    if status is not None:
        assert error["status"] == status
    return error


def assert_masked(value):
    if isinstance(value, dict):
        assert not SENSITIVE.intersection(value), value
        for child in value.values():
            assert_masked(child)
    elif isinstance(value, list):
        for child in value:
            assert_masked(child)


@pytest.mark.parametrize("user,can_see_cost", [("EMP003", True), ("EMP008", False)])
def test_inventory_cli_real_http_roles(live_srm, user, can_see_cost):
    data = success(run_cli(["check-inventory", "--sku", "SKU-A100", "--only-qualified",
                            "--page-size", "100"], url=live_srm["url"], user=user, cwd=live_srm["cwd"]))
    assert data["items"]
    assert data["request_user_id"] == user
    for row in data["items"]:
        assert row["sku_code"] == "SKU-A100"
        assert row["stage"] == "合格准入"
        assert {"supplier_name", "available_stock", "moq"} <= row.keys()
        if row["supplier_type"] == "服务外包":
            assert "completion_time_metric" in row and "lead_time_days" not in row
        else:
            assert "lead_time_days" in row and "completion_time_metric" not in row
        assert ("unit_cost" in row) is can_see_cost
    if not can_see_cost:
        assert_masked(data)
    assert live_srm["requests"]
    assert all(r["headers"]["x-client-source"] == "ai_skill" for r in live_srm["requests"])
    assert all(r["headers"]["x-user-id"] == user for r in live_srm["requests"])


def test_inventory_keyword_and_pagination(live_srm):
    data = success(run_cli(["check-inventory", "--keyword", "标准组件", "--page-size", "2", "--all"],
                           url=live_srm["url"], user="EMP008"))
    assert len(data["items"]) == data["total"] == 150
    assert all("标准组件" in row["item_name"] for row in data["items"])
    assert len({r["id"] for r in data["items"]}) == 150
    assert [row["query"]["page"] for row in live_srm["requests"]] == [str(page) for page in range(1, 76)]
    assert_masked(data)


def test_search_filters_are_encoded_and_sent_without_widening_scope(live_srm):
    data = success(run_cli(["search-suppliers", "--keyword", "华东恒瑞", "--type", "原材料",
                            "--stage", "合格准入", "--grade", "A级核心", "--page-size", "1"],
                           url=live_srm["url"], user="EMP004"))
    assert data["items"][0]["supplier_code"] == "SUP-2026-0001"
    query = live_srm["requests"][-1]["query"]
    assert query["supplier_type"] == "原材料"
    assert query["keyword"] == "华东恒瑞"
    assert query["stage"] == "合格准入"
    assert query["grade"] == "A级核心"


def test_v2_cli_multiselect_and_pool_filters(live_srm):
    url = live_srm["url"]
    schema = success(run_cli(["get-schema"], url=url, user="EMP008"))
    qual_names = {entry["code"]: entry["name"] for entry in schema["dictionaries"] if entry["dict_type"] == "qualification_status"}
    item_status_names = {entry["code"]: entry["name"] for entry in schema["dictionaries"] if entry["dict_type"] == "item_status"}
    rows = success(run_cli(["search-suppliers", "--pool", "admission", "--type", "原材料,硬件设备",
                            "--stage", "资质初审", "--stage", "打样评测", "--qualification-status", "valid,expiring",
                            "--all"], url=url, user="EMP011"))["items"]
    assert rows and {row["supplier_type"] for row in rows} <= {"原材料", "硬件设备"}
    assert {row["stage"] for row in rows} <= {"资质初审", "打样评测"}
    assert {row["qualification_status"] for row in rows} <= {"valid", "expiring"}
    assert all(row["qualification_status_label"] == qual_names[row["qualification_status"]] for row in rows)
    # Default read-only EMP008 also receives public *_label fields without leaking internal fields
    readonly_rows = success(run_cli(["search-suppliers", "--page-size", "5"], url=url, user="EMP008"))["items"]
    assert readonly_rows and all(
        row["qualification_status_label"] == qual_names[row["qualification_status"]]
        and "source_channel_label" not in row and "department_label" not in row
        for row in readonly_rows
    )
    items = success(run_cli(["check-inventory", "--sku", "SKU-A100", "--pool", "qualified",
                             "--item-status", "正常供货,紧张预警", "--all"], url=url, user="EMP011"))["items"]
    assert items and all(
        row["stage"] == "合格准入"
        and row["status"] != "暂停供货"
        and row["status_label"] == item_status_names[row["status"]]
        and row["qualification_status_label"] == qual_names[row["qualification_status"]]
        for row in items
    )
    summary_data = success(run_cli(["get-supplier-summary", "--dimension", "type"], url=url, user="EMP003"))
    assert summary_data["labels"]["qualification_status"] == qual_names
    failure(run_cli(["search-suppliers", "--stage", "初次寻源"], url=url), status=422)


def test_cli_aligns_with_installed_general_schema(live_srm):
    from backend.core.product import read_template
    from backend.core.template_install import install_template

    template = read_template(ROOT / "templates" / "general_srm.yaml")
    install_template(live_srm["app"].state.engine, template)
    url = live_srm["url"]
    schema = success(run_cli(["get-schema"], url=url))
    assert schema["template_code"] == "general_srm"
    assert schema["role_policy"]["code"] == "company_leader"
    assert not schema["features"]["enable_inventory_ledger"]
    rows = success(run_cli(["search-suppliers", "--stage", "资质初审,打样评测", "--pool", "admission"], url=url))
    assert rows["total"] > 0 and {row["stage"] for row in rows["items"]} <= {"资质初审", "打样评测"}
    row = success(run_cli(["create-supplier", "--name", "通用产品验收企业", "--type", "产品采购", "--contact-name", "丁宁",
                           "--contact-info", "v3-skill-general@example.invalid", "--source-channel", "内部推荐",
                           "--extra-fields", '{"vendor_ref":"EXT-101"}', "--confirm"], url=url))
    assert row["stage"] == "资质初审" and row["extra_fields"] == {"vendor_ref": "EXT-101"}
    failure(run_cli(["update-supplier-stage", "--supplier-id", str(row["id"]), "--stage", "冻结停用"], url=url), status=403)
    assert success(run_cli(["audit-logs"], url=url))["total"] > 0


def test_search_all_shares_supplier_catalog_with_sensitive_scope(live_srm):
    data = success(run_cli(["search-suppliers", "--all", "--page-size", "7"],
                           url=live_srm["url"], user="EMP004"))
    assert data["items"] and len(data["items"]) == data["total"]
    assert data["total"] == 150
    own = next(row for row in data["items"] if row["id"] == 1)
    other = next(row for row in data["items"] if row["id"] == 2)
    assert "contact_info" in own and "unit_cost" in own["items"][0]
    assert other["owner_id"] == 5
    assert_masked(other)


@pytest.mark.parametrize("selector", [["--code", "SUP-2026-0040"],
                                      ["--name", "宁浦启言运营服务有限公司"]])
def test_detail_uses_exact_identity_and_preserves_redaction(live_srm, selector):
    data = success(run_cli(["get-supplier-detail", *selector], url=live_srm["url"], user="EMP008"))
    assert data["supplier_code"] == "SUP-2026-0040"
    assert data["items"]
    assert data["sub_category"]
    assert "lead_time_days" not in data
    assert all("completion_time_metric" in row and "lead_time_days" not in row for row in data["items"])
    assert "followups" not in data
    assert_masked(data)


def test_detail_exposes_only_latest_five_followups(live_srm):
    with live_srm["app"].state.session_factory() as session:
        for position in range(3):
            session.add(SupplierFollowup(supplier_id=1, operator_id=4,
                                         followup_date=datetime.now() + timedelta(seconds=position),
                                         followup_method="电话", content=f"CLI timeline {position}", result="持续洽谈"))
        session.commit()
    data = success(run_cli(["get-supplier-detail", "--code", "SUP-2026-0001"], url=live_srm["url"]))
    assert len(data["followups"]) == 5
    dates = [row["followup_date"] for row in data["followups"]]
    assert dates == sorted(dates, reverse=True)


def test_detail_missing_and_ambiguous_do_not_choose_first(live_srm):
    failure(run_cli(["get-supplier-detail", "--name", "不存在的企业"], url=live_srm["url"]))
    with live_srm["app"].state.session_factory() as session:
        session.get(Supplier, 3).supplier_name = "完全相同名称"
        session.get(Supplier, 4).supplier_name = "完全相同名称"
        session.commit()
    failure(run_cli(["get-supplier-detail", "--name", "完全相同名称"], url=live_srm["url"]))
    assert not any(row["path"] in {"/api/suppliers/3", "/api/suppliers/4"} for row in live_srm["requests"])


def test_alerts_cli_passes_expiry_window_and_masks_sales(live_srm):
    data = success(run_cli(["get-supplier-alerts", "--expire-days", "0"],
                           url=live_srm["url"], user="EMP008"))
    assert {"overdue", "qualification_expiring", "qualification_expired", "tight_inventory"} <= data.keys()
    assert live_srm["requests"][-1]["query"]["expire_days"] == "0"
    assert_masked(data)


@pytest.mark.parametrize("dimension", ["type", "stage", "grade"])
def test_summary_cli_dimension_and_role(live_srm, dimension):
    data = success(run_cli(["get-supplier-summary", "--dimension", dimension], url=live_srm["url"]))
    assert data["dimension"] == dimension
    assert isinstance(data["distribution"], dict)
    assert sum(data["distribution"].values()) == data["total"] == 150
    failure(run_cli(["get-supplier-summary", "--dimension", dimension],
                    url=live_srm["url"], user="EMP008"), status=403)


def test_append_and_stage_cli_record_ai_source(live_srm):
    followup = success(run_cli(["add-supplier-followup", "--supplier-id", "1", "--method", "电话",
                                "--content", "CLI验收核对库存", "--result", "持续洽谈",
                                "--next-plan", "复核交期", "--next-followup-at", "2030-01-02"],
                               url=live_srm["url"], user="EMP004"))
    assert followup["content"] == "CLI验收核对库存"
    assert followup["next_followup_at"] == "2030-01-02"
    supplier = success(run_cli(["update-supplier-stage", "--supplier-id", "1", "--stage", "观察整改"],
                               url=live_srm["url"], user="EMP004"))
    assert supplier["stage"] == "观察整改"
    with live_srm["app"].state.session_factory() as session:
        logs = session.scalars(business_audits()).all()
        assert logs and all(log.client_source.value == "ai_skill" for log in logs)
        assert any(log.target_type == "followup" for log in logs)
        assert any("stage" in log.changes_json for log in logs)


@pytest.mark.parametrize("args", [
    ["add-supplier-followup", "--supplier-id", "1", "--method", "电话", "--content", "无权追加", "--result", "持续洽谈"],
    ["update-supplier-stage", "--supplier-id", "1", "--stage", "观察整改"],
])
def test_sales_cli_writes_remain_denied(live_srm, args):
    failure(run_cli(args, url=live_srm["url"], user="EMP008"), status=403)
    with live_srm["app"].state.session_factory() as session:
        assert not session.scalars(business_audits()).all()


@pytest.mark.parametrize("args", [
    ["update-supplier-stage", "--supplier-id", "1", "--stage", "冻结停用"],
    ["add-supplier-followup", "--supplier-id", "1", "--method", "电话", "--content", "绕过", "--result", "持续洽谈", "--stage-after", "冻结停用"],
    ["delete-supplier", "--supplier-id", "1"],
])
def test_unsafe_commands_keep_server_freeze_gate_and_no_delete(live_srm, args):
    result = run_cli(args, url=live_srm["url"])
    if args[0] == "delete-supplier":
        assert result.returncode == 2
        assert not live_srm["requests"]
    else:
        failure(result, status=403)
        assert [request["method"] for request in live_srm["requests"]] == ["POST"]
        with live_srm["app"].state.session_factory() as session:
            assert not session.scalars(business_audits()).all()


def test_global_option_precedence_before_and_after_subcommand(live_srm):
    data = success(run_cli(["--api-base", live_srm["url"], "--user-id", "EMP003", "--timeout", "2",
                            "check-inventory", "--sku", "SKU-A100", "--user-id", "EMP008"],
                           url="http://127.0.0.1:1", user="EMP999"))
    assert data["items"]
    assert_masked(data)
    assert data["request_user_id"] == "EMP008"
    assert live_srm["requests"][-1]["headers"]["x-user-id"] == "EMP008"


def create_command(*extra):
    return ["create-supplier", "--name", "云溪峤川检务咨询有限公司", "--type", "服务外包",
            "--sub-category", "采购合规评审", "--contact-name", "罗岚",
            "--contact-info", "qiaochuan@example.invalid", "--source-channel", "内部推荐", *extra]


@pytest.mark.parametrize("user,owner", [(2, 2), (3, 3), (4, 4), (5, 5), (6, 6), (11, 11)])
def test_ai_supplier_and_item_write_matrix_and_diff(live_srm, user, owner):
    identity = f"EMP{user:03d}"
    url = live_srm["url"]
    command = create_command()
    assert success(run_cli(command, url=url, user=identity))["confirmation_required"] is True
    assert [request["method"] for request in live_srm["requests"]] == ["GET"]
    supplier = success(run_cli([*command, "--confirm"], url=url, user=identity))
    assert supplier["owner_id"] == owner and supplier["sub_category"] == "采购合规评审"
    sid = str(supplier["id"])
    updated = success(run_cli(["edit-supplier", "--supplier-id", sid, "--sub-category", "合同交付评审"], url=url, user=identity))
    assert updated["sub_category"] == "合同交付评审"
    item = success(run_cli(["add-supplier-item", "--supplier-id", sid, "--sku", "SKU-AI-REVIEW",
                           "--name", "现场验收服务",
                           "--completion-time-metric", "收到资料后两小时完成初核"], url=url, user=identity))
    assert "lead_time_days" not in item
    assert item["completion_time_metric"] == "收到资料后两小时完成初核"
    changed = success(run_cli(["edit-supplier-item", "--supplier-id", sid, "--item-id", str(item["id"]),
                               "--completion-time-metric", "工作日内六小时交付意见"], url=url, user=identity))
    assert "lead_time_days" not in changed and changed["completion_time_metric"] == "工作日内六小时交付意见"
    catalog = success(run_cli(["check-inventory", "--sku", "SKU-AI-REVIEW"], url=url, user="EMP008"))
    assert catalog["items"][0]["completion_time_metric"] == changed["completion_time_metric"]
    assert "lead_time_days" not in catalog["items"][0]
    assert_masked(catalog)
    before = len(live_srm["requests"])
    assert failure(run_cli([*command, "--confirm"], url=url, user=identity), status=409)["code"] == "duplicate_supplier"
    assert [request["method"] for request in live_srm["requests"][before:]] == ["GET"]
    with live_srm["app"].state.session_factory() as session:
        logs = list(session.scalars(business_audits()))
        assert [entry.action for entry in logs] == ["create", "update", "create_item", "update_item"]
        assert all(entry.client_source.value == "ai_skill" and entry.user_id == user for entry in logs)
        assert logs[1].changes_json["sub_category"] == {"before": "采购合规评审", "after": "合同交付评审"}
        assert logs[3].changes_json["completion_time_metric"] == {
            "before": "收到资料后两小时完成初核", "after": "工作日内六小时交付意见",
        }


@pytest.mark.parametrize("user,status", [
    ("EMP008", 403), ("EMP010", 403),
    ("EMP001", 403), ("EMP007", 403), ("EMP009", 403),
])
def test_ai_main_record_and_item_writes_are_forbidden_for_read_and_retired_roles(live_srm, user, status):
    url = live_srm["url"]
    for command in (
        create_command("--confirm"),
        ["edit-supplier", "--supplier-id", "1", "--remark", "不得保存"],
        ["add-supplier-item", "--supplier-id", "1", "--sku", "SKU-AI-BLOCKED", "--name", "不得保存"],
        ["edit-supplier-item", "--supplier-id", "1", "--item-id", "1", "--completion-time-metric", "不得保存"],
    ):
        before = len(live_srm["requests"])
        failure(run_cli(command, url=url, user=user), status=status)
        assert len(live_srm["requests"]) == before + 1
    with live_srm["app"].state.session_factory() as session:
        assert session.scalars(business_audits()).first() is None


def test_ai_expert_write_scope_and_web_only_assignment(live_srm):
    url = live_srm["url"]
    for user, command, status in (
        ("EMP004", create_command("--owner-id", "4", "--confirm"), 403),
        ("EMP004", create_command("--owner-id", "5", "--confirm"), 403),
        ("EMP004", ["edit-supplier", "--supplier-id", "2", "--remark", "跨人"], 403),
        ("EMP004", ["add-supplier-item", "--supplier-id", "2", "--sku", "SKU-AI-DENIED", "--name", "跨人"], 403),
        ("EMP005", ["edit-supplier", "--supplier-id", "1", "--remark", "跨人"], 403),
        ("EMP005", ["edit-supplier-item", "--supplier-id", "1", "--item-id", "1", "--available-stock", "1"], 403),
        ("EMP003", create_command("--owner-id", "5", "--confirm"), 403),
    ):
        failure(run_cli(command, url=url, user=user), status=status)
    row = success(run_cli(["edit-supplier", "--supplier-id", "3", "--remark", "跨部门已审核"], url=url, user="EMP003"))
    assert row["owner_id"] == 6 and row["department_id"] == "销售部"
    before = len(live_srm["requests"])
    result = run_cli(["edit-supplier", "--supplier-id", "1", "--owner-id", "5"], url=url, user="EMP004")
    assert result.returncode == 2
    assert len(live_srm["requests"]) == before


@pytest.mark.parametrize("args", [
    ["check-inventory"], ["check-inventory", "--sku", "SKU-A100", "--keyword", "标准"],
    ["check-inventory", "--sku", "SKU-A100", "--page-size", "101"],
    ["check-inventory", "--sku", "SKU-A100", "--timeout", "nan"],
    ["check-inventory", "--sku", "SKU-A100", "--timeout", "0"],
    ["get-supplier-alerts", "--expire-days", "366"],
])
def test_invalid_arguments_stop_without_request(live_srm, args):
    assert run_cli(args, url=live_srm["url"]).returncode == 2
    assert not live_srm["requests"]


def test_missing_identity_defaults_to_sales_and_never_retries_denied_requests(live_srm, tmp_path):
    script = tmp_path / CLI.name
    script.write_bytes(CLI.read_bytes())
    data = success(run_cli(["search-suppliers"], url=live_srm["url"], user=None, script=script))
    assert data["request_user_id"] == "EMP008"
    assert data["authentication_method"] == "default" and "token_id" not in data
    assert data["items"]
    assert_masked(data)
    for user, status, resolved in [(None, 403, "EMP008"), ("EMP999", 403, "EMP999")]:
        process = run_cli(["get-supplier-summary"], url=live_srm["url"], user=user, script=script)
        failure(process, status=status)
        assert json.loads(process.stderr)["request_user_id"] == resolved
    assert [row["headers"]["x-user-id"] for row in live_srm["requests"]] == ["EMP008", "EMP008", "EMP999"]
    assert all(row["headers"]["x-client-source"] == "ai_skill" for row in live_srm["requests"])


def test_switch_token_precedence_and_no_retry(live_srm):
    url = live_srm["url"]
    missing = run_cli(["get-supplier-summary"], url=url, environment={"SRM_SWITCH_TOKEN": ""})
    assert failure(missing)["code"] == "switch_token_required"
    assert not live_srm["requests"]

    token = url.tokens["EMP003"]
    command = ["--user-id", "EMP003", "get-supplier-summary"]
    accepted = run_cli([*command, "--switch-token", token], url=url, environment={"SRM_SWITCH_TOKEN": "invalid"})
    data = success(accepted)
    assert data["authentication_method"] == "switch_token" and data["token_id"] > 0
    assert data["request_user_id"] == "EMP003" and token not in accepted.stdout

    rejected = run_cli(["--switch-token", "invalid", *command], url=url)
    assert failure(rejected, status=403)["code"] == "switch_token_rejected"
    assert "authentication_method" not in json.loads(rejected.stderr)
    assert [row["headers"]["x-user-id"] for row in live_srm["requests"]] == ["EMP003", "EMP003"]
    assert [row["headers"]["x-demo-switch-token"] == token for row in live_srm["requests"]] == [True, False]


@pytest.mark.parametrize("user", [None, "EMP004", "EMP005", "EMP006", "EMP011"])
def test_audit_logs_rejects_unauthorized_roles_without_retry(live_srm, user):
    process = run_cli(["audit-logs"], url=live_srm["url"], user=user)
    failure(process, status=403)
    assert [(row["method"], row["path"], row["headers"]["x-user-id"]) for row in live_srm["requests"]] == [
        ("GET", "/api/audit-logs", user or "EMP008"),
    ]


def test_audit_logs_requires_switch_token_before_request(live_srm):
    process = run_cli(["audit-logs"], url=live_srm["url"], environment={"SRM_SWITCH_TOKEN": ""})
    assert failure(process, status=403)["code"] == "switch_token_required"
    assert not live_srm["requests"]


@pytest.mark.parametrize("user,visible_departments", [
    ("EMP003", {"procurement", "procurement_other", "other"}),
    ("EMP002", {"procurement", "procurement_other", "other"}),
    ("EMP010", {"procurement", "procurement_other", "other"}),
])
def test_audit_logs_scopes_filters_before_pagination_and_summarizes_diff(live_srm, user, visible_departments):
    from backend.core.clock import business_day_utc_bounds, business_today
    url = live_srm["url"]
    today, _ = business_day_utc_bounds(business_today(), business_today())
    diff = {"contact_info": {"before": "audit-private@example.invalid", "after": "audit-changed@example.invalid"},
            "payment_terms": {"before": "private-terms", "after": "changed-terms"},
            "unit_cost": {"before": "private-cost", "after": "changed-cost"},
            "remark": {"before": ISSUER_TEST_PIN, "after": url.tokens["EMP003"]}}
    with live_srm["app"].state.session_factory() as session:
        session.add_all([
            AuditLog(user_id=2, client_source="web", action=action, target_type="supplier", target_id=1,
                     department_id=department, changes_json=diff, created_at=created)
            for department, action, created in (
                ("procurement", "update", today),
                ("procurement_other", "update", today),
                ("other", "update", today),
                ("procurement", "update", today - timedelta(seconds=1)),
                ("procurement", "assign", today),
            )
        ])
        session.commit()
    command = ["audit-logs", "--days", "1", "--action", "update", "--limit", "1"]
    reported = []
    for page in range(1, len(visible_departments) + 1):
        process = run_cli([*command, "--page", str(page)], url=url, user=user)
        data = success(process)
        assert (data["total"], data["page"], data["page_size"]) == (len(visible_departments), page, 1)
        assert data["authentication_method"] == "switch_token" and data["token_id"] > 0
        assert len(data["items"]) == 1
        row = data["items"][0]
        assert row["action"] == "update" and row["created_at"] == today.isoformat()
        assert row["changed_fields"] == sorted(diff) and "changes_json" not in row
        assert not any(secret in process.stdout for secret in (
            "audit-private@example.invalid", "changed-terms", "private-cost", ISSUER_TEST_PIN, url.tokens["EMP003"],
        ))
        reported.append(row["department_id"])
    assert set(reported) == visible_departments
    assert [(row["method"], row["path"], row["query"]) for row in live_srm["requests"]] == [
        ("GET", "/api/audit-logs", {"page": str(page), "page_size": "1", "days": "1", "action": "update"})
        for page in range(1, len(visible_departments) + 1)
    ]


def test_audit_logs_rejects_revoked_token_without_retry(live_srm):
    url = live_srm["url"]
    initial = success(run_cli(["audit-logs"], url=url))
    revoked = run_cli(["revoke", "--token-id", str(initial["token_id"])], url=url,
                      script=ROOT / "scripts" / "issue_switch_token.py",
                      environment={"DEMO_SWITCH_PIN": ISSUER_TEST_PIN})
    assert success(revoked)["token_id"] == initial["token_id"]
    live_srm["requests"].clear()
    denied = run_cli(["audit-logs"], url=url)
    assert failure(denied, status=403)["code"] == "switch_token_rejected"
    assert [(row["method"], row["path"], row["headers"]["x-user-id"]) for row in live_srm["requests"]] == [
        ("GET", "/api/audit-logs", "EMP003"),
    ]


def test_local_issuer_cli_issues_and_revokes_without_echoing_pin(live_srm):
    url = live_srm["url"]
    helper = ROOT / "scripts" / "issue_switch_token.py"
    options = {"script": helper, "url": url, "environment": {"DEMO_SWITCH_PIN": ISSUER_TEST_PIN}}
    process = run_cli(["issue", "--target", "EMP003", "--reason", "本机验收", "--ttl", "5"], **options)
    issued = success(process)
    assert ISSUER_TEST_PIN not in process.stdout and ISSUER_TEST_PIN not in process.stderr
    acceptance = success(run_cli(["get-supplier-summary", "--switch-token", issued["token"]], url=url))
    assert acceptance["token_id"] == issued["token_id"]
    revoked = run_cli(["revoke", "--token-id", str(issued["token_id"])], **options)
    assert success(revoked)["token_id"] == issued["token_id"]
    assert issued["token"] not in revoked.stdout and ISSUER_TEST_PIN not in revoked.stdout
    failure(run_cli(["get-supplier-summary", "--switch-token", issued["token"]], url=url), status=403)


def test_local_config_is_script_relative_and_explicit_settings_win(live_srm, tmp_path):
    package = tmp_path / "skill"
    package.mkdir()
    script = package / CLI.name
    script.write_bytes(CLI.read_bytes())
    # A config in the launch directory must not be used.
    (tmp_path / "config.json").write_text('{"api_base_url": "http://127.0.0.1:1"}', encoding="utf-8")
    config = package / "config.json"
    config.write_text(json.dumps({"api_base_url": live_srm["url"], "default_user_id": "EMP003"}), encoding="utf-8-sig")
    command = ["check-inventory", "--sku", "SKU-A100", "--only-qualified"]
    token_environment = {"SRM_SWITCH_TOKEN": live_srm["url"].tokens["EMP003"]}
    data = success(run_cli(command, user=None, script=script, cwd=tmp_path, environment=token_environment))
    assert data["request_user_id"] == "EMP003"
    assert data["items"] and all("unit_cost" in row for row in data["items"])
    data = success(run_cli(command, user="EMP008", script=script, cwd=tmp_path))
    assert data["request_user_id"] == "EMP008"
    assert_masked(data)

    config.write_text('{"api_base_url": "http://127.0.0.1:1", "default_user_id": "EMP003"}', encoding="utf-8")
    data = success(run_cli(command, url=live_srm["url"], user=None, script=script, cwd=tmp_path, environment=token_environment))
    assert data["request_user_id"] == "EMP003"
    assert data["items"] and all("unit_cost" in row for row in data["items"])
    data = success(run_cli(command, url=live_srm["url"], user="EMP008", script=script, cwd=tmp_path))
    assert data["request_user_id"] == "EMP008"
    assert_masked(data)
    data = success(run_cli([*command, "--user-id", "EMP008"], url=live_srm["url"], user="EMP003", script=script, cwd=tmp_path))
    assert data["request_user_id"] == "EMP008"
    assert_masked(data)
    assert [row["headers"]["x-user-id"] for row in live_srm["requests"]] == [
        "EMP003", "EMP008", "EMP003", "EMP008", "EMP008",
    ]


@pytest.mark.parametrize("config", ["{", "[]", '{"default_user_id": 3}', '{"default_user_id": ""}'])
def test_invalid_local_config_fails_without_request(live_srm, tmp_path, config):
    script = tmp_path / CLI.name
    script.write_bytes(CLI.read_bytes())
    (tmp_path / "config.json").write_text(config, encoding="utf-8")
    process = run_cli(["search-suppliers"], url=live_srm["url"], user=None, script=script)
    assert failure(process)["code"] == "configuration_error"
    assert not live_srm["requests"]


@contextmanager
def http_stub(responder):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.respond("GET")

        def do_POST(self):
            self.respond("POST")

        def do_PATCH(self):
            self.respond("PATCH")

        def respond(self, method):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            requests.append({"method": method, "path": self.path, "headers": dict(self.headers), "body": body})
            status, headers, body = responder(requests[-1])
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_redirect_does_not_forward_identity():
    with http_stub(lambda _r: (200, {"Content-Type": "application/json"}, b"{}")) as (target, forwarded):
        with http_stub(lambda _r: (302, {"Location": target + "/stolen"}, b"")) as (url, original):
            failure(run_cli(["search-suppliers"], url=url))
            assert len(original) == 1
            assert not forwarded


@pytest.mark.parametrize("command,method,paths", [
    (create_command("--confirm"), "POST", ["/api/suppliers/duplicates", "/api/suppliers"]),
    (["edit-supplier", "--supplier-id", "1", "--remark", "网络中断"], "PATCH", ["/api/suppliers/1"]),
    (["add-supplier-item", "--supplier-id", "1", "--sku", "SKU-AI-TIMEOUT", "--name", "网络中断"],
     "POST", ["/api/suppliers/1/items"]),
    (["edit-supplier-item", "--supplier-id", "1", "--item-id", "1", "--completion-time-metric", "网络中断"],
     "PATCH", ["/api/suppliers/1/items/1"]),
])
def test_new_ai_writes_do_not_retry_http_failure(command, method, paths):
    def respond(request):
        if request["method"] == "GET":
            return 200, {"Content-Type": "application/json"}, b'{"matches":[],"restricted_match":false}'
        return 503, {"Content-Type": "application/json"}, b"{}"

    with http_stub(respond) as (url, requests):
        failure(run_cli(command, url=url), status=503)
        assert [urlsplit(row["path"]).path for row in requests] == paths
        assert requests[-1]["method"] == method


def test_non_json_server_response_is_a_controlled_error():
    with http_stub(lambda _r: (200, {"Content-Type": "text/html"}, b"<html>proxy error</html>")) as (url, _):
        error = failure(run_cli(["search-suppliers"], url=url))
        assert error["message"]


def test_timeout_and_connection_failure_are_controlled_errors():
    def slow(_request):
        time.sleep(0.3)
        return 200, {"Content-Type": "application/json"}, b"{}"

    with http_stub(slow) as (url, _):
        failure(run_cli(["search-suppliers", "--timeout", "0.05"], url=url))
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{unavailable.getsockname()[1]}"
        failure(run_cli(["search-suppliers", "--timeout", "0.2"], url=url))


@pytest.mark.parametrize("url", ["file:///srm.db", "http://user:secret@example.com",
                                 "http://example.com/?query=x", "http://example.com/#fragment"])
def test_invalid_api_base_is_rejected(url):
    result = run_cli(["search-suppliers"], url=url)
    assert failure(result)["code"] == "configuration_error"
    assert result.stdout == ""


def test_detail_finds_exact_match_after_first_page():
    def respond(request):
        parsed = urlsplit(request["path"])
        if parsed.path == "/api/suppliers/101":
            result = {"id": 101, "supplier_name": "目标公司", "supplier_code": "SUP-2026-0101", "items": []}
        else:
            page = int(parse_qs(parsed.query)["page"][0])
            items = ([{"id": i, "supplier_name": f"目标公司模糊{i}"} for i in range(1, 101)]
                     if page == 1 else [{"id": 101, "supplier_name": "目标公司"}])
            result = {"items": items, "total": 101, "page": page, "page_size": 100}
        return 200, {"Content-Type": "application/json"}, json.dumps(result).encode()

    with http_stub(respond) as (url, requests):
        result = success(run_cli(["get-supplier-detail", "--name", "目标公司"], url=url))
        assert result["id"] == 101
        assert len(requests) == 3


def test_all_pages_reject_changed_total_instead_of_claiming_complete():
    def respond(request):
        page = int(parse_qs(urlsplit(request["path"]).query)["page"][0])
        result = {"items": [{"id": page}], "total": 2 if page == 1 else 3,
                  "page": page, "page_size": 1}
        return 200, {"Content-Type": "application/json"}, json.dumps(result).encode()

    with http_stub(respond) as (url, requests):
        assert failure(run_cli(["search-suppliers", "--all", "--page-size", "1"], url=url))["code"] == "result_changed"
        assert len(requests) == 2


def test_package_is_reproducible_safe_and_runs_without_backend(live_srm, tmp_path, monkeypatch):
    from scripts import package_srm_skill

    sources = tmp_path / "source"
    for name in (*package_srm_skill.REQUIRED_FILES, *package_srm_skill.OPTIONAL_FILES):
        target = sources / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((CLI.parent / name).read_bytes())
    (sources / "config.json").write_text('{"default_user_id": "EMP003"}', encoding="utf-8")
    monkeypatch.setattr(package_srm_skill, "SKILL_DIR", sources)
    archive = package_srm_skill.build_package(tmp_path / "dist-one")
    other = package_srm_skill.build_package(tmp_path / "dist-two")
    assert archive.read_bytes() == other.read_bytes()
    extracted = tmp_path / "isolated-host"
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert set(bundle.namelist()) == {"srm-skill/SKILL.md", "srm-skill/srm_query.py",
                                        "srm-skill/references/cli.md", "srm-skill/config.example.json"}
        bundle.extractall(extracted)
    script = extracted / "srm-skill" / "srm_query.py"
    assert not list(extracted.rglob("*.db"))
    assert not list(extracted.rglob(".env"))
    assert not (extracted / "backend").exists()
    assert run_cli(["--help"], script=script, cwd=extracted, python_args=("-I", "-S")).returncode == 0
    config = json.loads(script.with_name("config.example.json").read_bytes())
    assert config == {"api_base_url": "http://127.0.0.1:8001", "default_user_id": None}
    config["api_base_url"] = live_srm["url"]
    script.with_name("config.json").write_text(json.dumps(config), encoding="utf-8")
    data = success(run_cli(["check-inventory", "--sku", "SKU-A100", "--only-qualified"],
                           user=None, cwd=extracted, script=script,
                           python_args=("-I", "-S")))
    assert data["items"]
    assert data["request_user_id"] == "EMP008"
    assert_masked(data)


def test_readonly_acceptance_script_checks_both_roles(live_srm):
    result = run_cli(["--api-base", live_srm["url"]],
                     environment={"SRM_SWITCH_TOKEN": live_srm["url"].tokens["EMP003"]},
                     script=ROOT / "scripts" / "test_srm_skill_inventory.py", cwd=live_srm["cwd"])
    report = success(result)
    assert report["status"] == "passed"
    assert report["manager"]["unit_cost_visible"] is True
    assert report["sales"]["sensitive_fields_absent"] is True
    assert report["sales"]["stock_and_delivery_visible"] is True
    assert all(request["method"] == "GET" for request in live_srm["requests"])


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_json_is_rejected_without_traceback(number):
    body = ('{"items":[{"id":1,"available_stock":' + number + '}],'
            '"total":1,"page":1,"page_size":20}').encode()
    with http_stub(lambda _r: (200, {"Content-Type": "application/json"}, body)) as (url, requests):
        error = failure(run_cli(["search-suppliers"], url=url))
        assert error["code"] == "invalid_response"
        assert len(requests) == 1


@pytest.mark.parametrize("bad_page,second_id", [(1, 2), (2, 1)])
def test_all_pages_reject_wrong_page_or_duplicate_items(bad_page, second_id):
    def respond(request):
        page = int(parse_qs(urlsplit(request["path"]).query)["page"][0])
        data = {"items": [{"id": 1 if page == 1 else second_id}], "total": 2,
                "page": page if page == 1 else bad_page, "page_size": 1}
        return 200, {"Content-Type": "application/json"}, json.dumps(data).encode()

    with http_stub(respond) as (url, requests):
        failure(run_cli(["search-suppliers", "--all", "--page-size", "1"], url=url))
        assert len(requests) == 2


def test_truncated_http_response_is_controlled_and_not_retried():
    body = json.dumps({"items": [{"id": 1}], "total": 1, "page": 1, "page_size": 20}).encode()
    with http_stub(lambda _r: (200, {"Content-Length": str(len(body) + 500), "Content-Type": "application/json"}, body)) as (url, requests):
        assert failure(run_cli(["search-suppliers"], url=url))["code"] == "connection_error"
        assert len(requests) == 1


def test_failed_append_is_not_automatically_retried():
    with http_stub(lambda _r: (503, {"Content-Type": "application/json"}, b'{"detail":"temporarily unavailable"}')) as (url, requests):
        failure(run_cli(["add-supplier-followup", "--supplier-id", "1", "--method", "电话",
                         "--content", "不得重复写入", "--result", "持续洽谈"], url=url), status=503)
        assert len(requests) == 1
        assert requests[0]["method"] == "POST"
        assert json.loads(requests[0]["body"])["content"] == "不得重复写入"

