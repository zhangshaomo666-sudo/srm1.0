"""End-to-end SRM authorization and data-integrity acceptance tests.

Every test uses an isolated SQLite database, the real HTTP dependency chain,
and the same seed command used by the standalone service.
"""

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
import csv
import io
import json
import re

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from backend.core.config import BACKEND_DIR, Settings
from backend.main import create_app
from backend.models import AuditLog, Supplier, SupplierFollowup, SupplierItem, User
from backend.seed_data import seed_database


SENSITIVE = {"unit_cost", "payment_terms", "estimated_annual_amount", "contact_info", "remark"}


def headers(user=2, source="web"):
    return {"X-User-Id": f"EMP{user:03d}" if isinstance(user, int) else user,
            "X-Client-Source": source}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{(tmp_path / 'test_srm.db').as_posix()}",
                              port=8001, demo_auth_enabled=True))
    with TestClient(app) as http:
        with app.state.session_factory() as session:
            seed_database(session, base_date=date.today())
            session.commit()
        yield http


def get_ok(client, path, user=2, source="web", **params):
    response = client.get(path, headers=headers(user, source), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def supplier_payload(**overrides):
    payload = {
        "supplier_name": "全新独立测试材料供应商",
        "supplier_type": "原材料", "grade": "待评估", "stage": "初次寻源",
        "contact_name": "测试联系人", "contact_info": "new-supplier@example.invalid",
        "owner_id": 4, "source_channel": "主动寻源", "lead_time_days": 7,
        "need_support": False, "payment_terms": "月结30天",
        "estimated_annual_amount": "100.00", "remark": "测试报价备注",
    }
    payload.update(overrides)
    return payload


def item_payload(**overrides):
    payload = {"sku_code": "SKU-TEST900", "item_name": "测试密封圈", "spec": "10mm",
               "available_stock": 100, "moq": 5, "lead_time_days": 3,
               "unit_cost": "12.50", "status": "正常供货"}
    payload.update(overrides)
    return payload


def followup_payload(**overrides):
    payload = {"followup_date": datetime.now().replace(microsecond=0).isoformat(),
               "followup_method": "电话", "content": "核实了交期与参考库存",
               "result": "持续洽谈", "next_plan": "安排复审",
               "next_followup_at": (date.today() + timedelta(days=7)).isoformat()}
    payload.update(overrides)
    return payload


def assert_masked(value):
    if isinstance(value, dict):
        assert not SENSITIVE.intersection(value), value
        for nested in value.values():
            assert_masked(nested)
    elif isinstance(value, list):
        for nested in value:
            assert_masked(nested)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_seed_counts_roles_and_reentrant_preserve_edits(client):
    with client.app.state.session_factory() as session:
        assert count(session, User) == 10
        assert count(session, Supplier) == 150
        assert count(session, SupplierItem) == 450
        assert count(session, SupplierFollowup) == 600
        assert sorted(Counter(session.scalars(select(Supplier.supplier_type))).values()) == [30] * 5
        assert sorted(Counter(session.scalars(select(Supplier.stage))).values()) == [21] * 4 + [22] * 3
        assert sorted(Counter(session.scalars(select(Supplier.grade))).values()) == [37, 37, 38, 38]
        suppliers = list(session.scalars(select(Supplier)))
        assert len({row.supplier_name for row in suppliers}) == 150
        assert all(re.search(r"^\d{3}\*{4}\d{4}; \S+@example\.invalid$", row.contact_info) for row in suppliers)
        assert all(row.supplier_name.endswith(("有限公司", "有限责任公司"))
                   and not re.search(r"示例|脱敏|测试|\d", row.supplier_name) for row in suppliers)
        assert all(re.fullmatch(r"[\u4e00-\u9fff]{2,3}", row.contact_name) for row in suppliers)
        assert set(session.scalars(select(User.employee_code))) == {f"EMP{i:03d}" for i in range(1, 11)}
        assert {"SKU-A100", "SKU-B200"} <= set(session.scalars(select(SupplierItem.sku_code)))
        assert any(str(getattr(status, "value", status)) == "紧张预警"
                   for status in session.scalars(select(SupplierItem.status)))
        before = tuple(count(session, model) for model in (User, Supplier, SupplierItem, SupplierFollowup))
        supplier = session.get(Supplier, 1)
        supplier.remark = "用户后续编辑不应被重新初始化覆盖"
        session.commit()
        seed_database(session, base_date=date.today() + timedelta(days=2))
        session.commit()
        assert tuple(count(session, model) for model in (User, Supplier, SupplierItem, SupplierFollowup)) == before
        assert session.get(Supplier, 1).remark == "用户后续编辑不应被重新初始化覆盖"


@pytest.mark.parametrize("request_headers,expected", [
    ({}, 401), ({"X-Client-Source": "web"}, 401),
    ({"X-User-Id": "EMP999", "X-Client-Source": "web"}, 401),
    ({"X-User-Id": "EMP002", "X-Client-Source": "forged"}, 422),
])
def test_invalid_authentication(client, request_headers, expected):
    assert client.get("/api/suppliers", headers=request_headers).status_code == expected


def test_missing_source_is_rejected(client):
    assert client.get("/api/suppliers", headers={"X-User-Id": "EMP002"}).status_code == 422


def test_inactive_identity_and_numeric_identity(client):
    assert get_ok(client, "/api/suppliers", user="2")["total"] == 150
    with client.app.state.session_factory() as session:
        session.get(User, 2).is_active = False
        session.commit()
    assert client.get("/api/suppliers", headers=headers(2)).status_code == 401


def test_explicit_demo_auth_disable(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{(tmp_path / 'off.db').as_posix()}",
                              port=8001, demo_auth_enabled=False))
    with TestClient(app) as http:
        with app.state.session_factory() as session:
            seed_database(session)
            session.commit()
        assert http.get("/api/suppliers", headers=headers(2)).status_code == 401


