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
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from backend.core.config import BACKEND_DIR, Settings
from backend.core.database import create_tables
from backend.app import create_app
from backend.models import AuditLog, Role, Supplier, SupplierAttachment, SupplierFollowup, SupplierItem, SupplierType, Stage, User
from backend.seed_data import SERVICE_SUB_CATEGORIES, fixture_name, seed_database


SENSITIVE = {"unit_cost", "payment_terms", "estimated_annual_amount", "contact_info", "remark", "support_detail"}


def headers(user=2, source="web"):
    return {"X-User-Id": f"EMP{user:03d}" if isinstance(user, int) else user,
            "X-Client-Source": source}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(_env_file=None, database_url=f"sqlite:///{(tmp_path / 'test_srm.db').as_posix()}",
                              port=8001, demo_auth_enabled=True, ai_role_switch_strict=False,
                              uploads_dir=tmp_path / "uploads"))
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
        "supplier_type": "原材料", "grade": "待评估", "stage": "资质初审",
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


def test_additive_migration_preserves_rows_and_audit(client):
    engine = client.app.state.engine
    client.patch("/api/suppliers/1", headers=headers(), json={"remark": "迁移保留的审计记录"}).raise_for_status()
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE supplier_attachments")
        connection.exec_driver_sql("ALTER TABLE suppliers DROP COLUMN sub_category")
        connection.exec_driver_sql("ALTER TABLE suppliers DROP COLUMN last_followup_at")
        connection.exec_driver_sql("ALTER TABLE supplier_items DROP COLUMN completion_time_metric")
    create_tables(engine)
    create_tables(engine)
    with client.app.state.session_factory() as session:
        assert (count(session, Supplier), count(session, SupplierItem), count(session, SupplierFollowup)) == (150, 450, 600)
        assert count(session, AuditLog) == 1
        assert count(session, SupplierAttachment) == 0
    original = get_ok(client, "/api/suppliers/1")
    assert original["remark"] == "迁移保留的审计记录" and original["sub_category"] is None
    assert all(row["completion_time_metric"] is None for row in original["items"])
    assert original["last_followup_at"] == max(row["followup_date"] for row in original["followups"])


def test_service_custom_fields_filter_mask_and_export(client):
    created = client.post("/api/suppliers", headers=headers(), json=supplier_payload(
        supplier_type="服务外包", sub_category="=外部咨询分类",
    ))
    assert created.status_code == 201, created.text
    supplier_id = created.json()["id"]
    path = f"/api/suppliers/{supplier_id}"
    assert [row["id"] for row in get_ok(client, "/api/suppliers", user=8, sub_category="=外部咨询分类")["items"]] == [supplier_id]
    item = client.post(f"{path}/items", headers=headers(), json=item_payload(
        lead_time_days=None, completion_time_metric="@工作日内按成果验收",
    ))
    assert item.status_code == 201, item.text
    assert item.json()["lead_time_days"] is None and item.json()["completion_time_metric"] == "@工作日内按成果验收"
    item_url = f"{path}/items/{item.json()['id']}"
    too_long = client.patch(item_url, headers=headers(), json={"completion_time_metric": "超" * 201})
    assert too_long.status_code == 422
    updated = client.patch(item_url, headers=headers(), json={"completion_time_metric": "= 审核后四小时提交结果"})
    assert updated.status_code == 200 and updated.json()["completion_time_metric"] == "= 审核后四小时提交结果"
    public = get_ok(client, path, user=8)
    assert public["sub_category"] == "=外部咨询分类"
    assert public["items"][0]["completion_time_metric"] == "= 审核后四小时提交结果"
    assert public["items"][0]["lead_time_days"] is None and public["lead_time_days"] is None
    assert_masked(public)
    for route, field, expected in (
        ("/api/suppliers/export", "sub_category", "'=外部咨询分类"),
        ("/api/suppliers/inventory/export", "completion_time_metric", "'= 审核后四小时提交结果"),
    ):
        response = client.get(route, headers=headers())
        assert response.status_code == 200 and response.content.startswith(b"\xef\xbb\xbf")
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        assert any(row[field] == expected for row in rows)
        assert client.get(route, headers=headers(8)).status_code == 403
    assert client.patch(path, headers=headers(), json={"sub_category": "分" * 101}).status_code == 422
    changed = client.patch(path, headers=headers(), json={"supplier_type": "原材料"})
    assert changed.status_code == 200 and changed.json()["sub_category"] is None
    assert client.patch(path, headers=headers(), json={"sub_category": "无效分类"}).status_code == 422


def test_catalog_timing_depends_on_supplier_type_on_every_surface(client):
    material = get_ok(client, "/api/suppliers/1")["items"][0]
    service = get_ok(client, "/api/suppliers/40")["items"][0]
    assert client.post("/api/suppliers/40/items", headers=headers(), json=item_payload()).status_code == 422
    assert client.post("/api/suppliers/1/items", headers=headers(),
                       json=item_payload(completion_time_metric="客户自定义验收时限")).status_code == 422
    assert client.patch(f"/api/suppliers/40/items/{service['id']}", headers=headers(),
                        json={"lead_time_days": 5}).status_code == 422
    assert client.patch(f"/api/suppliers/1/items/{material['id']}", headers=headers(),
                        json={"completion_time_metric": "客户自定义验收时限"}).status_code == 422
    with client.app.state.session_factory() as session:
        session.get(SupplierItem, service["id"]).lead_time_days = 5
        session.get(SupplierItem, service["id"]).completion_time_metric = "收齐材料后四小时复核"
        session.get(SupplierItem, material["id"]).completion_time_metric = "旧库的历史字段"
        session.commit()
    for user in (3, 8):
        directory_item = get_ok(client, "/api/suppliers/40", user=user)["items"][0]
        assert directory_item["lead_time_days"] is None
        assert directory_item["completion_time_metric"] == "收齐材料后四小时复核"
        ledger = get_ok(client, "/api/suppliers/inventory", user=user, page_size=100,
                        keyword="SUP-2026-0040")["items"]
        assert next(row for row in ledger if row["id"] == service["id"])["lead_time_days"] is None
        material_row = get_ok(client, "/api/suppliers/1", user=user)["items"][0]
        assert material_row["lead_time_days"] > 0 and material_row["completion_time_metric"] is None
    with client.app.state.session_factory() as session:
        assert session.get(SupplierItem, service["id"]).lead_time_days == 5
        assert session.get(SupplierItem, material["id"]).completion_time_metric == "旧库的历史字段"


