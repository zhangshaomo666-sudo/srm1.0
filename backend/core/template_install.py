"""Apply a validated template while keeping business identities and attachment bindings."""

from collections import Counter

from sqlalchemy import case, func, select, update

from backend.core.database import create_tables
from backend.core.product import DictionaryEntry, store_product
from backend.models import Supplier, SupplierFollowup, SupplierItem


def stage_references(connection):
    refs = Counter()
    for table, column in ((Supplier.__table__, Supplier.stage), (SupplierFollowup.__table__, SupplierFollowup.stage_after)):
        refs.update(dict(connection.execute(select(column, func.count()).select_from(table)
                                             .where(column.is_not(None)).group_by(column)).all()))
    return refs


def carry_legacy_dictionary(connection, original, product):
    # Archived codes remain readable and filterable while new writes use the selected dictionary.
    for kind, column in (("category", Supplier.supplier_type), ("item_status", SupplierItem.status),
                         ("grade", Supplier.grade), ("source_channel", Supplier.source_channel),
                         ("followup_method", SupplierFollowup.followup_method), ("followup_result", SupplierFollowup.result)):
        existing = set(connection.execute(select(column).distinct()).scalars())
        known = {item.code for item in product.entries(kind, include_disabled=True)}
        for code in sorted(existing - known):
            previous = original.item(kind, code)
            item = (previous.model_copy(update={"enabled": False}) if previous else
                    DictionaryEntry(dict_type=kind, code=code, name=code, enabled=False, sort_order=999))
            product.dictionaries.append(item)


def install_template(engine, product, stage_map=None, *, dry_run=False):
    stage_map = stage_map or {}

    def apply(connection, original):
        refs = stage_references(connection)
        active = {stage.code: stage for stage in product.stages}
        known = set(refs) | {stage.code for stage in original.stages}
        if any(source not in known or target not in active for source, target in stage_map.items()):
            raise ValueError("阶段映射包含未知的来源或目标阶段代码")
        missing = set(refs) - active.keys() - stage_map.keys()
        if missing:
            raise ValueError("以下阶段仍有数据，须提供 --stage-map：" + "、".join(sorted(missing)))
        for source in refs:
            old = original.stage(source)
            if old and old.is_frozen and not active[stage_map.get(source, source)].is_frozen:
                raise ValueError(f"已冻结记录只能映射到冻结语义阶段：{source}")

        changes = {source: target for source, target in stage_map.items() if source != target and source in refs}
        for table, column in ((Supplier.__table__, Supplier.stage), (SupplierFollowup.__table__, SupplierFollowup.stage_after)):
            if changes:
                values = {column.key: case(changes, value=column, else_=column)}
                if table is Supplier.__table__:
                    values["updated_at"] = table.c.updated_at
                connection.execute(update(table).where(column.in_(changes)).values(values))
        merged = product.model_copy(deep=True)
        carry_legacy_dictionary(connection, original, merged)
        store_product(connection, merged)
        return {"template_code": product.template_code, "version": product.version,
                "dry_run": dry_run, "stage_references": {source: refs[source] for source in changes}}

    return create_tables(engine, install=apply, dry_run=dry_run)