def test_employee_directory_is_authenticated(client):
    assert client.get("/api/users").status_code == 401
    response = get_ok(client, "/api/users")
    users = response if isinstance(response, list) else response["items"]
    assert len(users) == 10
    assert {u["employee_code"] for u in users} == {f"EMP{i:03d}" for i in range(1, 11)}


@pytest.mark.parametrize("user", [1, 2, 8, 9])
def test_global_directory_scopes(client, user):
    assert get_ok(client, "/api/suppliers", user=user)["total"] == 150


def test_manager_buyer_support_scopes_and_hidden_ids(client):
    manager = get_ok(client, "/api/suppliers", user=3, page_size=100)
    assert manager["items"]
    assert all(row["department_id"] == "procurement" for row in manager["items"])
    assert client.get("/api/suppliers/2", headers=headers(3)).status_code == 404
    buyer = get_ok(client, "/api/suppliers", user=4, page_size=100)
    assert {1, 2} <= {row["id"] for row in buyer["items"]}
    assert all(row["owner_id"] == 4 or 4 in row.get("collaborator_ids", []) for row in buyer["items"])
    support = get_ok(client, "/api/suppliers", user=6, page_size=100)
    assert support["items"]
    assert all(row["need_support"] and row["support_assignee_id"] == 6 for row in support["items"])
    assert client.get("/api/suppliers/2", headers=headers(6)).status_code == 404
    assert client.get("/api/suppliers/999999", headers=headers(6)).status_code == 404


def test_ai_buyer_has_only_owned_records(client):
    web = get_ok(client, "/api/suppliers", user=4, page_size=100)
    ai = get_ok(client, "/api/suppliers", user=4, source="ai_skill", page_size=100)
    assert 2 in {row["id"] for row in web["items"]}
    assert all(row["owner_id"] == 4 for row in ai["items"])
    assert client.get("/api/suppliers/2", headers=headers(4, "ai_skill")).status_code == 404
    inventory = get_ok(client, "/api/suppliers/inventory", user=4, source="ai_skill", page_size=100)
    assert 2 not in {row["supplier_id"] for row in inventory["items"]}


def test_support_assignment_and_support_flag_both_required(client):
    assert get_ok(client, "/api/suppliers/1", user=6)["id"] == 1
    with client.app.state.session_factory() as session:
        session.get(Supplier, 1).need_support = False
        session.commit()
    assert client.get("/api/suppliers/1", headers=headers(6)).status_code == 404
    with client.app.state.session_factory() as session:
        row = session.get(Supplier, 1)
        row.need_support = True
        row.support_assignee_id = 7
        session.commit()
    assert client.get("/api/suppliers/1", headers=headers(6)).status_code == 404
    assert get_ok(client, "/api/suppliers/1", user=7)["id"] == 1


@pytest.mark.parametrize("path", ["/api/suppliers", "/api/suppliers/1", "/api/suppliers/inventory",
                                 "/api/suppliers/summary", "/api/suppliers/alerts", "/api/suppliers/export"])
def test_system_admin_has_no_business_access(client, path):
    assert client.get(path, headers=headers(10)).status_code == 403


@pytest.mark.parametrize("user", [6, 8, 9])
@pytest.mark.parametrize("source", ["web", "ai_skill"])
def test_all_read_surfaces_mask_sensitive_fields(client, user, source):
    for path in ("/api/suppliers", "/api/suppliers/1", "/api/suppliers/inventory", "/api/suppliers/alerts"):
        data = get_ok(client, path, user=user, source=source)
        assert_masked(data)
    inventory = get_ok(client, "/api/suppliers/inventory", user=user, source=source)["items"]
    assert inventory
    assert {"supplier_name", "stage", "available_stock", "moq", "lead_time_days"} <= inventory[0].keys()


def test_owner_financial_visibility_and_collaborator_masking(client):
    own = get_ok(client, "/api/suppliers/1", user=4)
    assert {"payment_terms", "estimated_annual_amount", "contact_info", "remark"} <= own.keys()
    assert "unit_cost" in own["items"][0]
    collaboration = get_ok(client, "/api/suppliers/2", user=4)
    assert_masked(collaboration)


def test_sales_cannot_search_hidden_contact_or_read_free_text(client):
    sentinel = "SECRET-ONLY-COMMERCIAL-78512"
    with client.app.state.session_factory() as session:
        supplier = session.get(Supplier, 1)
        supplier.contact_info = sentinel
        supplier.remark = sentinel
        supplier.payment_terms = sentinel
        session.add(SupplierFollowup(supplier_id=1, operator_id=4,
                                    followup_date=datetime.now(), followup_method="电话",
                                    content=sentinel, result="持续洽谈"))
        session.commit()
    listing = get_ok(client, "/api/suppliers", user=8, keyword=sentinel)
    assert listing["total"] == 0
    detail = get_ok(client, "/api/suppliers/1", user=8)
    assert sentinel not in json.dumps(detail, ensure_ascii=False)