def test_all_service_sub_categories_are_seeded_and_filterable(client):
    services = get_ok(client, "/api/suppliers", user=8, supplier_type="服务外包", page_size=100)
    assert services["total"] == sum(1 for row in services["items"]) > 0
    counts = Counter(row["sub_category"] for row in services["items"])
    assert set(counts) == set(SERVICE_SUB_CATEGORIES)
    assert max(counts.values()) - min(counts.values()) <= 1
    for category in SERVICE_SUB_CATEGORIES:
        filtered = get_ok(client, "/api/suppliers", user=8, sub_category=category, page_size=100)
        assert filtered["total"] == counts[category]
        assert all(row["supplier_type"] == "服务外包" and row["sub_category"] == category for row in filtered["items"])
    for sku in ("SKU-A100", "SKU-B200"):
        inventory = get_ok(client, "/api/suppliers/inventory", user=8, sku=sku, only_qualified=True, page_size=100)
        assert len({row["supplier_id"] for row in inventory["items"]}) > 1


def test_v2_replay_preserves_historical_authors_and_custom_category(client):
    with client.app.state.session_factory() as session:
        session.get(User, 5).department_id = "procurement_other"
        session.add_all([
            User(id=1, employee_code="EMP001", name="旧董事长", job_title="董事长", role=Role.DECISION_MAKER, department_id="company"),
            User(id=7, employee_code="EMP007", name="旧法务", job_title="法务", role=Role.PRESALES_SUPPORT, department_id="legal"),
            User(id=9, employee_code="EMP009", name="旧市场", job_title="市场", role=Role.MARKETING, department_id="marketing"),
        ])
        session.flush()
        service = session.get(Supplier, 40)
        service.sub_category = "合同复核专线"
        service.support_assignee_id = 7
        misplaced = session.get(Supplier, 39)
        misplaced.supplier_type = SupplierType.OUTSOURCING
        misplaced.supplier_name = fixture_name(39, SupplierType.OUTSOURCING)
        session.get(Supplier, 2).department_id = "procurement_other"
        followup = session.scalar(select(SupplierFollowup).where(SupplierFollowup.supplier_id == 40).limit(1))
        followup.operator_id = 7
        historical_followup = followup.id
        session.add(AuditLog(user_id=7, client_source="web", action="update", target_type="supplier", target_id=40,
                             department_id="procurement_other", changes_json={"remark": {"before": None, "after": "历史归属"}}))
        session.commit()
        seed_database(session)
        seed_database(session)
        assert (count(session, Supplier), count(session, SupplierItem), count(session, SupplierFollowup)) == (150, 450, 600)
        assert session.get(Supplier, 40).sub_category == "合同复核专线"
        assert session.get(Supplier, 40).support_assignee_id == 7
        assert session.get(Supplier, 39).supplier_type == SupplierType.OUTSOURCING
        assert session.get(Supplier, 2).department_id == "procurement_other"
        assert session.get(SupplierFollowup, historical_followup).operator_id == 7
        assert all(not session.get(User, user).is_active for user in (1, 7, 9))
    audits = get_ok(client, "/api/audit-logs", user=3)["items"]
    assert [(row["user_id"], row["department_id"], row["changes_json"]) for row in audits] == [
        (7, "procurement_other", {"remark": {"before": None, "after": "历史归属"}}),
    ]
    for retired in (1, 7, 9):
        for source in ("web", "ai_skill"):
            assert client.get("/api/suppliers", headers=headers(retired, source)).status_code == 401
            assert client.post("/api/suppliers", headers=headers(retired, source), json=supplier_payload()).status_code == 401


def test_attachment_upload_audit_and_download_scope(client):
    api = "/api/suppliers/1/attachments"
    source = headers(4, "ai_skill")
    data = b"%PDF-1.4\nSample certificate"
    response = client.post(api, headers=source, files={"file": ("资质.pdf", data, "text/html")}, data={"category": "资格证明"})
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["original_filename"] == "资质.pdf" and row["size_bytes"] == len(data)
    assert row["content_type"] == "application/pdf" and row["category"] == "资格证明"
    assert row["client_source"] == "ai_skill" and row["uploaded_by"] == 4
    assert "storage_name" not in row
    files = list(client.app.state.settings.uploads_dir.iterdir())
    assert len(files) == 1 and re.fullmatch(r"[0-9a-f]{32}\.pdf", files[0].name)
    path = f"{api}/{row['id']}/download"
    for user in (2, 3, 4, 10):
        assert get_ok(client, api, user=user)["items"] == [row]
        download = client.get(path, headers=headers(user))
        assert download.status_code == 200 and download.content == data
        assert download.headers["content-disposition"].startswith("attachment")
        assert download.headers["x-content-type-options"] == "nosniff"
    for user in (5, 6, 8, 11):
        assert client.get(api, headers=headers(user)).status_code == 403
        assert client.get(path, headers=headers(user)).status_code == 403
    assert client.get(path, headers=headers(5, "ai_skill")).status_code == 403
    assert client.get(path, headers=headers(7)).status_code == 401
    assert client.get(path.replace("/suppliers/1/", "/suppliers/2/"), headers=headers()).status_code == 404
    assert client.get("/uploads/" + files[0].name, headers=headers()).status_code == 404
    assert client.delete(path.removesuffix("/download"), headers=headers()).status_code in (404, 405)
    logs = get_ok(client, "/api/audit-logs", user=10)["items"]
    entry = next(log for log in logs if log["action"] == "upload_attachment")
    assert entry["target_id"] == 1 and entry["client_source"] == "ai_skill"
    assert entry["changes_json"]["attachment_id"] == {"before": None, "after": row["id"]}
    assert entry["changes_json"]["original_filename"] == {"before": None, "after": "资质.pdf"}
    assert "storage_name" not in entry["changes_json"]
    assert client.patch("/api/suppliers/1", headers=headers(4), json={"need_support": False}).status_code == 200
    assert client.get(api, headers=headers(6)).status_code == 403
    assert client.get(path, headers=headers(6)).status_code == 403


