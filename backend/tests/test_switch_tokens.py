from datetime import datetime, timedelta
from hashlib import sha256
import json

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest
from sqlalchemy import select

from backend.app import create_app
from backend.core.config import Settings
from backend.core.database import create_tables
from backend.models import AuditLog, DemoSwitchToken, User
from backend.models.entities import utc_now
from backend.seed_data import seed_database


ISSUE = "/api/demo/switch-tokens"
REVOKE = ISSUE + "/revoke"
SUMMARY = "/api/suppliers/summary"
DETAIL = "/api/suppliers/1"
PIN = "srm-test-only-7829"
PIN_HEADER = {"X-Demo-Switch-Pin": PIN}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(_env_file=None, port=8001, ai_role_switch_strict=True, demo_switch_pin=PIN,
                              ai_default_user_id="EMP008", demo_switch_ttl_minutes=15,
                              database_url=f"sqlite:///{(tmp_path / 'strict.db').as_posix()}"))
    with TestClient(app) as http:
        with app.state.session_factory() as session:
            seed_database(session)
        yield http


def headers(user, token=None, source="ai_skill"):
    result = {"X-User-Id": user, "X-Client-Source": source}
    if token is not None:
        result["X-Demo-Switch-Token"] = token
    return result


def issue(client, user="EMP003", **options):
    response = client.post(ISSUE, headers=PIN_HEADER, json={"target_user_id": user, "reason": "验收", **options})
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def rejected(client, route, user, token=None):
    response = client.get(route, headers=headers(user, token))
    assert response.status_code == 403, response.text
    assert response.headers["x-srm-switch-rejected"] == "1"
    assert "x-srm-auth-mode" not in response.headers
    assert "x-srm-switch-token-id" not in response.headers


def test_no_switch_token_never_falls_back_and_web_is_unchanged(client):
    rejected(client, DETAIL, "EMP003")
    rejected(client, SUMMARY, "3")
    default = client.get(DETAIL, headers=headers("EMP008"))
    assert default.status_code == 200 and default.headers["x-srm-auth-mode"] == "default"
    assert "unit_cost" not in default.json()["items"][0] and "contact_info" not in default.json()
    assert client.get(SUMMARY, headers=headers("EMP008")).status_code == 403
    management = client.get(SUMMARY, headers=headers("EMP003", "irrelevant", "web"))
    assert management.status_code == 200 and management.json()["total"] == 150
    assert "x-srm-auth-mode" not in management.headers
    assert client.post(DETAIL + "/stage", headers=headers("EMP003", source="web"),
                       json={"stage": "冻结停用"}).status_code == 200


def test_default_config_cannot_grant_a_privileged_role(client, monkeypatch):
    monkeypatch.setattr(client.app.state.settings, "ai_default_user_id", "EMP003")
    assert client.get(DETAIL, headers=headers("EMP003")).status_code == 403
    assert client.get(DETAIL, headers=headers("EMP003", source="web")).status_code == 200


def test_switch_config_reads_named_environment_variables(monkeypatch):
    monkeypatch.setenv("AI_ROLE_SWITCH_STRICT", "false")
    monkeypatch.setenv("DEMO_SWITCH_PIN", PIN)
    monkeypatch.setenv("DEMO_SWITCH_TTL_MINUTES", "25")
    monkeypatch.setenv("AI_DEFAULT_USER_ID", "EMP888")
    config = Settings(_env_file=None, port=8001)
    assert not config.ai_role_switch_strict
    assert config.demo_switch_pin.get_secret_value() == PIN and PIN not in repr(config)
    assert config.demo_switch_ttl_minutes == 25 and config.ai_default_user_id == "EMP888"


