from sqlalchemy import select

from backend.core.rbac import SUPPLIER_GROUPS
from backend.models import AuditLog, Supplier, SupplierFollowup, SupplierItem
from backend.services.serialization import columns, json_value


AUDIT_GROUPS = {
    "supplier": SUPPLIER_GROUPS,
    "supplier_item": {"unit_cost": "commercial"},
    "followup": {"content": "internal_note", "next_plan": "internal_note"},
}


def audit_data(session, actor, rows):
    items = [columns(row) for row in rows]
    own = actor.policy.own_field_policy
    other = actor.policy.other_field_policy
    owners = {}
    if own != other:
        for target, model in (("supplier", Supplier), ("supplier_item", SupplierItem), ("followup", SupplierFollowup)):
            ids = [row["target_id"] for row in items if row["target_type"] == target]
            if not ids:
                continue
            stmt = select(model.id, Supplier.owner_id).where(model.id.in_(ids))
            if model is not Supplier:
                stmt = stmt.join(Supplier, model.supplier_id == Supplier.id)
            owners[target] = dict(session.execute(stmt).all())

    for row in items:
        target = row["target_type"]
        if target not in AUDIT_GROUPS:
            continue
        owner = owners.get(target, {}).get(row["target_id"])
        fields = own if owner == actor.user.id else other if owner is not None else {
            group: own.get(group, False) and other.get(group, False) for group in own.keys() | other.keys()
        }
        changes = row["changes_json"]
        if row["action"] == "upload_attachment" and not fields.get("attachments"):
            row["changes_json"] = {}
            continue
        for name, group in AUDIT_GROUPS[target].items():
            if not fields.get(group):
                changes.pop(name, None)
        if target == "supplier" and "extra_fields" in changes:
            allowed = {field.code for field in actor.product.custom_fields
                       if field.field_group == "public" or fields.get(field.field_group)}
            changes["extra_fields"] = {
                side: {key: value for key, value in (values or {}).items() if key in allowed}
                for side, values in changes["extra_fields"].items()
            }
    return items


def audit(session, actor, action, entity, supplier, before=None):
    target_type = {"suppliers": "supplier", "supplier_items": "supplier_item", "supplier_followups": "followup"}[entity.__tablename__]
    record_diff(session, actor, action, target_type, entity.id, supplier, columns(entity), before)


def record_diff(session, actor, action, target_type, target_id, supplier, after, before=None):
    old = before or {}
    changes = {k: {"before": old.get(k), "after": v} for k, v in after.items() if old.get(k) != v}
    if not changes:
        return
    session.add(AuditLog(
        user_id=actor.user.id, client_source=actor.client_source, action=action,
        target_type=target_type, target_id=target_id, changes_json=json_value(changes),
        department_id=supplier.department_id, switch_token_id=actor.switch_token_id,
    ))