def test_attachment_rejection_and_rollback(client, monkeypatch):
    from backend.services import attachments

    api = "/api/suppliers/1/attachments"
    for user in (6, 8, 10):
        assert client.post(api, headers=headers(user), files={"file": ("doc.pdf", b"%PDF")}).status_code == 403
    assert client.post(api, headers=headers(5), files={"file": ("doc.pdf", b"%PDF")}).status_code == 403
    assert client.post(api, headers=headers(5, "ai_skill"), files={"file": ("doc.pdf", b"%PDF")}).status_code == 403
    for filename, body, expected in (
        ("doc.pdf.exe", b"bad", 422), ("empty.png", b"", 422), ("big.pdf", b"x" * (10 * 1024 * 1024 + 1), 413),
        ("huge.pdf", b"x" * (10 * 1024 * 1024 + 65536), 413),
    ):
        response = client.post(api, headers=headers(), files={"file": (filename, body)})
        assert response.status_code == expected, response.text
    assert client.post(api, headers=headers(), files={"file": ("doc.pdf", b"%PDF")}, data={"category": "非法"}).status_code == 422

    def fail_audit(*args, **kwargs):
        raise HTTPException(409, "模拟审计提交失败")

    monkeypatch.setattr(attachments, "record_diff", fail_audit)
    assert client.post(api, headers=headers(), files={"file": ("retry.pdf", b"%PDF")}).status_code == 409
    assert get_ok(client, api)["items"] == []
    assert get_ok(client, "/api/audit-logs", user=10)["items"] == []
    assert not list(client.app.state.settings.uploads_dir.iterdir())


def test_attachment_commits_once_and_removes_file_when_commit_fails(client):
    factory = client.app.state.session_factory
    attempts = []

    def observe_commit(_session):
        attempts.append(True)
        if len(attempts) == 2:
            raise IntegrityError("COMMIT", None, RuntimeError("attachment commit rejected"))

    api = "/api/suppliers/1/attachments"
    event.listen(factory, "before_commit", observe_commit)
    try:
        for filename, status in (("accepted.pdf", 201), ("rolled-back.pdf", 409)):
            result = client.post(api, headers=headers(), files={"file": (filename, b"%PDF")})
            assert result.status_code == status, result.text
    finally:
        event.remove(factory, "before_commit", observe_commit)
    assert len(attempts) == 2
    assert [row["original_filename"] for row in get_ok(client, api)["items"]] == ["accepted.pdf"]
    assert len(list(client.app.state.settings.uploads_dir.iterdir())) == 1
    assert [log["changes_json"]["original_filename"]["after"]
            for log in get_ok(client, "/api/audit-logs", user=10)["items"]] == ["accepted.pdf"]


def test_ai_business_mutations_roll_back_when_audit_cannot_be_saved(client):
    engine = client.app.state.engine
    factory = client.app.state.session_factory
    with factory() as session:
        service_item_id = session.scalar(select(SupplierItem.id).where(SupplierItem.supplier_id == 40).order_by(SupplierItem.id))
        before = (count(session, Supplier), count(session, SupplierItem), count(session, AuditLog),
                  session.get(Supplier, 1).remark, session.get(SupplierItem, service_item_id).completion_time_metric)

    def reject_audit(_connection, _cursor, statement, parameters, _context, _executemany):
        if statement.startswith("INSERT INTO audit_logs"):
            raise IntegrityError(statement, parameters, RuntimeError("audit insert rejected"))

    event.listen(engine, "before_cursor_execute", reject_audit)
    try:
        for method, path, payload in (
            ("POST", "/api/suppliers", supplier_payload(owner_id=None)),
            ("PATCH", "/api/suppliers/1", {"remark": "禁止落库"}),
            ("POST", "/api/suppliers/1/items", item_payload()),
            ("PATCH", f"/api/suppliers/40/items/{service_item_id}", {"completion_time_metric": "禁止落库"}),
        ):
            response = client.request(method, path, headers=headers(3, "ai_skill"), json=payload)
            assert response.status_code == 409, response.text
            with factory() as session:
                assert (count(session, Supplier), count(session, SupplierItem), count(session, AuditLog),
                        session.get(Supplier, 1).remark, session.get(SupplierItem, service_item_id).completion_time_metric) == before
    finally:
        event.remove(engine, "before_cursor_execute", reject_audit)


def test_ai_expert_cannot_assign_or_create_restricted_duplicate(client):
    actor = headers(4, "ai_skill")
    response = client.post("/api/suppliers", headers=actor, json=supplier_payload(owner_id=None, collaborator_ids=[5]))
    assert response.status_code == 403
    response = client.post("/api/suppliers/1/assignment", headers=actor, json={"owner_id": 4, "collaborator_ids": [5]})
    assert response.status_code == 403
    for user, source in ((4, "web"), (4, "ai_skill"), (2, "ai_skill"), (3, "ai_skill")):
        request_headers = headers(user, source)
        response = client.post("/api/suppliers", headers=request_headers,
                               json=supplier_payload(owner_id=None, support_assignee_id=5))
        assert response.status_code == 403
        response = client.patch("/api/suppliers/1", headers=request_headers, json={"support_assignee_id": 5})
        assert response.status_code == 403
    restricted_contact = "srm-ai-restricted-duplicate@example.invalid"
    with client.app.state.session_factory() as session:
        session.get(Supplier, 2).contact_info = restricted_contact
        session.commit()
    duplicates = get_ok(client, "/api/suppliers/duplicates", user=4, source="ai_skill", contact_info=restricted_contact)
    assert duplicates == {"matches": [], "restricted_match": True}
    response = client.post("/api/suppliers", headers=actor, json=supplier_payload(owner_id=None, contact_info=restricted_contact))
    assert response.status_code == 409 and restricted_contact not in response.text
    with client.app.state.session_factory() as session:
        assert count(session, Supplier) == 150 and count(session, AuditLog) == 0