def test_pin_protection_target_checks_and_limits(client, monkeypatch):
    payload = {"target_user_id": "EMP003", "reason": "验收"}
    for path in (ISSUE, REVOKE):
        for supplied in ({}, {"X-Demo-Switch-Pin": "wrong"}, list(PIN_HEADER.items()) * 2):
            assert client.post(path, headers=supplied, json=payload).status_code == 403
    for target in ("EMP007", "EMP999", "3"):
        assert client.post(ISSUE, headers=PIN_HEADER, json={**payload, "target_user_id": target}).status_code == 403
    for ttl in (0, 61, True, "15"):
        assert client.post(ISSUE, headers=PIN_HEADER, json={**payload, "ttl_minutes": ttl}).status_code == 422
    token = issue(client)
    with client.app.state.session_factory() as session:
        stored = session.get(DemoSwitchToken, token["token_id"])
        assert within_seconds(stored.expires_at - stored.created_at, 15 * 60)
        assert stored.token_hash == sha256(token["token"].encode("ascii")).hexdigest()
        assert stored.target_user_id == 3 and stored.issued_by == "demo_switch_pin" and stored.reason == "验收"
        assert datetime.fromisoformat(token["expires_at"]).utcoffset() == timedelta(0)
    monkeypatch.setattr(client.app.state.settings, "demo_switch_pin", SecretStr(""))
    assert client.post(ISSUE, headers=PIN_HEADER, content="{").status_code == 403
    assert client.post(REVOKE, headers=PIN_HEADER, json={"token_id": token["token_id"]}).status_code == 403


def within_seconds(delta, seconds):
    return abs(delta.total_seconds() - seconds) < 2


def test_forged_expired_wrong_target_revoked_and_inactive_tokens(client):
    grant = issue(client, ttl_minutes=60)
    token, token_id = grant["token"], grant["token_id"]
    rejected(client, DETAIL, "EMP003", "srm_sw_" + "A" * 43)
    rejected(client, DETAIL, "EMP003", "crm_sw_" + token.removeprefix("srm_sw_"))
    rejected(client, DETAIL, "EMP002", token)
    rejected(client, DETAIL, "3", token)
    duplicate_headers = list(headers("EMP003", token).items()) + [("X-Demo-Switch-Token", token)]
    assert client.get(DETAIL, headers=duplicate_headers).status_code == 403
    with client.app.state.session_factory() as session:
        user = session.get(User, 3)
        user.is_active = False
        session.commit()
    rejected(client, DETAIL, "EMP003", token)
    with client.app.state.session_factory() as session:
        session.get(User, 3).is_active = True
        row = session.get(DemoSwitchToken, token_id)
        assert within_seconds(row.expires_at - row.created_at, 60 * 60)
        row.expires_at = utc_now() - timedelta(seconds=1)
        session.commit()
    rejected(client, DETAIL, "EMP003", token)
    invalid = client.post(REVOKE, headers=PIN_HEADER, json={"token_id": token_id, "token": token})
    assert invalid.status_code == 422 and token not in invalid.text
    grant = issue(client)
    revoked = client.post(REVOKE, headers=PIN_HEADER, json={"token": grant["token"]})
    assert revoked.status_code == 200 and revoked.json()["token_id"] == grant["token_id"]
    assert grant["token"] not in revoked.text
    assert client.post(REVOKE, headers=PIN_HEADER, json={"token_id": grant["token_id"]}).json() == revoked.json()
    rejected(client, DETAIL, "EMP003", grant["token"])
    with client.app.state.session_factory() as session:
        revocations = session.scalars(select(AuditLog).where(AuditLog.action == "revoke_switch_token")).all()
        assert len(revocations) == 1 and revocations[0].switch_token_id == grant["token_id"]