def test_filters_pagination_and_inventory_search(client):
    page1 = get_ok(client, "/api/suppliers", page=1, page_size=7)
    page2 = get_ok(client, "/api/suppliers", page=2, page_size=7)
    assert page1["total"] == page2["total"] == 150
    assert len(page1["items"]) == len(page2["items"]) == 7
    assert not ({r["id"] for r in page1["items"]} & {r["id"] for r in page2["items"]})
    row = get_ok(client, "/api/suppliers/1")
    filtered = get_ok(client, "/api/suppliers", supplier_type=row["supplier_type"],
                      stage=row["stage"], grade=row["grade"], owner_id=row["owner_id"], need_support=True)
    assert 1 in {r["id"] for r in filtered["items"]}
    assert all(r["supplier_type"] == row["supplier_type"] and r["stage"] == row["stage"]
               and r["grade"] == row["grade"] and r["owner_id"] == row["owner_id"]
               and r["need_support"] for r in filtered["items"])
    sku = get_ok(client, "/api/suppliers/inventory", sku="SKU-A100", page_size=100)
    assert sku["items"] and all(item["sku_code"] == "SKU-A100" for item in sku["items"])
    term = sku["items"][0]["item_name"]
    found = get_ok(client, "/api/suppliers/inventory", keyword=term)
    assert found["items"] and all(term in item["item_name"] for item in found["items"])
    qualified = get_ok(client, "/api/suppliers/inventory", only_qualified=True, page_size=100)
    assert qualified["items"] and all(item["stage"] == "合格准入" for item in qualified["items"])


@pytest.mark.parametrize("path,params", [
    ("/api/suppliers", {"page": 0}), ("/api/suppliers", {"page_size": 0}),
    ("/api/suppliers", {"page_size": 10001}), ("/api/suppliers", {"stage": "未知阶段"}),
    ("/api/suppliers/inventory", {"page": -1}),
])
def test_invalid_query_inputs(client, path, params):
    assert client.get(path, headers=headers(), params=params).status_code == 422


def test_inventory_lead_time_fallback_and_explicit_override(client):
    with client.app.state.session_factory() as session:
        supplier = session.get(Supplier, 1)
        supplier.lead_time_days = 13
        items = list(session.scalars(select(SupplierItem).where(SupplierItem.supplier_id == 1).order_by(SupplierItem.id)))
        items[0].lead_time_days = None
        items[1].lead_time_days = 2
        first, second = items[0].id, items[1].id
        session.commit()
    rows = get_ok(client, "/api/suppliers/inventory", page_size=100)["items"]
    by_id = {row["id"]: row for row in rows}
    assert by_id[first]["lead_time_days"] == 13
    assert by_id[second]["lead_time_days"] == 2


def test_dashboard_is_authorized_and_department_scoped(client):
    all_summary = get_ok(client, "/api/suppliers/summary")
    assert all_summary["total"] == 150
    assert all_summary["qualified_count"] > 0
    assert all_summary["tight_inventory_count"] > 0
    alerts = get_ok(client, "/api/suppliers/alerts")
    assert len(alerts["qualification_expired"]) == all_summary["qualification_expired_count"] == 7
    assert len(alerts["qualification_expiring"]) == all_summary["qualification_expiring_count"] == 22
    assert len(alerts["tight_inventory"]) == all_summary["tight_inventory_count"] == 79
    assert len(alerts["overdue"]) == 26
    assert 1 in {row["id"] for row in alerts["overdue"]}
    assert any(row["supplier_id"] == 1 and row["sku_code"] == "SKU-A100" for row in alerts["tight_inventory"])
    assert Decimal(str(all_summary["estimated_annual_amount"])) > 0
    assert len(all_summary["by_type"]) == 5
    manager_summary = get_ok(client, "/api/suppliers/summary", user=3)
    assert manager_summary["total"] == get_ok(client, "/api/suppliers", user=3)["total"]
    assert manager_summary["total"] < all_summary["total"]
    for user in (4, 5, 6, 7, 8, 9, 10):
        assert client.get("/api/suppliers/summary", headers=headers(user)).status_code == 403


def test_qualification_and_overdue_boundaries(client):
    today = date.today()
    with client.app.state.session_factory() as session:
        for sid, offset in ((1, -1), (2, 0), (3, 30), (4, 31)):
            row = session.get(Supplier, sid)
            row.qualification_expire_at = today + timedelta(days=offset)
            row.next_followup_at = today - timedelta(days=1) if sid == 1 else today
        session.commit()
    expired = get_ok(client, "/api/suppliers", qualification_status="expired", page_size=100)["items"]
    expiring = get_ok(client, "/api/suppliers", qualification_status="expiring", page_size=100)["items"]
    valid = get_ok(client, "/api/suppliers", qualification_status="valid", page_size=100)["items"]
    assert 1 in {r["id"] for r in expired}
    assert {2, 3} <= {r["id"] for r in expiring}
    assert {1, 4}.isdisjoint({r["id"] for r in expiring})
    assert 4 in {r["id"] for r in valid}
    overdue = get_ok(client, "/api/suppliers", overdue=True, page_size=100)["items"]
    assert 1 in {r["id"] for r in overdue}
    assert 2 not in {r["id"] for r in overdue}
    alerts = get_ok(client, "/api/suppliers/alerts")
    assert 1 in {r["id"] for r in alerts["qualification_expired"]}
    assert {2, 3} <= {r["id"] for r in alerts["qualification_expiring"]}
    assert alerts["tight_inventory"]