def test_seed_counts_roles_and_reentrant_preserve_edits(client):
    with client.app.state.session_factory() as session:
        assert count(session, User) == 8
        assert count(session, Supplier) == 150
        assert count(session, SupplierItem) == 450
        assert count(session, SupplierFollowup) == 600
        assert set(session.scalars(select(Supplier.supplier_type))) == set(SupplierType)
        assert sorted(Counter(session.scalars(select(Supplier.stage))).values()) == [25] * 6
        assert sorted(Counter(session.scalars(select(Supplier.grade))).values()) == [37, 37, 38, 38]
        suppliers = list(session.scalars(select(Supplier)))
        assert len({row.supplier_name for row in suppliers}) == 150
        assert all(re.search(r"^\d{3}\*{4}\d{4}; \S+@example\.invalid$", row.contact_info) for row in suppliers)
        assert all(row.supplier_name.endswith(("有限公司", "有限责任公司"))
                   and not re.search(r"示例|脱敏|测试|\d", row.supplier_name) for row in suppliers)
        assert all(re.fullmatch(r"[\u4e00-\u9fff]{2,3}", row.contact_name) for row in suppliers)
        assert set(session.scalars(select(User.employee_code))) == {f"EMP{i:03d}" for i in (2, 3, 4, 5, 6, 8, 10, 11)}
        assert Counter(row.owner_id for row in suppliers) == {4: 38, 5: 38, 6: 37, 11: 37}
        assert {row.department_id for row in suppliers} == {"市场部", "销售部"}
        assert sum(row.need_support and row.support_assignee_id == 6 for row in suppliers) == 31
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
    app = create_app(Settings(_env_file=None, database_url=f"sqlite:///{(tmp_path / 'off.db').as_posix()}",
                              port=8001, demo_auth_enabled=False))
    with TestClient(app) as http:
        with app.state.session_factory() as session:
            seed_database(session)
            session.commit()
        assert http.get("/api/suppliers", headers=headers(2)).status_code == 401


def test_employee_directory_is_authenticated(client):
    assert client.get("/api/users").status_code == 401
    for user in (2, 3, 4, 5, 6, 10, 11):
        rows = get_ok(client, "/api/users", user=user)
        assert {row["id"] for row in rows} == {2, 3, 4, 5, 6, 10, 11}
        assert {row["department_id"] for row in rows} == {"总裁办", "市场部", "销售部"}
    assert [row["id"] for row in get_ok(client, "/api/users", user=8)] == [8]


@pytest.mark.parametrize("user", [2, 3, 8])
def test_global_directory_scopes(client, user):
    assert get_ok(client, "/api/suppliers", user=user)["total"] == 150


def test_admin_has_post_admission_access_with_sensitive_fields(client):
    allowed = {"合格准入", "观察整改", "冻结停用"}
    rows = get_ok(client, "/api/suppliers", user=10, page_size=100)["items"]
    assert {row["stage"] for row in rows} == allowed
    assert all({"contact_info", "estimated_annual_amount", "payment_terms"} <= row.keys() for row in rows)
    inventory = get_ok(client, "/api/suppliers/inventory", user=10, page_size=100)["items"]
    assert all(row["stage"] in allowed and "unit_cost" in row for row in inventory)
    assert client.get("/api/suppliers/2", headers=headers(10)).status_code == 404
    assert client.get("/api/suppliers/999999", headers=headers(10)).status_code == 404
    assert client.get("/api/audit-logs", headers=headers(10)).status_code == 200


def test_experts_share_catalog_and_mask_other_owners(client):
    for user, own, other in ((4, 1, 2), (5, 2, 1), (6, 3, 1), (11, 4, 1)):
        for source in ("web", "ai_skill"):
            assert get_ok(client, "/api/suppliers", user=user, source=source)["total"] == 150
            detail = get_ok(client, f"/api/suppliers/{other}", user=user, source=source)
            assert {"owner_id", "last_followup_at", "created_at", "stage", "items"} <= detail.keys()
            assert_masked(detail)
            inventory = get_ok(client, "/api/suppliers/inventory", user=user, source=source,
                               keyword=f"SUP-2026-{other:04}")["items"]
            assert len(inventory) == 3
            assert_masked(inventory)
            assert "unit_cost" in get_ok(client, f"/api/suppliers/{own}", user=user, source=source)["items"][0]
            assert client.get(f"/api/suppliers/{other}/attachments", headers=headers(user, source)).status_code == 403
            assert client.get("/api/audit-logs", headers=headers(user, source)).status_code == 403


def test_admin_scope_updates_with_stage(client):
    assert get_ok(client, "/api/suppliers/1", user=10)["id"] == 1
    client.post("/api/suppliers/1/stage", headers=headers(2), json={"stage": "商务议价"}).raise_for_status()
    assert client.get("/api/suppliers/1", headers=headers(10)).status_code == 404
    assert client.get("/api/suppliers/1/attachments", headers=headers(10)).status_code == 404
    assert get_ok(client, "/api/suppliers/inventory", user=10, keyword="SUP-2026-0001")["total"] == 0
    client.post("/api/suppliers/1/stage", headers=headers(3), json={"stage": "观察整改"}).raise_for_status()
    assert get_ok(client, "/api/suppliers/1", user=10)["stage"] == "观察整改"


@pytest.mark.parametrize("source", ["web", "ai_skill"])
@pytest.mark.parametrize("path", ["/api/suppliers/export", "/api/suppliers/duplicates", "/api/suppliers/inventory/export"])
def test_system_admin_cannot_export_or_probe_duplicates(client, path, source):
    assert client.get(path, headers=headers(10, source)).status_code == 403


@pytest.mark.parametrize("user", [8])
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


def test_v2_pools_recent_order_and_stage_transitions(client):
    today = datetime.now().replace(microsecond=0)
    with client.app.state.session_factory() as session:
        for identity, stage, followed, created in (
            (1, Stage.QUALIFICATION_REVIEW, today - timedelta(days=1), today - timedelta(days=100)),
            (2, Stage.SAMPLE_TESTING, None, today),
            (3, Stage.NEGOTIATION, today - timedelta(hours=3), today - timedelta(days=2)),
        ):
            row = session.get(Supplier, identity)
            row.stage, row.last_followup_at, row.created_at = stage, followed, created
        session.commit()
    def first_ids(pool):
        return [row["id"] for row in get_ok(client, "/api/suppliers", pool=pool)["items"]]
    assert first_ids("admission")[:3] == [2, 3, 1]
    assert not ({1, 2, 3} & set(first_ids("qualified")))
    client.post("/api/suppliers/1/followups", headers=headers(4),
                json=followup_payload(followup_date=(today + timedelta(seconds=1)).isoformat())).raise_for_status()
    assert first_ids("admission")[:3] == [1, 2, 3]
    client.post("/api/suppliers/1/stage", headers=headers(3), json={"stage": "合格准入"}).raise_for_status()
    assert 1 not in first_ids("admission") and first_ids("qualified")[0] == 1
    client.patch("/api/suppliers/1", headers=headers(3), json={"stage": "观察整改"}).raise_for_status()
    assert 1 not in first_ids("qualified") and first_ids("risk")[0] == 1
    assert client.get("/api/suppliers", headers=headers(), params={"stage": "初次寻源"}).status_code == 422
    assert client.post("/api/suppliers/1/stage", headers=headers(), json={"stage": "初次寻源"}).status_code == 422
    assert client.get("/api/suppliers", headers=headers(), params={"qualification_status": "alert"}).status_code == 422


