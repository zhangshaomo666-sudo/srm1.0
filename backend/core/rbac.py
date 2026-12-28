"""One policy for SQL visibility, outbound fields, and inbound mutations."""

from dataclasses import dataclass

from fastapi import HTTPException
from backend.models import Role, Stage, Supplier
from backend.models.enums import SUPPLIER_POOLS


@dataclass(frozen=True)
class Actor:
    user: object
    client_source: str
    switch_token_id: int | None = None


LEADERS = {Role.COMPANY_LEADER}
EXPERTS = {Role.AI_EXPERT}
EDITORS = LEADERS | EXPERTS
MANAGERS = LEADERS
AUDIT_ROLES = LEADERS | {Role.SYSTEM_ADMIN}
FOLLOWUP_ROLES = EDITORS | {Role.SYSTEM_ADMIN}
POST_ADMISSION = (*SUPPLIER_POOLS["qualified"], *SUPPLIER_POOLS["risk"])
CATALOG_ROLES = {Role.SALESPERSON, Role.MARKETING}


def deny(message="当前身份无此操作权限"):
    raise HTTPException(status_code=403, detail=message)


def require_role(actor, roles):
    if actor.user.role not in roles:
        deny()


def supplier_scope(actor):
    """Push scope into SQL before pagination, aggregates, and search."""
    user = actor.user
    if user.role in LEADERS | EXPERTS | CATALOG_ROLES:
        return True
    if user.role == Role.SYSTEM_ADMIN:
        return Supplier.stage.in_(POST_ADMISSION)
    deny()


def can_view(actor, supplier):
    u = actor.user
    if u.role in LEADERS | EXPERTS | CATALOG_ROLES:
        return True
    return u.role == Role.SYSTEM_ADMIN and supplier.stage in POST_ADMISSION


def sensitive_visible(actor, supplier):
    u = actor.user
    return u.role in LEADERS or (
        u.role == Role.SYSTEM_ADMIN and can_view(actor, supplier)
    ) or (u.role in EXPERTS and supplier.owner_id == u.id)


def require_edit(actor, supplier):
    require_role(actor, EDITORS)
    if not sensitive_visible(actor, supplier):
        deny()


def require_followup(actor, supplier):
    require_role(actor, FOLLOWUP_ROLES)
    if not sensitive_visible(actor, supplier) and not (
        actor.user.role in EXPERTS and actor.client_source == "web"
        and actor.user.id in (supplier.collaborator_ids or [])
    ):
        deny()


def require_stage(actor, supplier, stage):
    # Every route that can alter stage (including create/edit/followup) uses this.
    if stage == Stage.FROZEN:
        if actor.client_source == "ai_skill":
            deny("AI 助理禁止冻结停用供应商")
        require_role(actor, LEADERS)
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