@pytest.mark.parametrize("user", ["EMP002", "EMP003"])
def test_switch_writes_are_audited_and_cannot_freeze(client, user):
    grant = issue(client, user)
    switched = headers(user, grant["token"])
    response = client.get(SUMMARY, headers=switched)
    assert response.status_code == 200 and response.json()["total"] == 150
    assert response.headers["x-srm-auth-mode"] == "switch_token"
    assert int(response.headers["x-srm-switch-token-id"]) == grant["token_id"]
    for method, path, payload in (
        ("POST", DETAIL + "/stage", {"stage": "冻结停用"}),
        ("PATCH", DETAIL, {"stage": "冻结停用"}),
        ("POST", DETAIL + "/followups", {"followup_method": "电话", "content": "验收", "result": "通过", "stage_after": "冻结停用"}),
    ):
        denied = client.request(method, path, headers=switched, json=payload)
        assert denied.status_code == 403 and "冻结" in denied.text
    result = client.patch(DETAIL, headers=switched, json={"remark": "令牌验收修改"})
    assert result.status_code == 200 and result.json()["remark"] == "令牌验收修改"
    assert client.delete(DETAIL, headers=switched).status_code in (404, 405)
    logs = client.get("/api/audit-logs", headers=headers("EMP010", source="web")).json()["items"]
    assert {row["action"] for row in logs} == {"issue_switch_token", "use_switch_token", "update"}
    assert all(row["switch_token_id"] == grant["token_id"] and row["client_source"] == "ai_skill" for row in logs)
    assert next(row for row in logs if row["action"] == "issue_switch_token")["changes_json"] == {}
    update = next(row for row in logs if row["action"] == "update")
    assert update["changes_json"]["remark"]["after"] == "令牌验收修改" and update["user_id"] == int(user[-1])
    assert not any(value in json.dumps(logs) for value in (grant["token"], PIN, "token_hash"))


def test_admin_token_reads_attachments_only_after_admission(client):
    uploaded = client.post(DETAIL + "/attachments", headers=headers("EMP002", source="web"),
                           files={"file": ("qualification.pdf", b"%PDF-1.4")})
    assert uploaded.status_code == 201
    path = f'{DETAIL}/attachments/{uploaded.json()["id"]}/download'
    admin = headers("EMP010", issue(client, "EMP010")["token"])
    assert client.get(path, headers=headers("EMP008")).status_code == 403
    assert client.get(path, headers=admin).content == b"%PDF-1.4"
    assert client.post(DETAIL + "/attachments", headers=admin,
                       files={"file": ("extra.pdf", b"%PDF-1.4")}).status_code == 403
    client.post(DETAIL + "/stage", headers=headers("EMP002", source="web"),
                json={"stage": "商务议价"}).raise_for_status()
    assert client.get(path, headers=admin).status_code == 404


def test_reentrant_migration_preserves_old_audit(client):
    engine = client.app.state.engine
    assert client.patch(DETAIL, headers=headers("EMP003", source="web"), json={"remark": "历史记录"}).status_code == 200
    with engine.begin() as conn:
        fields = "id,user_id,client_source,action,target_type,target_id,department_id,changes_json,created_at"
        conn.exec_driver_sql("ALTER TABLE audit_logs RENAME TO audit_latest")
        conn.exec_driver_sql(
            "CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), "
            "client_source VARCHAR NOT NULL, action VARCHAR NOT NULL, target_type VARCHAR NOT NULL "
            "CHECK (target_type IN ('supplier','supplier_item','followup')), target_id INTEGER NOT NULL, "
            "department_id VARCHAR NOT NULL, changes_json JSON NOT NULL, created_at DATETIME NOT NULL)"
        )
        conn.exec_driver_sql(f"INSERT INTO audit_logs ({fields}) SELECT {fields} FROM audit_latest")
        conn.exec_driver_sql("DROP TABLE audit_latest")
        conn.exec_driver_sql("DROP TABLE demo_switch_tokens")
        before = conn.exec_driver_sql("SELECT * FROM audit_logs").all()
    create_tables(engine)
    create_tables(engine)
    with engine.connect() as conn:
        assert conn.exec_driver_sql(f"SELECT {fields} FROM audit_logs").all() == before
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM suppliers").scalar_one() == 150
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM supplier_items").scalar_one() == 450
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
    assert issue(client)["token_id"] > 0