def test_v2_multiselect_is_union_within_fields_and_intersection_across_fields(client):
    today = date.today()
    with client.app.state.session_factory() as session:
        for identity, supplier_type, sub_category, stage, expires, status in (
            (1, SupplierType.HARDWARE, None, Stage.QUALIFIED, today, "正常供货"),
            (2, SupplierType.OUTSOURCING, "知识产权", Stage.RECTIFICATION, today - timedelta(days=1), "紧张预警"),
            (3, SupplierType.OUTSOURCING, "咨询服务", Stage.NEGOTIATION, None, "暂停供货"),
        ):
            row = session.get(Supplier, identity)
            row.supplier_type, row.sub_category, row.stage, row.qualification_expire_at = supplier_type, sub_category, stage, expires
            row.grade = "A级核心" if identity == 1 else "B级常规"
            for item in row.items:
                item.status = status
        session.commit()
    pairs = [
        ("supplier_type", "硬件设备"), ("supplier_type", "服务外包"),
        ("stage", "合格准入"), ("stage", "观察整改"),
        ("grade", "A级核心"), ("grade", "B级常规"),
        ("qualification_status", "expiring"), ("qualification_status", "expired"),
        ("item_status", "紧张预警"), ("item_status", "正常供货"),
        ("owner_id", "4"), ("owner_id", "5"), ("keyword", "华东恒瑞"),
    ]
    csv_params = {}
    for field, value in pairs:
        csv_params.setdefault(field, []).append(value)
    csv_params = {field: ",".join(values) for field, values in csv_params.items()}
    for path, key, count_rows in (("/api/suppliers", "id", 2), ("/api/suppliers/inventory", "supplier_id", 6)):
        result = client.get(path, headers=headers(3), params=pairs).json()
        assert result["total"] == count_rows and {row[key] for row in result["items"]} == {1, 2}
        assert client.get(path, headers=headers(3), params=csv_params).json() == result
    subcategories = get_ok(client, "/api/suppliers", sub_category="知识产权,咨询服务")
    assert {2, 3} <= {row["id"] for row in subcategories["items"]}
    invalid = client.get("/api/suppliers", headers=headers(), params={"qualification_status": "valid,not-a-state"})
    assert invalid.status_code == 422


def test_inventory_lead_time_fallback_and_explicit_override(client):
    with client.app.state.session_factory() as session:
        supplier = session.get(Supplier, 1)
        supplier.lead_time_days = 13
        items = list(session.scalars(select(SupplierItem).where(SupplierItem.supplier_id == 1).order_by(SupplierItem.id)))
        items[0].lead_time_days = None
        items[1].lead_time_days = 2
        first, second = items[0].id, items[1].id
        session.commit()
    rows = get_ok(client, "/api/suppliers/inventory", keyword="SUP-2026-0001")["items"]
    by_id = {row["id"]: row for row in rows}
    assert by_id[first]["lead_time_days"] == 13
    assert by_id[second]["lead_time_days"] == 2


def test_dashboard_uses_role_and_post_admission_scope(client):
    all_summary = get_ok(client, "/api/suppliers/summary")
    assert all_summary["total"] == 150
    assert all_summary["qualified_count"] > 0
    assert all_summary["tight_inventory_count"] > 0
    alerts = get_ok(client, "/api/suppliers/alerts")
    assert len(alerts["qualification_expired"]) == all_summary["qualification_expired_count"] == 7
    assert len(alerts["qualification_expiring"]) == all_summary["qualification_expiring_count"] == 22
    assert len(alerts["tight_inventory"]) == all_summary["tight_inventory_count"] == 78
    assert alerts["overdue"] and all(row["followup_overdue"] for row in alerts["overdue"])
    assert 1 in {row["id"] for row in alerts["overdue"]}
    assert any(row["supplier_id"] == 1 and row["sku_code"] == "SKU-A100" for row in alerts["tight_inventory"])
    assert Decimal(str(all_summary["estimated_annual_amount"])) > 0
    assert len(all_summary["by_type"]) == 6
    manager_summary = get_ok(client, "/api/suppliers/summary", user=3)
    assert manager_summary["total"] == get_ok(client, "/api/suppliers", user=3)["total"]
    assert manager_summary["total"] == all_summary["total"]
    with client.app.state.session_factory() as session:
        session.get(Supplier, 2).department_id = "other"
        session.commit()
    assert get_ok(client, "/api/suppliers/summary", user=3)["total"] == 150
    assert get_ok(client, "/api/suppliers/summary", user=10)["total"] == 75
    for user in (4, 5, 6, 8, 11):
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
    restricted = get_ok(client, "/api/suppliers/duplicates", user=4, source="ai_skill", contact_info=outside["contact_info"])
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


@pytest.mark.parametrize("user", [8, 10])
def test_unauthorized_duplicate_probe_is_denied(client, user):
    assert client.get("/api/suppliers/duplicates", headers=headers(user),
                      params={"contact_info": "private"}).status_code == 403


@pytest.mark.parametrize("user", [8, 10])
def test_create_supplier_denied_roles(client, user):
    assert client.post("/api/suppliers", headers=headers(user), json=supplier_payload()).status_code == 403


@pytest.mark.parametrize("user", [2, 3, 4, 5, 6, 11])
def test_supplier_create_unique_business_code(client, user):
    owner_id = None if user in (4, 5, 6, 11) else 4
    response = client.post("/api/suppliers", headers=headers(user), json=supplier_payload(owner_id=owner_id))
    assert response.status_code in (200, 201), response.text
    row = response.json()
    assert row["stage"] == "资质初审"
    assert re.fullmatch(r"SUP-\d{4}-\d{4,}", row["supplier_code"])
    other = client.post("/api/suppliers", headers=headers(user),
                        json=supplier_payload(supplier_name="另一家全新测试企业", contact_info="another@example.invalid", owner_id=owner_id))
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


