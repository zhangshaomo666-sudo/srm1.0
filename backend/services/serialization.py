from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import inspect

from backend.core.clock import business_today
from backend.core.rbac import allows, field_visible, redact_followup, redact_item, redact_supplier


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


def dict_label(product, dict_type, code):
    if code is None:
        return None
    item = product.item(dict_type, code)
    return item.name if item is not None else code


def stage_label(product, code):
    if code is None:
        return None
    stage = product.stage(code)
    return stage.name if stage is not None else code


def qualification_status(expiry, expiring_days, today=None):
    today = today or business_today()
    if expiry is None:
        return "missing"
    days = (expiry - today).days
    return "expired" if days < 0 else "expiring" if days <= expiring_days else "valid"


def item_data(actor, supplier, item, *, inventory=False):
    product = actor.product
    data = columns(item)
    data["supplier_type"] = json_value(supplier.supplier_type)
    data["supplier_type_label"] = dict_label(product, "category", data["supplier_type"])
    data["status_label"] = dict_label(product, "item_status", data.get("status"))
    metric = product.uses_metric(supplier.supplier_type)
    data["timing_mode"] = "metric" if metric else "days"
    if metric:
        data["lead_time_days"] = None
        data["completion_time_metric"] = item.completion_time_metric or None
    else:
        data["lead_time_days"] = item.lead_time_days if item.lead_time_days is not None else supplier.lead_time_days
        data["completion_time_metric"] = None
    if inventory:
        stage_code = json_value(supplier.stage)
        data.update(
            supplier_code=supplier.supplier_code,
            supplier_name=supplier.supplier_name,
            stage=stage_code,
            stage_label=stage_label(product, stage_code),
            sub_category=supplier.sub_category,
            sub_category_label=dict_label(product, "sub_category", supplier.sub_category),
            created_at=json_value(supplier.created_at),
            last_followup_at=json_value(supplier.last_followup_at),
        )
        if product.features.enable_qualification_tracking:
            qual = qualification_status(supplier.qualification_expire_at, product.rules.qualification_expiring_days)
            data["qualification_status"] = qual
            data["qualification_status_label"] = dict_label(product, "qualification_status", qual)
        if allows(actor, "internal_directory"):
            data["owner_id"] = supplier.owner_id
    return redact_item(actor, supplier, data)


def followup_data(actor, supplier, followup):
    product = actor.product
    data = columns(followup)
    data["followup_method_label"] = dict_label(product, "followup_method", data.get("followup_method"))
    data["result_label"] = dict_label(product, "followup_result", data.get("result"))
    data["stage_after_label"] = stage_label(product, data.get("stage_after"))
    return redact_followup(actor, supplier, data)


def supplier_data(actor, supplier, *, with_items=True, with_followups=False):
    product = actor.product
    data = columns(supplier)
    data["supplier_type_label"] = dict_label(product, "category", data.get("supplier_type"))
    data["sub_category_label"] = dict_label(product, "sub_category", data.get("sub_category"))
    data["grade_label"] = dict_label(product, "grade", data.get("grade"))
    data["stage_label"] = stage_label(product, data.get("stage"))
    data["source_channel_label"] = dict_label(product, "source_channel", data.get("source_channel"))
    data["department_label"] = dict_label(product, "department", data.get("department_id"))
    metric = product.uses_metric(supplier.supplier_type)
    data["timing_mode"] = "metric" if metric else "days"
    if metric:
        data["lead_time_days"] = None
    if product.features.enable_qualification_tracking:
        qual = qualification_status(supplier.qualification_expire_at, product.rules.qualification_expiring_days)
        data["qualification_status"] = qual
        data["qualification_status_label"] = dict_label(product, "qualification_status", qual)
    else:
        data.pop("qualification_expire_at", None)
    data["extra_fields"] = {
        field.code: supplier.extra_fields[field.code] for field in product.custom_fields
        if field.code in (supplier.extra_fields or {}) and field_visible(actor, supplier, field.field_group)
    }
    data["followup_overdue"] = bool(supplier.next_followup_at and supplier.next_followup_at < business_today()
                                    and supplier.stage not in product.stage_codes("is_frozen"))
    if with_items:
        data["items"] = [item_data(actor, supplier, item) for item in supplier.items]
    data = redact_supplier(actor, supplier, data)
    if with_followups and allows(actor, "internal_directory"):
        data["followups"] = [followup_data(actor, supplier, f) for f in supplier.followups]
    return data
