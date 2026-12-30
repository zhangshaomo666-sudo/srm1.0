"""Template changes must affect behavior and preserve installed business data."""

from datetime import date, timedelta
from types import SimpleNamespace
import json
import subprocess
import sys

import pytest
import yaml
from sqlalchemy import select
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.config import Settings
from backend.core.product import DEFAULT_TEMPLATE, installed_product, read_template, Product
from backend.core.template_install import install_template
from backend.core.rbac import Actor, field_visible
from backend.models import DemoSwitchToken, Supplier, SupplierFollowup
from backend.seed_data import seed_database
from backend.services.switch_tokens import issue


ROOT = DEFAULT_TEMPLATE.parents[1]
GENERAL = ROOT / "templates" / "general_srm.yaml"
STAGE_MAP = {"资质初审": "初步接洽", "打样评测": "评估询价", "商务议价": "评估询价",
             "合格准入": "合作准入", "观察整改": "评估询价", "冻结停用": "暂停合作"}
WEB = {"X-User-Id": "EMP003", "X-Client-Source": "web"}


@pytest.fixture
def workspace(tmp_path):
    database = tmp_path / "workspace.db"
    app = create_app(Settings(_env_file=None, port=8001, database_url=f"sqlite:///{database.as_posix()}",
                              uploads_dir=tmp_path / "uploads", demo_auth_enabled=True, ai_role_switch_strict=True))
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session)
            grant = issue(session, "EMP003", "模板切换回归", 15)
            session.commit()
        ai = {"X-User-Id": "EMP003", "X-Client-Source": "ai_skill", "X-Demo-Switch-Token": grant["token"]}
        yield app, client, database, ai


def organization(code):
    return {**WEB, "X-User-Id": code}


def new_supplier(**kwargs):
    return {"supplier_name": "通用模板测试企业", "supplier_type": "产品采购", "source_channel": "主动寻源",
            "contact_name": "陈明", "contact_info": "general-template@example.invalid", **kwargs}


def four_stage_variant(base: Product) -> Product:
    data = base.model_dump(mode="json")
    data["pools"] = [
        {"code": "admission", "name": "寻源评估中", "sort_order": 10, "stage_codes": ["初步接洽", "评估询价"]},
        {"code": "qualified", "name": "合作供应商池", "sort_order": 20, "stage_codes": ["合作准入"]},
        {"code": "risk", "name": "暂停停用池", "sort_order": 30, "stage_codes": ["暂停合作"]},
    ]
    data["stages"] = [
        {"code": "初步接洽", "name": "初步接洽", "sort_order": 10, "is_default": True, "is_qualified": False, "is_risk": False, "is_frozen": False},
        {"code": "评估询价", "name": "评估询价", "sort_order": 20, "is_default": False, "is_qualified": False, "is_risk": False, "is_frozen": False},
        {"code": "合作准入", "name": "合作准入", "sort_order": 30, "is_default": False, "is_qualified": True, "is_risk": False, "is_frozen": False},
        {"code": "暂停合作", "name": "暂停合作", "sort_order": 40, "is_default": False, "is_qualified": False, "is_risk": True, "is_frozen": True},
    ]
    for policy in data["role_policies"]:
        if policy["row_scope"] == "stage_gated":
            policy["visible_from_stages"] = ["合作准入", "暂停合作"]
    return Product.model_validate(data)