@pytest.mark.parametrize("user", [6, 8, 10])
def test_supplier_edit_denied_roles(client, user):
    assert client.patch("/api/suppliers/1", headers=headers(user), json={"remark": "changed"}).status_code == 403


def test_buyer_cannot_edit_collaboration_or_self_assign(client):
    assert client.patch("/api/suppliers/2", headers=headers(4), json={"remark": "changed"}).status_code == 403
    response = client.patch("/api/suppliers/1", headers=headers(4), json={"owner_id": 5})
    assert response.status_code in (403, 422)
    assert get_ok(client, "/api/suppliers/1")["owner_id"] == 4
    assert client.post("/api/suppliers", headers=headers(4), json=supplier_payload(owner_id=4)).status_code == 403
    assert client.post("/api/suppliers", headers=headers(4), json=supplier_payload(owner_id=5)).status_code == 403


def test_assignment_role_scope_and_validation(client):
    for user in (4, 5, 6, 8, 10):
        assert client.post("/api/suppliers/1/assignment", headers=headers(user),
                           json={"owner_id": 5, "collaborator_ids": []}).status_code == 403
    invalid = client.post("/api/suppliers/1/assignment", headers=headers(),
                          json={"owner_id": 8, "collaborator_ids": []})
    assert invalid.status_code == 422
    assigned = client.post("/api/suppliers/1/assignment", headers=headers(3),
                           json={"owner_id": 5, "collaborator_ids": [4]})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["owner_id"] == 5
    assert assigned.json()["department_id"] == "市场部"
    with client.app.state.session_factory() as session:
        session.get(User, 5).department_id = "other"
        session.commit()
    outside = client.post("/api/suppliers/1/assignment", headers=headers(3), json={"owner_id": 5, "collaborator_ids": []})
    assert outside.status_code == 200
    for leader in (2, 3):
        assert client.post("/api/suppliers/1/assignment", headers=headers(leader, "ai_skill"),
                           json={"owner_id": 5}).status_code == 403
    assert client.get("/api/suppliers/1", headers=headers(3)).status_code == 200


@pytest.mark.parametrize("user,supplier_id", [(2, 1), (3, 1), (4, 1), (5, 2), (6, 3), (11, 4), (10, 1)])
def test_ai_freeze_is_blocked_in_all_existing_supplier_paths(client, user, supplier_id):
    for method, path, payload in (
        ("post", f"/api/suppliers/{supplier_id}/stage", {"stage": "冻结停用"}),
        ("patch", f"/api/suppliers/{supplier_id}", {"stage": "冻结停用"}),
        ("post", f"/api/suppliers/{supplier_id}/followups", followup_payload(stage_after="冻结停用")),
    ):
        response = getattr(client, method)(path, headers=headers(user, "ai_skill"), json=payload)
        assert response.status_code == 403, (path, response.text)
    assert get_ok(client, f"/api/suppliers/{supplier_id}")["stage"] != "冻结停用"


@pytest.mark.parametrize("source", ["web", "ai_skill"])
def test_buyer_cannot_freeze_on_create(client, source):
    response = client.post("/api/suppliers", headers=headers(4, source),
                           json=supplier_payload(stage="冻结停用", owner_id=None))
    assert response.status_code == 403


@pytest.mark.parametrize("user", [2, 3])
def test_ai_privileged_create_cannot_freeze(client, user):
    assert client.post("/api/suppliers", headers=headers(user, "ai_skill"),
                       json=supplier_payload(stage="冻结停用", owner_id=None)).status_code == 403


@pytest.mark.parametrize("user", [2, 3])
def test_web_privileged_freeze(client, user):
    response = client.post("/api/suppliers/1/stage", headers=headers(user), json={"stage": "冻结停用"})
    assert response.status_code == 200, response.text
    assert get_ok(client, "/api/suppliers/1")["stage"] == "冻结停用"


def test_regular_stage_buyer_and_support_boundaries(client):
    response = client.post("/api/suppliers/1/stage", headers=headers(4, "ai_skill"),
                           json={"stage": "观察整改"})
    assert response.status_code == 200, response.text
    assert client.post("/api/suppliers/1/stage", headers=headers(6),
                       json={"stage": "商务议价"}).status_code == 403
    assert client.post("/api/suppliers/1/stage", headers=headers(4),
                       json={"stage": "冻结停用"}).status_code == 403
    assert client.post("/api/suppliers/1/stage", headers=headers(8),
                       json={"stage": "商务议价"}).status_code == 403


@pytest.mark.parametrize("user", [8, 10])
def test_service_identity_read_only_and_admin_followup_only(client, user):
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
            assert response.status_code == (201 if user == 10 and path.endswith("/followups") else 403), (path, response.text)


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
                       json=followup_payload()).status_code == 403
    supported = client.post("/api/suppliers/1/followups", headers=headers(10), json=followup_payload(content="质检意见"))
    assert supported.status_code in (200, 201), supported.text
    assert client.post("/api/suppliers/1/followups", headers=headers(6),
                       json=followup_payload(stage_after="合格准入")).status_code == 403
    assert client.post("/api/suppliers/2/followups", headers=headers(6),
                       json=followup_payload()).status_code == 403


def test_backdated_followup_does_not_regress_latest_time(client):
    master = get_ok(client, "/api/suppliers/1")
    response = client.post("/api/suppliers/1/followups", headers=headers(4),
                           json=followup_payload(followup_date="2000-01-01T10:00:00"))
    assert response.status_code in (200, 201), response.text
    assert get_ok(client, "/api/suppliers/1")["last_followup_at"] == master["last_followup_at"]


@pytest.mark.parametrize("user", [6, 8, 10])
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


@pytest.mark.parametrize("user", [4, 5, 6, 8, 10])
def test_export_denied_roles(client, user):
    for route in ("/api/suppliers/export", "/api/suppliers/inventory/export"):
        assert client.get(route, headers=headers(user)).status_code == 403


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
    for user in (4, 5, 6, 8):
        assert client.get("/api/audit-logs", headers=headers(user)).status_code == 403
    client.patch("/api/suppliers/2", headers=headers(5), json={"remark": "同一采购部门审计样本"}).raise_for_status()
    with client.app.state.session_factory() as session:
        session.get(Supplier, 3).department_id = "other"
        session.commit()
    client.patch("/api/suppliers/3", headers=headers(2), json={"remark": "其他采购部门审计样本"}).raise_for_status()
    manager = get_ok(client, "/api/audit-logs", user=3, page_size=100)["items"]
    assert {"市场部", "other"} <= {log["department_id"] for log in manager}
    assert "同一采购部门审计样本" in json.dumps(manager, ensure_ascii=False)
    assert "其他采购部门审计样本" in json.dumps(manager, ensure_ascii=False)


