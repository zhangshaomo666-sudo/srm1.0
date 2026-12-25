from backend.models import AuditLog
from backend.services.serialization import columns, json_value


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