def test_template_switch_preserves_data_and_enforces_frozen_semantics(workspace):
    app, client, _, ai = workspace
    attachment = client.post("/api/suppliers/1/attachments", headers=WEB,
                             files={"file": ("营业执照.pdf", b"existing", "application/pdf")}).json()
    with app.state.session_factory() as session:
        original = {row.id: row.stage for row in session.scalars(select(Supplier))}
    general = read_template(GENERAL)
    mapped_variant = four_stage_variant(general)
    with pytest.raises(ValueError, match="仍有数据"):
        install_template(app.state.engine, mapped_variant)
    with pytest.raises(ValueError, match="已冻结记录"):
        install_template(app.state.engine, mapped_variant, {**STAGE_MAP, "冻结停用": "合作准入"})
    planned = install_template(app.state.engine, mapped_variant, STAGE_MAP, dry_run=True)
    assert planned["dry_run"] and planned["stage_references"]["冻结停用"]
    with app.state.session_factory() as session:
        assert installed_product(session).template_code == "ai_solution"
        assert {row.id: row.stage for row in session.scalars(select(Supplier))} == original
    install_template(app.state.engine, general)
    with app.state.session_factory() as session:
        assert installed_product(session).template_code == "general_srm"
        assert {row.id: row.stage for row in session.scalars(select(Supplier))} == original
        assert set(session.scalars(select(SupplierFollowup.stage_after))) <= {s.code for s in general.stages} | {None}
        assert session.scalar(select(DemoSwitchToken)) is not None
    download = client.get(f"/api/suppliers/1/attachments/{attachment['id']}/download", headers=WEB)
    assert download.content == b"existing"
    config = client.get("/api/meta/config", headers=WEB).json()
    schema = client.get("/api/meta/schema", headers=ai).json()
    assert {key: config[key] for key in ("template_code", "stages", "pools", "dictionaries", "custom_fields", "features")} == {
        key: schema[key] for key in ("template_code", "stages", "pools", "dictionaries", "custom_fields", "features")
    }
    assert schema["pools"][0]["name"] == "准入推进中"
    assert len(schema["stages"]) == 6
    assert {row["name"] for row in schema["dictionaries"] if row["dict_type"] == "category" and row["enabled"]} == {
        "产品采购", "服务外包", "工程物流", "办公行政",
    }
    archive = next(item for item in config["dictionaries"] if item["code"] == "硬件设备")
    assert not archive["enabled"]
    assert client.get("/api/meta/config").status_code == 401
    assert client.get("/api/meta/schema", headers={key: value for key, value in ai.items() if not key.endswith("Token")}).status_code == 403
    response = client.post("/api/suppliers", headers=WEB, json=new_supplier())
    assert response.status_code == 201, response.text
    supplier = response.json()
    assert supplier["stage"] == "资质初审" and supplier["supplier_type"] == "产品采购"
    path = f"/api/suppliers/{supplier['id']}"
    for method, route, payload in (
        ("POST", "/api/suppliers", new_supplier(supplier_name="待拦截", contact_info="blocked@example.invalid", stage="冻结停用")),
        ("PATCH", path, {"stage": "冻结停用"}),
        ("POST", path + "/stage", {"stage": "冻结停用"}),
        ("POST", path + "/followups", {"followup_method": "电话", "content": "不能冻结", "result": "持续洽谈", "stage_after": "冻结停用"}),
    ):
        response = client.request(method, route, headers=ai, json=payload)
        assert response.status_code == 403, response.text
    assert client.delete(path, headers=WEB).status_code == 405
    assert client.get("/api/suppliers/inventory", headers=WEB).status_code == 403
    assert client.post(path + "/stage", json={"stage": "冻结停用"}, headers=WEB).status_code == 200
    assert client.get("/api/audit-logs", headers=ai).status_code == 200


def test_rules_features_scopes_and_extra_fields(workspace):
    app, client, _, _ = workspace
    yaml_product = read_template(GENERAL).model_dump(mode="json")
    yaml_product["features"]["enable_department_isolation"] = True
    expert = next(policy for policy in yaml_product["role_policies"] if policy["code"] == "ai_expert")
    expert["permissions"].append("audit_logs_read")
    yaml_product["rules"].update(attachment_max_mb=0.001, attachment_allowed_exts=[".pdf"])
    yaml_product["custom_fields"].append({"code": "region", "name": "服务区域", "field_group": "public", "type": "select", "options": ["华东", "华南"]})
    install_template(app.state.engine, Product.model_validate(yaml_product))
    created = client.post("/api/suppliers", headers=WEB, json=new_supplier(
        owner_id=4, qualification_expire_at=(date.today() + timedelta(days=45)).isoformat(),
        extra_fields={"region": "华东", "vendor_ref": "=contract-number"}, payment_terms="内部合同账期",
    ))
    assert created.status_code == 201, created.text
    row = created.json()
    path = f"/api/suppliers/{row['id']}"
    assert row["qualification_status"] == "expiring"
    cases = ({"qualification_status": "expiring,expired"}, [("qualification_status", "expiring"), ("qualification_status", "expired")])
    for params in cases:
        assert any(item["id"] == row["id"] for item in client.get("/api/suppliers", headers=WEB, params=params).json()["items"])
    assert client.get(path, headers=organization("EMP004")).json()["extra_fields"] == row["extra_fields"]
    assert client.get(path, headers=organization("EMP005")).json()["extra_fields"] == {"region": "华东"}
    audit = client.get("/api/audit-logs", headers=organization("EMP005"), params={"action": "create"}).json()["items"][0]
    assert "payment_terms" not in audit["changes_json"]
    assert audit["changes_json"]["extra_fields"]["after"] == {"region": "华东"}
    assert client.get(path, headers=organization("EMP006")).status_code == 404
    assert client.get(path, headers=organization("EMP008")).json()["extra_fields"] == {"region": "华东"}
    assert client.patch(path, headers=WEB, json={"extra_fields": {"region": "其他"}}).status_code == 422
    assert client.patch(path, headers=WEB, json={"extra_fields": {"unknown": "invalid"}}).status_code == 422
    response = client.patch(path, headers=WEB, json={"extra_fields": {"region": "华南"}})
    assert response.json()["extra_fields"] == {"region": "华南", "vendor_ref": "=contract-number"}
    exported = client.get("/api/suppliers/export", headers=WEB).content.decode("utf-8-sig")
    assert "extra_fields.vendor_ref" in exported and "'=contract-number" in exported
    path += "/attachments"
    for filename, size, status in (("too-big.pdf", 1200, 413), ("not-allowed.png", 50, 422), ("ok.pdf", 100, 201)):
        response = client.post(path, headers=WEB, files={"file": (filename, b"x" * size)})
        assert response.status_code == status, response.text
    yaml_product["features"].update(enable_qualification_tracking=False, enable_export=False, enable_attachments=False)
    yaml_product["rules"]["allow_multi_select_filters"] = False
    install_template(app.state.engine, Product.model_validate(yaml_product))
    response = client.get(f"/api/suppliers/{row['id']}", headers=WEB).json()
    assert "qualification_status" not in response and "qualification_expire_at" not in response
    for route in ("/api/suppliers/export", path, "/api/suppliers/inventory"):
        assert client.get(route, headers=WEB).status_code == 403
    assert client.get("/api/suppliers", headers=WEB, params={"qualification_status": "expiring"}).status_code == 403
    assert client.get("/api/suppliers", headers=WEB, params={"stage": "初步接洽,合作准入"}).status_code == 422