def test_audit_operator_filter_counts_before_pagination_and_keeps_permissions(client):
    for index, (supplier, user) in enumerate(((1, 4), (2, 3), (1, 4))):
        response = client.patch(f"/api/suppliers/{supplier}", headers=headers(user), json={"remark": f"审计筛选 {index}"})
        assert response.status_code == 200
    query = {"user_id": 4, "action": "update", "page_size": 1}
    first = get_ok(client, "/api/audit-logs", user=10, page=1, **query)
    second = get_ok(client, "/api/audit-logs", user=2, page=2, **query)
    assert first["total"] == second["total"] == 2
    assert [row["user_id"] for row in first["items"] + second["items"]] == [4, 4]
    assert first["items"][0]["id"] > second["items"][0]["id"]
    assert client.get("/api/audit-logs", headers=headers(4), params=query).status_code == 403
    assert client.get("/api/audit-logs", headers=headers(2), params={"user_id": 0}).status_code == 422


def test_followup_stage_and_item_audits_are_recorded(client):
    client.post("/api/suppliers/1/followups", headers=headers(4, "ai_skill"),
                json=followup_payload(stage_after="观察整改"))
    client.patch("/api/suppliers/1/items/1", headers=headers(4), json={"available_stock": 42})
    logs = get_ok(client, "/api/audit-logs", user=2, page_size=100)["items"]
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


@pytest.mark.parametrize("user,supplier_id", [(4, 2), (5, 3), (6, 4), (11, 1)])
def test_experts_cannot_mutate_another_owners_supplier(client, user, supplier_id):
    for method, path, payload in (
        ("patch", f"/api/suppliers/{supplier_id}", {"remark": "out of scope"}),
        ("post", f"/api/suppliers/{supplier_id}/stage", {"stage": "观察整改"}),
        ("post", f"/api/suppliers/{supplier_id}/followups", followup_payload()),
        ("post", f"/api/suppliers/{supplier_id}/items", item_payload()),
    ):
        assert getattr(client, method)(path, headers=headers(user, "ai_skill"), json=payload).status_code == 403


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


@pytest.mark.parametrize("user", [8, 10])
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
        assert response.status_code == (422 if user == 10 and path.endswith("/followups") else 403), (path, payload, response.text)


def test_sub_category_options_links_parents_tracks_custom_refs_and_scopes(client):
    # Initial response includes enabled presets under 服务外包 with Cache-Control: no-store
    resp = client.get("/api/suppliers/sub-category-options", headers=headers(3))
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    items = resp.json()["items"]
    presets = [item for item in items if item["source"] == "preset"]
    assert len(presets) == 6
    assert all(item["parent_code"] == "服务外包" for item in presets)

    # Create a supplier in admission pool with custom sub_category "zsm" and another custom "临时外包项"
    created_zsm = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "ZSM测试服务商", "supplier_type": "服务外包", "sub_category": "zsm",
        "contact_name": "赵敏", "contact_info": "zsm-test@example.invalid", "source_channel": "主动寻源",
        "stage": "资质初审",
    })
    assert created_zsm.status_code == 201, created_zsm.text
    zsm_id = created_zsm.json()["id"]

    created_tmp = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "临时自定义服务商", "supplier_type": "服务外包", "sub_category": "临时外包项",
        "contact_name": "钱进", "contact_info": "tmp-sub@example.invalid", "source_channel": "主动寻源",
        "stage": "合格准入",
    })
    assert created_tmp.status_code == 201, created_tmp.text
    tmp_id = created_tmp.json()["id"]

    leader_items = get_ok(client, "/api/suppliers/sub-category-options", user=3)["items"]
    zsm_entry = next(item for item in leader_items if item["code"] == "zsm")
    assert zsm_entry["parent_code"] == "服务外包" and zsm_entry["source"] == "custom" and zsm_entry["reference_count"] == 1
    tmp_entry = next(item for item in leader_items if item["code"] == "临时外包项")
    assert tmp_entry["parent_code"] == "服务外包" and tmp_entry["source"] == "custom" and tmp_entry["reference_count"] == 1

    # system_admin (stage_gated: qualified/risk) sees 临时外包项 (合格准入) but NOT zsm (资质初审)
    admin_codes = {item["code"] for item in get_ok(client, "/api/suppliers/sub-category-options", user=10)["items"]}
    assert "临时外包项" in admin_codes and "zsm" not in admin_codes

    # Updating zsm -> 法务外包 drops zsm immediately (0 references left)
    patched = client.patch(f"/api/suppliers/{zsm_id}", headers=headers(3), json={"sub_category": "法务外包"})
    assert patched.status_code == 200, patched.text
    after_items = get_ok(client, "/api/suppliers/sub-category-options", user=3)["items"]
    assert all(item["code"] != "zsm" for item in after_items)
    assert any(item["code"] == "临时外包项" for item in after_items)

    # Updating 临时外包项 -> 知识产权 drops 临时外包项 immediately
    patched_tmp = client.patch(f"/api/suppliers/{tmp_id}", headers=headers(3), json={"sub_category": "知识产权"})
    assert patched_tmp.status_code == 200, patched_tmp.text
    final_items = get_ok(client, "/api/suppliers/sub-category-options", user=3)["items"]
    assert all(item["code"] != "临时外包项" for item in final_items)


