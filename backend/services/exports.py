"""CSV export uses the same scope and outbound masking as ordinary reads."""

import csv
import io
import re

from backend.core.rbac import require, require_feature
from backend.services.serialization import item_data, supplier_data
from backend.services.suppliers import filtered_query, inventory_query, recent_supplier_order


def safe_cell(value):
    text = "" if value is None else str(value)
    # Spreadsheet engines may skip whitespace/control characters before '='.
    probe = re.sub(r"^[\s\x00-\x1f\ufeff\u200b]*", "", text)
    if text.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def encode_csv(fieldnames, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for data in rows:
        writer.writerow({key: safe_cell(data.get(key)) for key in fieldnames})
    return output.getvalue().encode("utf-8-sig")


def export_csv(session, actor, filters):
    require_feature(actor, "enable_export")
    require(actor, "export")
    rows = session.scalars(filtered_query(actor, filters).order_by(*recent_supplier_order(actor)))
    fieldnames = ["id", "supplier_code", "supplier_name", "supplier_type", "sub_category", "grade", "stage",
                  "contact_name", "contact_info", "owner_id", "source_channel", "lead_time_days", "payment_terms",
                  "estimated_annual_amount", "qualification_expire_at", "qualification_status", "need_support",
                  "support_detail", "last_followup_at", "next_followup_at", "remark"]
    if not actor.product.features.enable_qualification_tracking:
        fieldnames = [key for key in fieldnames if not key.startswith("qualification_")]
    custom_keys = [field.code for field in actor.product.custom_fields]
    fieldnames.extend(f"extra_fields.{key}" for key in custom_keys)

    def export_row(row):
        data = supplier_data(actor, row, with_items=False)
        return {**data, **{f"extra_fields.{key}": value for key, value in data["extra_fields"].items()}}

    return encode_csv(fieldnames, (export_row(row) for row in rows))


def export_inventory_csv(session, actor, filters):
    require_feature(actor, "enable_export")
    require(actor, "export")
    rows = session.execute(inventory_query(actor, filters))
    fieldnames = ["supplier_code", "supplier_name", "supplier_type", "sub_category", "sku_code", "item_name",
                  "spec", "available_stock", "moq", "lead_time_days", "completion_time_metric", "unit_cost", "status"]
    return encode_csv(fieldnames, (item_data(actor, supplier, item, inventory=True) for item, supplier in rows))