def test_duplicate_exact_fuzzy_and_restricted_disclosure(client):
    outside = get_ok(client, "/api/suppliers/2")
    buyer5_own = get_ok(client, "/api/suppliers/2", user=5)
    exact = get_ok(client, "/api/suppliers/duplicates", user=5, supplier_name=outside["supplier_name"])
    assert any(row["id"] == 2 for row in exact["matches"])
    contact = get_ok(client, "/api/suppliers/duplicates", user=5, contact_info=buyer5_own["contact_info"])
    assert any(row["id"] == 2 for row in contact["matches"])
    restricted = get_ok(client, "/api/suppliers/duplicates", user=3, supplier_name=outside["supplier_name"])
    assert restricted["restricted_match"] is True
    assert 2 not in {row["id"] for row in restricted["matches"]}
    text = json.dumps(restricted, ensure_ascii=False)
    assert outside["supplier_name"] not in text
    assert outside["contact_info"] not in text
    fuzzy = get_ok(client, "/api/suppliers/duplicates", supplier_name=outside["supplier_name"][:-4])
    assert any(row["id"] == 2 for row in fuzzy["matches"])
    excluded = get_ok(client, "/api/suppliers/duplicates", user=5,
                      contact_info=buyer5_own["contact_info"], exclude_id=2)
    assert 2 not in {row["id"] for row in excluded["matches"]}


@pytest.mark.parametrize("user", [8, 9, 10])
def test_unauthorized_duplicate_probe_is_denied(client, user):
    assert client.get("/api/suppliers/duplicates", headers=headers(user),
                      params={"contact_info": "private"}).status_code == 403


@pytest.mark.parametrize("user", [1, 6, 7, 8, 9, 10])
def test_create_supplier_denied_roles(client, user):
    assert client.post("/api/suppliers", headers=headers(user), json=supplier_payload()).status_code == 403


@pytest.mark.parametrize("user", [2, 3, 4])
def test_supplier_create_unique_business_code(client, user):
    response = client.post("/api/suppliers", headers=headers(user), json=supplier_payload())
    assert response.status_code in (200, 201), response.text
    row = response.json()
    assert re.fullmatch(r"SUP-\d{4}-\d{4,}", row["supplier_code"])
    other = client.post("/api/suppliers", headers=headers(user),
                        json=supplier_payload(supplier_name="另一家全新测试企业", contact_info="another@example.invalid"))
    assert other.status_code in (200, 201), other.text
    assert other.json()["supplier_code"] != row["supplier_code"]


def test_create_and_edit_duplicate_check_cannot_be_bypassed(client):
    target = get_ok(client, "/api/suppliers/2")
    response = client.post("/api/suppliers", headers=headers(3),
                           json=supplier_payload(supplier_name=target["supplier_name"]))
    assert response.status_code == 409
    assert target["contact_info"] not in response.text
    assert str(target["supplier_code"]) not in response.text
    edited = client.patch("/api/suppliers/1", headers=headers(3),
                          json={"contact_info": target["contact_info"]})
    assert edited.status_code == 409
    assert target["supplier_code"] not in edited.text


@pytest.mark.parametrize("change", [
    {"supplier_name": " "}, {"lead_time_days": -1}, {"estimated_annual_amount": "-0.01"},
    {"need_support": True, "support_detail": ""}, {"owner_id": 999},
    {"supplier_type": "未知类型"}, {"injected_admin": True},
])
def test_create_validation(client, change):
    assert client.post("/api/suppliers", headers=headers(), json=supplier_payload(**change)).status_code == 422


@pytest.mark.parametrize("user", [1, 6, 7, 8, 9, 10])
def test_supplier_edit_denied_roles(client, user):
    assert client.patch("/api/suppliers/1", headers=headers(user), json={"remark": "changed"}).status_code == 403


def test_buyer_cannot_edit_collaboration_or_self_assign(client):
    assert client.patch("/api/suppliers/2", headers=headers(4), json={"remark": "changed"}).status_code == 403
    response = client.patch("/api/suppliers/1", headers=headers(4), json={"owner_id": 5})
    assert response.status_code in (403, 422)
    assert get_ok(client, "/api/suppliers/1")["owner_id"] == 4
    assert client.post("/api/suppliers", headers=headers(4), json=supplier_payload(owner_id=5)).status_code == 403


def test_assignment_role_scope_and_validation(client):
    for user in (1, 4, 6, 8, 10):
        assert client.post("/api/suppliers/1/assignment", headers=headers(user),
                           json={"owner_id": 5, "collaborator_ids": []}).status_code == 403
    invalid = client.post("/api/suppliers/1/assignment", headers=headers(),
                          json={"owner_id": 8, "collaborator_ids": []})
    assert invalid.status_code == 422
    outside = client.post("/api/suppliers/1/assignment", headers=headers(3),
                          json={"owner_id": 5, "collaborator_ids": []})
    assert outside.status_code == 403
    assigned = client.post("/api/suppliers/1/assignment", headers=headers(),
                           json={"owner_id": 5, "collaborator_ids": [4]})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["owner_id"] == 5
    assert assigned.json()["department_id"] == "procurement_other"
    assert client.get("/api/suppliers/1", headers=headers(3)).status_code == 404


