"""Issue isolated SRM credentials and record their use without retaining secrets."""

from datetime import UTC, timedelta
from hashlib import sha256
from hmac import compare_digest
import re
from secrets import token_urlsafe

from fastapi import HTTPException
from sqlalchemy import select, update

from backend.models import AuditLog, ClientSource, DemoSwitchToken, User
from backend.models.entities import utc_now


PIN_ISSUER = "demo_switch_pin"
TOKEN_PATTERN = re.compile(r"srm_sw_[A-Za-z0-9_-]{43}")
REJECTED = "需要与目标工号匹配且有效的 SRM 短时切换令牌"


def verify_pin(settings, supplied):
    configured = settings.demo_switch_pin.get_secret_value()
    if (not settings.demo_auth_enabled or not configured.strip() or len(supplied) != 1
            or len(supplied[0]) > 1024 or not compare_digest(configured.encode("utf-8"), supplied[0].encode("latin-1"))):
        raise HTTPException(403, "演示身份切换管理不可用或 PIN 无效")


def lookup_hash(token):
    return sha256(token.encode("ascii")).hexdigest() if TOKEN_PATTERN.fullmatch(token) else None


def token_audit(session, row, action, user=None):
    session.add(AuditLog(
        user_id=user.id if user else None, client_source=ClientSource.AI_SKILL,
        action=action, target_type="demo_switch_token", target_id=row.id,
        department_id=user.department_id if user else "demo_identity",
        switch_token_id=row.id, changes_json={},
    ))


def issue(session, target, reason, ttl):
    user = session.scalar(select(User).where(User.employee_code == target, User.is_active.is_(True)))
    if user is None:
        raise HTTPException(403, "目标工号不存在或已停用")
    token = "srm_sw_" + token_urlsafe(32)
    row = DemoSwitchToken(token_hash=lookup_hash(token), target_user_id=user.id, issued_by=PIN_ISSUER,
                          reason=reason, expires_at=utc_now() + timedelta(minutes=ttl))
    session.add(row)
    session.flush()
    token_audit(session, row, "issue_switch_token")
    return {"token": token, "token_id": row.id, "target_user_id": user.employee_code,
            "expires_at": row.expires_at.replace(tzinfo=UTC)}


def revoke(session, token_id, token):
    digest = lookup_hash(token) if token is not None else None
    if token_id is None and digest is None:
        raise HTTPException(404, "切换令牌不存在")
    identifier = (DemoSwitchToken.id == token_id if token_id is not None else DemoSwitchToken.token_hash == digest)
    timestamp = utc_now()
    row = session.scalar(update(DemoSwitchToken).where(
        identifier, DemoSwitchToken.revoked_at.is_(None),
    ).values(revoked_at=timestamp).returning(DemoSwitchToken))
    if row is not None:
        token_audit(session, row, "revoke_switch_token")
    else:
        row = session.scalar(select(DemoSwitchToken).where(identifier))
        if row is None:
            raise HTTPException(404, "切换令牌不存在")
    return {"token_id": row.id, "revoked_at": row.revoked_at.replace(tzinfo=UTC)}


def authorize_switch(session, identity, credentials):
    digest = lookup_hash(credentials[0]) if len(credentials) == 1 else None
    if digest is not None:
        match = session.execute(select(DemoSwitchToken, User).join(
            User, User.id == DemoSwitchToken.target_user_id,
        ).where(
            DemoSwitchToken.token_hash == digest, DemoSwitchToken.revoked_at.is_(None),
            DemoSwitchToken.expires_at > utc_now(), User.employee_code == identity, User.is_active.is_(True),
        )).one_or_none()
        if match is not None:
            return match
    raise HTTPException(403, REJECTED, headers={"X-SRM-Switch-Rejected": "1"})
