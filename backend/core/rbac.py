"""Evaluate installed role policies for reads, field visibility, and writes."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, or_, select, true

from backend.models import Supplier

if TYPE_CHECKING:
    from backend.core.product import Product


@dataclass(frozen=True)
class Actor:
    user: object
    client_source: str
    switch_token_id: int | None = None
    product: "Product | None" = None

    @property
    def policy(self):
        policy = self.product.policy(self.user.role) if self.product else None
        if policy is None:
            deny()
        return policy


def deny(message="当前身份无此操作权限"):
    raise HTTPException(status_code=403, detail=message)


def allows(actor, permission):
    return permission in actor.policy.permissions


def require(actor, permission):
    if not allows(actor, permission):
        deny()


def require_feature(actor, feature):
    if not getattr(actor.product.features, feature):
        deny("当前模板未启用此功能")


def collaborator_scope(identity):
    collabs = func.json_each(Supplier.collaborator_ids).table_valued("value")
    return exists(select(1).select_from(collabs).where(collabs.c.value == identity))


def department_limited(actor):
    return actor.product.features.enable_department_isolation and actor.policy.row_scope in {
        "department", "shared_masked", "owner_or_collab",
    }


def supplier_scope(actor):
    """Apply row scope before searching, aggregating or paginating."""
    require(actor, "read_suppliers")
    scope = actor.policy.row_scope
    conditions = [true()]
    if department_limited(actor):
        conditions.append(Supplier.department_id == actor.user.department_id)
    if scope == "owner_or_collab":
        conditions.append(or_(Supplier.owner_id == actor.user.id, collaborator_scope(actor.user.id)))
    if scope == "stage_gated":
        conditions.append(Supplier.stage.in_(actor.policy.visible_from_stages))
    return and_(*conditions)


def can_view(actor, supplier):
    if not allows(actor, "read_suppliers"):
        return False
    if department_limited(actor) and supplier.department_id != actor.user.department_id:
        return False
    if actor.policy.row_scope == "owner_or_collab":
        return supplier.owner_id == actor.user.id or actor.user.id in (supplier.collaborator_ids or [])
    if actor.policy.row_scope == "stage_gated":
        return supplier.stage in actor.policy.visible_from_stages
    return True


def field_visible(actor, supplier, group):
    fields = actor.policy.own_field_policy if supplier.owner_id == actor.user.id else actor.policy.other_field_policy
    return group == "public" or fields.get(group, False)


def field_scope(actor, group):
    conditions = []
    if actor.policy.own_field_policy.get(group):
        conditions.append(Supplier.owner_id == actor.user.id)
    if actor.policy.other_field_policy.get(group):
        conditions.append(Supplier.owner_id != actor.user.id)
    return or_(*conditions) if conditions else None


def require_edit(actor, supplier, permission="edit"):
    require(actor, permission)
    scope = actor.policy.write_scope
    if scope == "none" or (scope == "owner" and supplier.owner_id != actor.user.id):
        deny()


def require_followup(actor, supplier):
    require(actor, "followup")
    if allows(actor, "collaborator_followup_web") and actor.client_source == "web" and actor.user.id in (supplier.collaborator_ids or []):
        return
    require_edit(actor, supplier, "followup")


def reject_ai_freeze(actor, stage):
    definition = actor.product.stage(stage)
    if definition and definition.is_frozen and actor.client_source == "ai_skill":
        deny("AI 助理禁止冻结停用供应商")


def require_stage(actor, supplier, stage):
    reject_ai_freeze(actor, stage)
    definition = actor.product.stage(stage)
    if definition is None:
        raise HTTPException(422, "无效的合作阶段")
    if definition.is_frozen:
        require(actor, "freeze_web")
        if not can_view(actor, supplier):
            deny()
    else:
        require_edit(actor, supplier)


SUPPLIER_GROUPS = {
    "contact_name": "contact", "contact_info": "contact", "payment_terms": "commercial",
    "estimated_annual_amount": "commercial", "remark": "internal_note", "support_detail": "internal_note",
}
CATALOG_FIELDS = {
    "id", "supplier_code", "supplier_name", "supplier_type", "supplier_type_label",
    "grade", "grade_label", "stage", "stage_label", "lead_time_days",
    "qualification_expire_at", "qualification_status", "qualification_status_label",
    "followup_overdue", "items", "sub_category", "sub_category_label", "extra_fields", "timing_mode",
}


def redact_supplier(actor, supplier, data):
    data = {key: value for key, value in data.items()
            if key not in SUPPLIER_GROUPS or field_visible(actor, supplier, SUPPLIER_GROUPS[key])}
    if not allows(actor, "internal_directory"):
        data = {key: value for key, value in data.items() if key in CATALOG_FIELDS}
    return data


def redact_item(actor, supplier, data):
    if not field_visible(actor, supplier, "commercial"):
        data.pop("unit_cost", None)
    return data


def redact_followup(actor, supplier, data):
    if not field_visible(actor, supplier, "internal_note") and data.get("operator_id") != actor.user.id:
        return {key: value for key, value in data.items() if key not in {"content", "next_plan"}}
    return data