@pytest.mark.parametrize("source", [DEFAULT_TEMPLATE, GENERAL], ids=["ai", "general"])
@pytest.mark.parametrize("suffix", [".yaml", ".json"])
def test_grouped_and_legacy_template_keys_are_equivalent(tmp_path, source, suffix):
    grouped = yaml.safe_load(source.read_text(encoding="utf-8"))
    expected = read_template(source).model_dump_json()
    path = tmp_path / f"template{suffix}"
    flattened = [{"dict_type": kind, **item} for kind, items in grouped["dicts"].items() for item in items]
    assert "dictionaries" not in grouped and "role_policies" not in grouped
    # Either alias may be used independently, including when reading old JSON.
    for use_legacy_dicts, use_legacy_roles in ((False, False), (True, False), (False, True), (True, True)):
        document = dict(grouped)
        if use_legacy_dicts:
            document.pop("dicts")
            document["dictionaries"] = flattened
        if use_legacy_roles:
            document["role_policies"] = document.pop("roles")
        content = (json.dumps(document, ensure_ascii=False) if suffix == ".json" else
                   yaml.safe_dump(document, allow_unicode=True, sort_keys=False))
        path.write_text(content, encoding="utf-8")
        assert read_template(path).model_dump_json() == expected


@pytest.mark.parametrize(("shorthand", "legacy"), [("dicts", "dictionaries"), ("roles", "role_policies")])
def test_template_rejects_both_spellings_even_when_one_is_empty(tmp_path, shorthand, legacy):
    path = tmp_path / "conflict.yaml"
    path.write_text(f"{shorthand}: null\n{legacy}: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match=f"不能同时声明 {shorthand} 和 {legacy}"):
        read_template(path)


@pytest.mark.parametrize(("fragment", "message"), [
    ("dicts: []", "必须按字典类型分组"),
    ("dicts: {unknown: []}", "未知字典类型"),
    ("dicts: {department: {}}", "必须为字典项列表"),
    ("dicts: {department: [name]}", "每个字典项必须为对象"),
    ("dicts: {department: [{dict_type: category}]}", "dict_type 必须与分组一致"),
])
def test_template_rejects_malformed_dictionary_groups(tmp_path, fragment, message):
    path = tmp_path / "invalid.yaml"
    path.write_text(fragment, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        read_template(path)


def test_grouped_roles_hide_omitted_and_explicit_false_field_groups(tmp_path):
    values = yaml.safe_load(DEFAULT_TEMPLATE.read_text(encoding="utf-8"))
    expert = next(role for role in values["roles"] if role["code"] == "ai_expert")
    expert["other_field_policy"]["commercial"] = False
    expert["own_field_policy"]["internal_note"] = False
    expert["own_field_policy"].pop("contact")
    path = tmp_path / "field-policy.yaml"
    path.write_text(yaml.safe_dump(values, allow_unicode=True, sort_keys=False), encoding="utf-8")
    actor = Actor(SimpleNamespace(id=4, role="ai_expert"), "web", product=read_template(path))
    own = SimpleNamespace(owner_id=4)
    other = SimpleNamespace(owner_id=5)
    assert not field_visible(actor, own, "internal_note")
    assert not field_visible(actor, own, "contact")
    assert field_visible(actor, own, "commercial")
    assert not field_visible(actor, other, "commercial")
    assert not field_visible(actor, other, "contact")


def test_explicit_json_dry_run_and_reject_unsafe_template(tmp_path):
    requested_db = tmp_path / "checks.db"
    template = tmp_path / "general.json"
    values = read_template(GENERAL).model_dump(mode="json")
    template.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
    command = [sys.executable, str(ROOT / "scripts" / "apply_template.py"), "--file", str(template),
               "--database", str(requested_db), "--dry-run"]
    run = subprocess.run(command, capture_output=True, encoding="utf-8", check=True)
    assert json.loads(run.stdout)["template_code"] == "general_srm"
    assert not requested_db.exists()
    for change in ({"ai_redlines": {"forbid_freeze_stage": False}}, {"database_url": "sqlite:///unsafe"}):
        template.write_text(json.dumps({**values, **change}), encoding="utf-8")
        assert subprocess.run(command, capture_output=True).returncode == 2
        assert not requested_db.exists()
