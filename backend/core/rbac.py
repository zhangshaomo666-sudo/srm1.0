"""One policy for SQL visibility, outbound fields, and inbound mutations."""

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import exists, func, or_, select

from backend.models import Role, Stage, Supplier


@dataclass(frozen=True)
class Actor:
    user: object
    client_source: str
    switch_token_id: int | None = None


LEADERS = {Role.DECISION_MAKER, Role.COMPANY_LEADER}
EDITORS = {Role.COMPANY_LEADER, Role.DEPARTMENT_MANAGER, Role.BUYER}
MANAGERS = {Role.COMPANY_LEADER, Role.DEPARTMENT_MANAGER}
CATALOG_ROLES = {Role.SALESPERSON, Role.MARKETING}


def deny(message="当前身份无此操作权限"):
    raise HTTPException(status_code=403, detail=message)


def require_role(actor, roles):
    if actor.user.role not in roles:
        deny()


def require_read(actor):
    if actor.user.role == Role.SYSTEM_ADMIN:
        deny()


def supplier_scope(actor):
    """Push scope into SQL before pagination, aggregates, and search."""
    require_read(actor)
    user = actor.user
    if user.role in LEADERS or user.role in CATALOG_ROLES:
        return True
    if user.role == Role.DEPARTMENT_MANAGER:
        return Supplier.department_id == user.department_id
    if user.role == Role.BUYER:
        own = Supplier.owner_id == user.id
        if actor.client_source == "ai_skill":
            return own
        collaborators = func.json_each(Supplier.collaborator_ids).table_valued("key", "value")
        collaborating = exists(select(1).select_from(collaborators).where(collaborators.c.value == user.id))
        return or_(own, collaborating)
    if user.role == Role.PRESALES_SUPPORT:
        return (Supplier.need_support.is_(True)) & (Supplier.support_assignee_id == user.id)
    deny()


def can_view(actor, supplier):
    u = actor.user
    if u.role in LEADERS or u.role in CATALOG_ROLES:
        return True
    if u.role == Role.DEPARTMENT_MANAGER:
        return supplier.department_id == u.department_id
    if u.role == Role.BUYER:
        return supplier.owner_id == u.id or (
            actor.client_source == "web" and u.id in (supplier.collaborator_ids or [])
        )
    return u.role == Role.PRESALES_SUPPORT and supplier.need_support and supplier.support_assignee_id == u.id


def sensitive_visible(actor, supplier):
    u = actor.user
    return u.role in LEADERS or (
        u.role == Role.DEPARTMENT_MANAGER and supplier.department_id == u.department_id
    ) or (u.role == Role.BUYER and supplier.owner_id == u.id)


def require_edit(actor, supplier):
    require_role(actor, EDITORS)
    if not can_view(actor, supplier) or (actor.user.role == Role.BUYER and supplier.owner_id != actor.user.id):
        deny()


def require_followup(actor, supplier):
    require_role(actor, LEADERS | EDITORS | {Role.PRESALES_SUPPORT})
    if not can_view(actor, supplier):
        deny()


def require_stage(actor, supplier, stage):
    # Every route that can alter stage (including create/edit/followup) uses this.
    if stage == Stage.FROZEN:
        if actor.client_source == "ai_skill":
            deny("AI 助理禁止冻结停用供应商")
        require_role(actor, LEADERS | {Role.DEPARTMENT_MANAGER})
        if not can_view(actor, supplier):
            deny()
    else:
        require_edit(actor, supplier)


SENSITIVE_FIELDS = {"contact_name", "contact_info", "payment_terms", "estimated_annual_amount", "remark", "support_detail"}
CATALOG_FIELDS = {
    "id", "supplier_code", "supplier_name", "supplier_type", "grade", "stage", "lead_time_days",
    "qualification_expire_at", "qualification_status", "followup_overdue", "items", "sub_category",
}


def redact_supplier(actor, supplier, data):
    if not sensitive_visible(actor, supplier):
        data = {k: v for k, v in data.items() if k not in SENSITIVE_FIELDS}
    if actor.user.role in CATALOG_ROLES:
        data = {k: v for k, v in data.items() if k in CATALOG_FIELDS}
    return data


def redact_item(actor, supplier, data):
    if not sensitive_visible(actor, supplier):
        data = {k: v for k, v in data.items() if k != "unit_cost"}
    return data


def redact_followup(actor, supplier, data):
    # Free text can quote prices or personal contacts. Restricted readers get
    # structured timeline metadata; assigned reviewers also see their own text.
    if not sensitive_visible(actor, supplier) and data.get("operator_id") != actor.user.id:
        data = {k: v for k, v in data.items() if k not in {"content", "next_plan"}}
    return data