def test_sub_category_validation_trims_rejects_empty_duplicates_and_disabled_presets(client):
    # Whitespace-only sub_category is rejected with 422
    blank = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "空白二级分类服务商", "supplier_type": "服务外包", "sub_category": "   ",
        "contact_name": "李四", "contact_info": "blank-sub@example.invalid", "source_channel": "主动寻源",
    })
    assert blank.status_code == 422, blank.text

    # Trims leading/trailing whitespace on valid custom sub_category
    trimmed = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "去空格自定义服务商", "supplier_type": "服务外包", "sub_category": "  专项外包  ",
        "contact_name": "王五", "contact_info": "trim-sub@example.invalid", "source_channel": "主动寻源",
    })
    assert trimmed.status_code == 201, trimmed.text
    assert trimmed.json()["sub_category"] == "专项外包"

    # Case-insensitive duplicate against same-category preset (IT外包 vs it外包) is rejected
    dup = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "重名预设服务商", "supplier_type": "服务外包", "sub_category": "it外包",
        "contact_name": "赵六", "contact_info": "dup-preset@example.invalid", "source_channel": "主动寻源",
    })
    assert dup.status_code == 422, dup.text
    assert "重名" in dup.text

    # Create a supplier using preset 咨询服务, then disable 咨询服务
    existing = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "历史停用预设服务商", "supplier_type": "服务外包", "sub_category": "咨询服务",
        "contact_name": "孙七", "contact_info": "hist-preset@example.invalid", "source_channel": "主动寻源",
    })
    assert existing.status_code == 201, existing.text
    existing_id = existing.json()["id"]

    disabled = client.patch("/api/admin/sub-categories/咨询服务/status", headers=headers(3), json={"enabled": False})
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["enabled"] is False

    # Newly creating with a disabled preset is rejected
    new_disabled = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "新选停用预设服务商", "supplier_type": "服务外包", "sub_category": "咨询服务",
        "contact_name": "周八", "contact_info": "new-disabled@example.invalid", "source_channel": "主动寻源",
    })
    assert new_disabled.status_code == 422, new_disabled.text

    # Editing an existing supplier that already holds the disabled preset preserves it cleanly
    kept = client.patch(f"/api/suppliers/{existing_id}", headers=headers(3), json={
        "sub_category": "咨询服务", "remark": "保留历史停用预设",
    })
    assert kept.status_code == 200, kept.text
    assert kept.json()["sub_category"] == "咨询服务"


def test_admin_sub_categories_rbac_toggle_and_migration_audit(client):
    # Only company_leader on web can access admin sub-category endpoints
    for user, source in ((3, "ai_skill"), (4, "web"), (8, "web"), (10, "web")):
        assert client.get("/api/admin/sub-categories", headers=headers(user, source)).status_code == 403
        assert client.patch("/api/admin/sub-categories/法务外包/status", headers=headers(user, source),
                            json={"enabled": False}).status_code == 403
        assert client.post("/api/admin/sub-categories/migrate", headers=headers(user, source),
                           json={"parent_code": "服务外包", "source_code": "zsm", "target_code": "法务外包"}).status_code == 403

    # Create two suppliers across different pools with custom sub_category "zsm"
    s1 = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "迁移样本一", "supplier_type": "服务外包", "sub_category": "zsm",
        "contact_name": "甲", "contact_info": "mig1@example.invalid", "source_channel": "主动寻源",
        "stage": "资质初审",
    })
    s2 = client.post("/api/suppliers", headers=headers(3), json={
        "supplier_name": "迁移样本二", "supplier_type": "服务外包", "sub_category": "zsm",
        "contact_name": "乙", "contact_info": "mig2@example.invalid", "source_channel": "主动寻源",
        "stage": "合格准入",
    })
    assert s1.status_code == 201 and s2.status_code == 201
    s1_id, s2_id = s1.json()["id"], s2.json()["id"]

    listing = get_ok(client, "/api/admin/sub-categories", user=3)
    zsm_row = next(item for item in listing["items"] if item["code"] == "zsm")
    assert zsm_row["source"] == "custom" and zsm_row["parent_code"] == "服务外包" and zsm_row["reference_count"] == 2

    # Soft-disable preset 咨询服务 and verify sub-category-options hides it and audit log records it
    toggle_off = client.patch("/api/admin/sub-categories/咨询服务/status", headers=headers(3), json={"enabled": False})
    assert toggle_off.status_code == 200 and toggle_off.json()["enabled"] is False
    filter_codes = {item["code"] for item in get_ok(client, "/api/suppliers/sub-category-options", user=3)["items"]}
    assert "咨询服务" not in filter_codes

    # Cannot migrate custom item into a disabled preset, nor migrate a preset itself
    bad_target = client.post("/api/admin/sub-categories/migrate", headers=headers(3), json={
        "parent_code": "服务外包", "source_code": "zsm", "target_code": "咨询服务",
    })
    assert bad_target.status_code == 422, bad_target.text
    bad_source = client.post("/api/admin/sub-categories/migrate", headers=headers(3), json={
        "parent_code": "服务外包", "source_code": "法务外包", "target_code": "知识产权",
    })
    assert bad_source.status_code == 422, bad_source.text

    # Migrate zsm -> 法务外包 in one transaction across all pools/stages
    migrated = client.post("/api/admin/sub-categories/migrate", headers=headers(3), json={
        "parent_code": "服务外包", "source_code": "zsm", "target_code": "法务外包",
    })
    assert migrated.status_code == 200, migrated.text
    body = migrated.json()
    assert body["affected_count"] == 2 and set(body["affected_supplier_ids"]) == {s1_id, s2_id}

    # Both suppliers now hold 法务外包 and zsm disappeared from both admin list and filter options
    assert get_ok(client, f"/api/suppliers/{s1_id}", user=3)["sub_category"] == "法务外包"
    assert get_ok(client, f"/api/suppliers/{s2_id}", user=3)["sub_category"] == "法务外包"
    assert all(item["code"] != "zsm" for item in get_ok(client, "/api/admin/sub-categories", user=3)["items"])
    assert all(item["code"] != "zsm" for item in get_ok(client, "/api/suppliers/sub-category-options", user=3)["items"])

    # Verify audit logs captured both toggle_sub_category and migrate_sub_category
    with client.app.state.session_factory() as session:
        toggle_log = session.scalar(select(AuditLog).where(AuditLog.action == "toggle_sub_category").order_by(AuditLog.id.desc()))
        migrate_log = session.scalar(select(AuditLog).where(AuditLog.action == "migrate_sub_category").order_by(AuditLog.id.desc()))
        assert toggle_log is not None and toggle_log.user_id == 3
        assert toggle_log.changes_json["sub_category"]["after"] == "咨询服务"
        assert toggle_log.changes_json["enabled"] == {"before": True, "after": False}
        assert migrate_log is not None and migrate_log.user_id == 3
        assert migrate_log.changes_json["sub_category"] == {"before": "zsm", "after": "法务外包"}
        assert migrate_log.changes_json["affected_count"] == {"before": 0, "after": 2}
        assert set(migrate_log.changes_json["affected_supplier_ids"]["after"]) == {s1_id, s2_id}


