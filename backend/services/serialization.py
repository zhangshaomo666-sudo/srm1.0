from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import inspect

from backend.core.rbac import CATALOG_ROLES, redact_followup, redact_item, redact_supplier
from backend.models.enums import SupplierType


def json_value(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


def columns(entity):
    return {column.key: json_value(getattr(entity, column.key)) for column in inspect(entity).mapper.column_attrs}


def qualification_status(expiry, today=None):
    today = today or date.today()
    if expiry is None:
        return "missing"
    days = (expiry - today).days
    return "expired" if days < 0 else "expiring" if days <= 30 else "valid"


def item_data(actor, supplier, item, *, inventory=False):
    data = columns(item)
    data["supplier_type"] = json_value(supplier.supplier_type)
    if supplier.supplier_type == SupplierType.OUTSOURCING:
        data["lead_time_days"] = None
        data["completion_time_metric"] = item.completion_time_metric or None
    else:
        data["lead_time_days"] = item.lead_time_days if item.lead_time_days is not None else supplier.lead_time_days
        data["completion_time_metric"] = None
    if inventory:
        data.update(supplier_code=supplier.supplier_code, supplier_name=supplier.supplier_name,
                    stage=json_value(supplier.stage), sub_category=supplier.sub_category,
                    qualification_status=qualification_status(supplier.qualification_expire_at),
                    created_at=json_value(supplier.created_at), last_followup_at=json_value(supplier.last_followup_at))
        if actor.user.role not in CATALOG_ROLES:
            data["owner_id"] = supplier.owner_id
    return redact_item(actor, supplier, data)


def supplier_data(actor, supplier, *, with_items=True, with_followups=False):
    data = columns(supplier)
    if supplier.supplier_type == SupplierType.OUTSOURCING:
        data["lead_time_days"] = None
    data["qualification_status"] = qualification_status(supplier.qualification_expire_at)
    data["followup_overdue"] = bool(supplier.next_followup_at and supplier.next_followup_at < date.today()
                                    and json_value(supplier.stage) != "冻结停用")
    if with_items:
        data["items"] = [item_data(actor, supplier, item) for item in supplier.items]
    data = redact_supplier(actor, supplier, data)
    if with_followups and actor.user.role.value not in {"salesperson", "marketing"}:
        data["followups"] = [redact_followup(actor, supplier, columns(f)) for f in supplier.followups]
    return data