@pytest.mark.parametrize("user", [1, 2, 3, 4])
def test_ai_freeze_is_blocked_in_all_existing_supplier_paths(client, user):
    for method, path, payload in (
        ("post", "/api/suppliers/1/stage", {"stage": "冻结停用"}),
        ("patch", "/api/suppliers/1", {"stage": "冻结停用"}),
        ("post", "/api/suppliers/1/followups", followup_payload(stage_after="冻结停用")),
    ):
        response = getattr(client, method)(path, headers=headers(user, "ai_skill"), json=payload)
        assert response.status_code == 403, (path, response.text)
    assert get_ok(client, "/api/suppliers/1")["stage"] != "冻结停用"


@pytest.mark.parametrize("source", ["web", "ai_skill"])
def test_buyer_cannot_freeze_on_create(client, source):
    response = client.post("/api/suppliers", headers=headers(4, source),
                           json=supplier_payload(stage="冻结停用"))
    assert response.status_code == 403


@pytest.mark.parametrize("user", [2, 3])
def test_ai_privileged_create_cannot_freeze(client, user):
    assert client.post("/api/suppliers", headers=headers(user, "ai_skill"),
                       json=supplier_payload(stage="冻结停用")).status_code == 403


@pytest.mark.parametrize("user", [1, 2, 3])
def test_web_privileged_freeze(client, user):
    response = client.post("/api/suppliers/1/stage", headers=headers(user), json={"stage": "冻结停用"})
    assert response.status_code == 200, response.text
    assert get_ok(client, "/api/suppliers/1")["stage"] == "冻结停用"


def test_regular_stage_buyer_and_chairman_boundaries(client):
    response = client.post("/api/suppliers/1/stage", headers=headers(4, "ai_skill"),
                           json={"stage": "观察整改"})
    assert response.status_code == 200, response.text
    assert client.post("/api/suppliers/1/stage", headers=headers(1),
                       json={"stage": "商务议价"}).status_code == 403
    assert client.post("/api/suppliers/1/stage", headers=headers(4),
                       json={"stage": "冻结停用"}).status_code == 403
    assert client.post("/api/suppliers/1/stage", headers=headers(8),
                       json={"stage": "商务议价"}).status_code == 403


@pytest.mark.parametrize("user", [8, 9, 10])
def test_sales_and_admin_cannot_write_any_business_endpoint(client, user):
    routes = [
        ("post", "/api/suppliers", supplier_payload()),
        ("patch", "/api/suppliers/1", {"grade": "A级核心"}),
        ("post", "/api/suppliers/1/stage", {"stage": "合格准入"}),
        ("post", "/api/suppliers/1/assignment", {"owner_id": 4, "collaborator_ids": []}),
        ("post", "/api/suppliers/1/followups", followup_payload()),
        ("post", "/api/suppliers/1/items", item_payload()),
        ("patch", "/api/suppliers/1/items/1", {"available_stock": 9}),
    ]
    for source in ("web", "ai_skill"):
        for method, path, payload in routes:
            response = getattr(client, method)(path, headers=headers(user, source), json=payload)
            assert response.status_code == 403, (path, response.text)


def test_followup_append_scope_stage_and_master_sync(client):
    payload = followup_payload(stage_after="观察整改")
    response = client.post("/api/suppliers/1/followups", headers=headers(4, "ai_skill"), json=payload)
    assert response.status_code in (200, 201), response.text
    master = get_ok(client, "/api/suppliers/1")
    assert master["stage"] == "观察整改"
    assert master["next_followup_at"] == payload["next_followup_at"]
    assert master["last_followup_at"][:19] == payload["followup_date"][:19]
    assert master["followups"][0]["content"] == payload["content"]
    collaboration = client.post("/api/suppliers/2/followups", headers=headers(4), json=followup_payload())
    assert collaboration.status_code in (200, 201), collaboration.text
    assert client.post("/api/suppliers/2/followups", headers=headers(4, "ai_skill"),
                       json=followup_payload()).status_code == 404
    supported = client.post("/api/suppliers/1/followups", headers=headers(6), json=followup_payload(content="质检意见"))
    assert supported.status_code in (200, 201), supported.text
    assert client.post("/api/suppliers/1/followups", headers=headers(6),
                       json=followup_payload(stage_after="合格准入")).status_code == 403
    assert client.post("/api/suppliers/1/followups", headers=headers(7),
                       json=followup_payload()).status_code == 404


def test_backdated_followup_does_not_regress_latest_time(client):
    master = get_ok(client, "/api/suppliers/1")
    response = client.post("/api/suppliers/1/followups", headers=headers(4),
                           json=followup_payload(followup_date="2000-01-01T10:00:00"))
    assert response.status_code in (200, 201), response.text
    assert get_ok(client, "/api/suppliers/1")["last_followup_at"] == master["last_followup_at"]


@pytest.mark.parametrize("user", [1, 6, 8, 10])
def test_item_write_restricted_roles(client, user):
    assert client.post("/api/suppliers/1/items", headers=headers(user), json=item_payload()).status_code == 403
    assert client.patch("/api/suppliers/1/items/1", headers=headers(user),
                        json={"available_stock": 25}).status_code == 403


def test_item_create_edit_and_cross_supplier_isolation(client):
    created = client.post("/api/suppliers/1/items", headers=headers(4), json=item_payload())
    assert created.status_code in (200, 201), created.text
    item_id = created.json()["id"]
    updated = client.patch(f"/api/suppliers/1/items/{item_id}", headers=headers(4),
                           json={"available_stock": 8, "unit_cost": "13.25", "status": "紧张预警"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["available_stock"] == 8
    assert Decimal(str(updated.json()["unit_cost"])) == Decimal("13.25")
    assert client.patch(f"/api/suppliers/2/items/{item_id}", headers=headers(),
                        json={"available_stock": 1}).status_code == 404
    assert client.post("/api/suppliers/2/items", headers=headers(4), json=item_payload()).status_code == 403
    duplicate = client.post("/api/suppliers/1/items", headers=headers(4), json=item_payload())
    assert duplicate.status_code == 409


@pytest.mark.parametrize("change", [{"available_stock": -1}, {"moq": 0}, {"lead_time_days": 0},
                                     {"unit_cost": "-1"}, {"status": "未知"}, {"supplier_id": 2}])
def test_invalid_inventory_write(client, change):
    assert client.post("/api/suppliers/1/items", headers=headers(), json=item_payload(**change)).status_code == 422


@pytest.mark.parametrize("user", [4, 5, 6, 7, 8, 9, 10])
def test_export_denied_roles(client, user):
    assert client.get("/api/suppliers/export", headers=headers(user)).status_code == 403


def test_csv_bom_formula_injection_and_scope(client):
    formulas = ["=1+1", "+SUM(A1)", "-2+3", "@SUM(A1)", "\t=1+1", "\r=1+1", "  =1+1"]
    with client.app.state.session_factory() as session:
        supplier = session.get(Supplier, 1)
        for field, value in zip(("supplier_name", "contact_name", "contact_info", "payment_terms",
                                 "remark", "support_detail", "source_channel"), formulas):
            if field != "source_channel":
                setattr(supplier, field, value)
        session.get(Supplier, 2).supplier_name = "  =1+1"
        session.commit()
    response = client.get("/api/suppliers/export", headers=headers())
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert "text/csv" in response.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 150
    for row in rows:
        for cell in row.values():
            if cell:
                assert cell[0] not in "=+-@\t\r"
                assert not cell.lstrip(" \t\r\n").startswith(("=", "+", "-", "@"))
    first = next(row for row in rows if row.get("id") == "1" or row.get("supplier_code") == get_ok(client, "/api/suppliers/1")["supplier_code"])
    assert first["supplier_name"].startswith("'")
    manager = client.get("/api/suppliers/export", headers=headers(3))
    assert manager.status_code == 200
    manager_rows = list(csv.DictReader(io.StringIO(manager.content.decode("utf-8-sig"))))
    assert len(manager_rows) == get_ok(client, "/api/suppliers", user=3)["total"]


def test_audit_diff_source_noop_and_scope(client):
    before = get_ok(client, "/api/suppliers/1")
    response = client.patch("/api/suppliers/1", headers=headers(4, "ai_skill"),
                           json={"remark": "审核后更新底价", "lead_time_days": 19})
    assert response.status_code == 200, response.text
    logs = get_ok(client, "/api/audit-logs", user=10, page_size=100)["items"]
    candidates = [log for log in logs if log["target_type"] == "supplier" and log["target_id"] == 1
                  and log["client_source"] == "ai_skill" and "remark" in log["changes_json"]]
    assert candidates
    diff = candidates[-1]["changes_json"]
    assert diff["remark"] == {"before": before["remark"], "after": "审核后更新底价"}
    assert diff["lead_time_days"] == {"before": before["lead_time_days"], "after": 19}
    assert candidates[-1]["user_id"] == 4
    with client.app.state.session_factory() as session:
        before_count = count(session, AuditLog)
    assert client.patch("/api/suppliers/1", headers=headers(4),
                        json={"remark": "审核后更新底价"}).status_code == 200
    with client.app.state.session_factory() as session:
        assert count(session, AuditLog) == before_count
    for user in (4, 5, 6, 8, 9):
        assert client.get("/api/audit-logs", headers=headers(user)).status_code == 403
    client.patch("/api/suppliers/2", headers=headers(5), json={"remark": "其他采购部门审计样本"})
    manager = get_ok(client, "/api/audit-logs", user=3, page_size=100)["items"]
    assert all(log["department_id"] == "procurement" for log in manager)
    assert "其他采购部门审计样本" not in json.dumps(manager, ensure_ascii=False)


def test_followup_stage_and_item_audits_are_recorded(client):
    client.post("/api/suppliers/1/followups", headers=headers(4, "ai_skill"),
                json=followup_payload(stage_after="观察整改"))
    client.patch("/api/suppliers/1/items/1", headers=headers(4), json={"available_stock": 42})
    logs = get_ok(client, "/api/audit-logs", user=1, page_size=100)["items"]
    assert any(log["target_type"] == "followup" and log["client_source"] == "ai_skill" for log in logs)
    assert any(log["target_type"] == "supplier" and "stage" in log["changes_json"] for log in logs)
    assert any(log["target_type"] == "supplier_item" and "available_stock" in log["changes_json"] for log in logs)


def test_denied_write_leaves_business_and_audit_unchanged(client):
    with client.app.state.session_factory() as session:
        before = (session.get(Supplier, 1).stage, count(session, AuditLog), count(session, SupplierFollowup))
    assert client.post("/api/suppliers/1/followups", headers=headers(4, "ai_skill"),
                       json=followup_payload(stage_after="冻结停用")).status_code == 403
    with client.app.state.session_factory() as session:
        after = (session.get(Supplier, 1).stage, count(session, AuditLog), count(session, SupplierFollowup))
        assert before == after


def test_no_physical_delete_or_mutable_history_endpoints(client):
    schema = client.get("/openapi.json").json()
    assert not any("delete" in methods for methods in schema["paths"].values())
    for path in ("/api/suppliers/1", "/api/suppliers/1/items/1", "/api/suppliers/1/followups/1"):
        assert client.delete(path, headers=headers()).status_code in (404, 405)
    for path in ("/api/audit-logs/1", "/api/suppliers/1/followups/1"):
        assert client.patch(path, headers=headers(), json={"content": "overwrite"}).status_code in (404, 405)


def test_collaborator_contact_duplicate_probe_does_not_identify_private_contact(client):
    """Being allowed to see a supplier name does not authorize a contact oracle."""
    private_contact = "collaborator-private-contact-19275@example.invalid"
    with client.app.state.session_factory() as session:
        session.get(Supplier, 2).contact_info = private_contact
        session.commit()
    response = get_ok(client, "/api/suppliers/duplicates", user=4, contact_info=private_contact)
    assert response["restricted_match"] is True
    assert 2 not in {row["id"] for row in response["matches"]}
    assert private_contact not in json.dumps(response)
    by_name = get_ok(client, "/api/suppliers/duplicates", user=4,
                     supplier_name=get_ok(client, "/api/suppliers/2", user=4)["supplier_name"])
    assert 2 in {row["id"] for row in by_name["matches"]}


def test_collaborator_hidden_contact_is_not_a_list_or_inventory_search_key(client):
    token = "COLLABORATOR-PRIVATE-CONTACT-77393"
    with client.app.state.session_factory() as session:
        row = session.get(Supplier, 2)
        row.contact_info = token
        row.payment_terms = token
        row.remark = token
        session.commit()
    assert get_ok(client, "/api/suppliers", user=4, keyword=token)["total"] == 0
    assert get_ok(client, "/api/suppliers/inventory", user=4, keyword=token)["total"] == 0
    assert_masked(get_ok(client, "/api/suppliers/2", user=4))


def test_collaborator_and_support_cannot_read_another_users_free_text(client):
    other_text = "PRIVATE-COST-TERMS-AND-PHONE-578133"
    own_text = "本人填写的质检结论-8766"
    with client.app.state.session_factory() as session:
        session.add_all([
            SupplierFollowup(supplier_id=2, operator_id=5, followup_date=datetime.now(),
                             followup_method="电话", content=other_text, next_plan=other_text,
                             result="持续洽谈"),
            SupplierFollowup(supplier_id=1, operator_id=4, followup_date=datetime.now(),
                             followup_method="电话", content=other_text, next_plan=other_text,
                             result="持续洽谈"),
            SupplierFollowup(supplier_id=1, operator_id=6, followup_date=datetime.now(),
                             followup_method="电话", content=own_text, result="持续洽谈"),
        ])
        session.commit()
    collaborator = get_ok(client, "/api/suppliers/2", user=4)
    support = get_ok(client, "/api/suppliers/1", user=6)
    assert other_text not in json.dumps(collaborator, ensure_ascii=False)
    assert other_text not in json.dumps(support, ensure_ascii=False)
    assert own_text in json.dumps(support, ensure_ascii=False)
    assert other_text in json.dumps(get_ok(client, "/api/suppliers/1", user=4), ensure_ascii=False)


@pytest.mark.parametrize("user,supplier_id", [(3, 2), (5, 1)])
def test_department_and_other_owner_cannot_mutate_invisible_supplier(client, user, supplier_id):
    for method, path, payload in (
        ("patch", f"/api/suppliers/{supplier_id}", {"remark": "out of scope"}),
        ("post", f"/api/suppliers/{supplier_id}/stage", {"stage": "观察整改"}),
        ("post", f"/api/suppliers/{supplier_id}/followups", followup_payload()),
        ("post", f"/api/suppliers/{supplier_id}/items", item_payload()),
    ):
        assert getattr(client, method)(path, headers=headers(user), json=payload).status_code == 404


def test_revoking_support_via_api_immediately_revokes_all_surfaces(client):
    changed = client.patch("/api/suppliers/1", headers=headers(4), json={"need_support": False})
    assert changed.status_code == 200, changed.text
    assert client.get("/api/suppliers/1", headers=headers(6)).status_code == 404
    assert client.post("/api/suppliers/1/followups", headers=headers(6),
                       json=followup_payload()).status_code == 404
    rows = get_ok(client, "/api/suppliers/inventory", user=6, page_size=100)["items"]
    assert 1 not in {row["supplier_id"] for row in rows}


@pytest.mark.parametrize("change", [
    {"available_stock": 2**63}, {"moq": 2**63}, {"available_stock": True},
    {"moq": 1.1}, {"unit_cost": "NaN"}, {"unit_cost": "Infinity"},
    {"unit_cost": "999999999999999.99"},
])
def test_inventory_rejects_sqlite_overflow_and_non_finite_numbers(client, change):
    response = client.post("/api/suppliers/1/items", headers=headers(), json=item_payload(**change))
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("path", [
    f"/api/suppliers/{2**63}", f"/api/suppliers/1/items/{2**63}",
])
def test_entity_identifiers_are_bounded_to_database_range(client, path):
    if "/items/" in path:
        response = client.patch(path, headers=headers(), json={"available_stock": 1})
    else:
        response = client.get(path, headers=headers())
    assert response.status_code == 422, response.text


def test_numeric_identity_out_of_range_is_unauthenticated(client):
    assert client.get("/api/suppliers", headers=headers(str(2**63))).status_code == 401


@pytest.mark.parametrize("change", [{"owner_id": 2**63}, {"collaborator_ids": [2**63]}])
def test_assignment_identifiers_are_bounded(client, change):
    response = client.post("/api/suppliers/1/assignment", headers=headers(),
                           json={"owner_id": 4, "collaborator_ids": [], **change})
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("field", ["grade", "stage", "contact_info", "need_support"])
def test_required_supplier_fields_cannot_be_nulled(client, field):
    response = client.patch("/api/suppliers/1", headers=headers(), json={field: None})
    assert response.status_code == 422


def test_zero_stock_zero_cost_and_nullable_item_lead_time_are_valid(client):
    response = client.post("/api/suppliers/1/items", headers=headers(),
                           json=item_payload(available_stock=0, unit_cost="0", lead_time_days=None))
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["available_stock"] == 0
    assert Decimal(str(row["unit_cost"])) == 0
    assert row["lead_time_days"] == get_ok(client, "/api/suppliers/1")["lead_time_days"]


def test_commit_failure_returns_conflict_before_response_and_rolls_back(client):
    """A commit-time constraint error must never send a successful response."""
    private_token = "COMMIT-PRIVATE-DETAIL-728183"
    with client.app.state.session_factory() as session:
        before = (session.get(Supplier, 1).remark, count(session, AuditLog))
    attempts = []

    def fail_once(_session):
        attempts.append(True)
        if len(attempts) == 1:
            raise IntegrityError("COMMIT", {"contact_info": private_token}, RuntimeError(private_token))

    factory = client.app.state.session_factory
    event.listen(factory, "before_commit", fail_once)
    try:
        response = client.patch("/api/suppliers/1", headers=headers(4), json={"remark": private_token})
        assert response.status_code == 409, response.text
        assert private_token not in response.text
        with factory() as session:
            assert (session.get(Supplier, 1).remark, count(session, AuditLog)) == before
        success = client.patch("/api/suppliers/1", headers=headers(4), json={"remark": "retry succeeded"})
        assert success.status_code == 200, success.text
        with factory() as session:
            assert session.get(Supplier, 1).remark == "retry succeeded"
            assert count(session, AuditLog) == before[1] + 1
    finally:
        event.remove(factory, "before_commit", fail_once)
    assert len(attempts) == 2


def test_very_long_numeric_identity_is_rejected_without_integer_conversion_error(client):
    response = client.get("/api/suppliers", headers=headers("9" * 4400))
    assert response.status_code == 401, response.text


@pytest.mark.parametrize("port", [8123, 9245])
def test_port_comes_from_environment_and_relative_database_is_cwd_independent(monkeypatch, tmp_path, port):
    monkeypatch.setenv("SRM_PORT", str(port))
    monkeypatch.chdir(tmp_path)
    settings = Settings(_env_file=None, database_url="sqlite:///./configured-srm.db")
    assert settings.port == port
    assert settings.database_url == "sqlite:///" + (BACKEND_DIR / "configured-srm.db").resolve().as_posix()


def test_port_has_no_implicit_python_default(monkeypatch):
    monkeypatch.delenv("SRM_PORT", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite:///:memory:")


def test_csv_unicode_whitespace_cannot_hide_formula_prefix(client):
    payloads = ["\ufeff=1+1", "\u00a0+SUM(1,2)", "\u200b@SUM(1,2)", "\ufeff\u00a0\t-2+3"]
    with client.app.state.session_factory() as session:
        for supplier_id, value in enumerate(payloads, 1):
            session.get(Supplier, supplier_id).supplier_name = value
        session.commit()
    response = client.get("/api/suppliers/export", headers=headers())
    assert response.status_code == 200, response.text
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    by_id = {int(row["id"]): row for row in rows}
    for supplier_id, value in enumerate(payloads, 1):
        assert by_id[supplier_id]["supplier_name"] == "'" + value


@pytest.mark.parametrize("user", [8, 9, 10])
@pytest.mark.parametrize("method,path", [
    ("post", "/api/suppliers"),
    ("patch", "/api/suppliers/1"),
    ("post", "/api/suppliers/1/stage"),
    ("post", "/api/suppliers/1/assignment"),
    ("post", "/api/suppliers/1/followups"),
    ("post", "/api/suppliers/1/items"),
    ("patch", "/api/suppliers/1/items/1"),
])
def test_read_only_roles_are_denied_before_write_body_validation(client, user, method, path):
    for payload in ({}, {"unknown_forbidden_field": "ignored?"}):
        response = getattr(client, method)(path, headers=headers(user), json=payload)
        assert response.status_code == 403, (path, payload, response.text)

