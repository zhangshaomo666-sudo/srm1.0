"""Scoped queries and transactional writes shared by all HTTP entry points."""

from datetime import timedelta
from difflib import SequenceMatcher
import re
import unicodedata

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import selectinload

from backend.core.clock import business_today

from backend.core.rbac import (
    allows, can_view, deny, department_limited, field_scope, field_visible, require, require_edit,
    reject_ai_freeze, require_feature, require_followup, require_stage, supplier_scope,
)
from backend.models import AuditLog, Role, Supplier, SupplierFollowup, SupplierItem, User
from backend.models.product import DictItem
from backend.core.product import validate_custom_value
from backend.services.audit import audit
from backend.services.serialization import (
    columns, dict_label, item_data, json_value, qualification_status, stage_label, supplier_data,
)


def get_supplier(session, actor, supplier_id):
    stmt = select(Supplier).where(Supplier.id == supplier_id, supplier_scope(actor)).options(
        selectinload(Supplier.items), selectinload(Supplier.followups)
    )
    supplier = session.scalar(stmt)
    if supplier is None:
        raise HTTPException(404, "供应商不存在或不可见")
    return supplier


def recent_supplier_order(actor):
    date_field = Supplier.created_at
    if actor.product.rules.default_sort == "recent_activity_desc":
        date_field = func.coalesce(Supplier.last_followup_at, Supplier.created_at)
    return date_field.desc(), Supplier.id.desc()


def filtered_query(actor, filters):
    stmt = select(Supplier).where(supplier_scope(actor))
    if not allows(actor, "internal_directory") and (filters.get("owner_id") or filters.get("need_support") is not None):
        deny("当前身份不能按内部字段筛选")
    for key in ("supplier_type", "sub_category", "stage", "owner_id", "grade"):
        if values := filters.get(key):
            stmt = stmt.where(getattr(Supplier, key).in_(values))
    if pool := filters.get("pool"):
        stmt = stmt.where(Supplier.stage.in_(next(item.stage_codes for item in actor.product.pools if item.code == pool)))
    if filters.get("need_support") is not None:
        stmt = stmt.where(Supplier.need_support == filters["need_support"])
    keyword = filters.get("keyword")
    if keyword:
        conditions = [Supplier.supplier_name.contains(keyword, autoescape=True),
                      Supplier.supplier_code.contains(keyword, autoescape=True)]
        contact_scope = field_scope(actor, "contact")
        if contact_scope is not None:
            conditions.append(contact_scope & Supplier.contact_info.contains(keyword, autoescape=True))
        stmt = stmt.where(or_(*conditions))
    today = business_today()
    if filters.get("overdue") is not None:
        overdue = (Supplier.next_followup_at < today) & (Supplier.stage.not_in(actor.product.stage_codes("is_frozen")))
        stmt = stmt.where(overdue if filters["overdue"] else or_(Supplier.next_followup_at.is_(None), ~overdue))
    status = filters.get("qualification_status")
    if status:
        require_feature(actor, "enable_qualification_tracking")
        expiry = Supplier.qualification_expire_at
        conditions = {
            "expired": expiry < today,
            "expiring": (expiry >= today) & (expiry <= today + timedelta(days=actor.product.rules.qualification_expiring_days)),
            "valid": expiry > today + timedelta(days=actor.product.rules.qualification_expiring_days),
            "missing": expiry.is_(None),
        }
        stmt = stmt.where(or_(*(conditions[value] for value in status)))
    item_conditions = item_status_conditions(actor, filters)
    if item_conditions:
        stmt = stmt.where(Supplier.items.any(and_(*item_conditions)))
    return stmt


def scoped_metrics(session, actor, stmt, total):
    product = actor.product
    today = business_today()
    scope = stmt.with_only_columns(
        Supplier.id, Supplier.stage, Supplier.grade, Supplier.supplier_type,
        Supplier.sub_category, Supplier.qualification_expire_at, Supplier.next_followup_at,
    ).subquery()
    qualified_stages = product.stage_codes("is_qualified")
    frozen_stages = product.stage_codes("is_frozen")
    top_grade = product.entries("grade")[0].code
    tight_statuses = product.item_codes("tight")
    expiring_cutoff = today + timedelta(days=product.rules.qualification_expiring_days)

    agg_cols = [
        func.coalesce(func.sum(case((scope.c.stage.in_(qualified_stages), 1), else_=0)), 0).label("qualified_count"),
        func.coalesce(func.sum(case((scope.c.grade == top_grade, 1), else_=0)), 0).label("top_grade_count"),
        func.coalesce(func.sum(case((
            (scope.c.next_followup_at < today) & scope.c.stage.not_in(frozen_stages), 1
        ), else_=0)), 0).label("overdue_count"),
    ]
    if product.features.enable_qualification_tracking:
        agg_cols.extend([
            func.coalesce(func.sum(case((scope.c.qualification_expire_at < today, 1), else_=0)), 0).label("qualification_expired_count"),
            func.coalesce(func.sum(case((
                (scope.c.qualification_expire_at >= today) & (scope.c.qualification_expire_at <= expiring_cutoff), 1
            ), else_=0)), 0).label("qualification_expiring_count"),
        ])
    counts = session.execute(select(*agg_cols)).mappings().one()
    item_counts = session.execute(select(
        func.count(SupplierItem.id).label("item_count"),
        func.coalesce(func.sum(case((SupplierItem.status.in_(tight_statuses), 1), else_=0)), 0).label("tight_inventory_count"),
    ).where(SupplierItem.supplier_id.in_(select(scope.c.id)))).mappings().one()

    def group_counts(column):
        return {
            json_value(key): count
            for key, count in session.execute(select(column, func.count()).group_by(column))
        }

    sub_categories = [
        value for value in session.scalars(
            select(scope.c.sub_category).where(scope.c.sub_category.is_not(None)).distinct().order_by(scope.c.sub_category)
        ) if value
    ]
    metrics = {
        "total": total,
        "qualified_count": int(counts["qualified_count"]),
        "top_grade_count": int(counts["top_grade_count"]),
        "overdue_count": int(counts["overdue_count"]),
        "item_count": int(item_counts["item_count"]),
        "tight_inventory_count": int(item_counts["tight_inventory_count"]),
        "by_stage": group_counts(scope.c.stage),
        "by_type": group_counts(scope.c.supplier_type),
        "by_grade": group_counts(scope.c.grade),
        "sub_categories": sub_categories,
    }
    if product.features.enable_qualification_tracking:
        metrics["qualification_expired_count"] = int(counts["qualification_expired_count"])
        metrics["qualification_expiring_count"] = int(counts["qualification_expiring_count"])
    return metrics


def list_suppliers(session, actor, filters, page, page_size):
    stmt = filtered_query(actor, filters)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(stmt.options(selectinload(Supplier.items)).order_by(*recent_supplier_order(actor)).offset(
        (page - 1) * page_size).limit(page_size)).all()
    return {"items": [supplier_data(actor, row) for row in rows], "total": total,
            "page": page, "page_size": page_size, "metrics": scoped_metrics(session, actor, stmt, total)}


PINNED_CUSTOM_SUB_CATEGORY_PARENTS = {"zsm": "服务外包"}
OTHER_SUB_CATEGORY_PARENT = "__other__"
OTHER_SUB_CATEGORY_PARENT_NAME = "其他 / 自定义"


def sub_category_options(session, actor):
    require(actor, "read_suppliers")
    product = actor.product
    categories = product.entries("category", include_disabled=True)
    category_names = {item.code: item.name for item in categories}
    category_order = {item.code: index for index, item in enumerate(categories)}

    usage_rows = session.execute(
        select(Supplier.supplier_type, Supplier.sub_category, func.count(Supplier.id))
        .where(supplier_scope(actor), Supplier.sub_category.is_not(None))
        .group_by(Supplier.supplier_type, Supplier.sub_category)
    ).all()

    enabled_presets = product.entries("sub_category")
    preset_by_key = {(item.parent_code, item.code): item for item in enabled_presets}
    all_preset_keys = {(item.parent_code, item.code) for item in product.entries("sub_category", include_disabled=True)}

    preset_counts: dict[tuple[str | None, str], int] = {}
    custom_counts: dict[tuple[str, str], int] = {}

    for raw_type, raw_sub, count in usage_rows:
        sub = (raw_sub or "").strip()
        if not sub or count <= 0:
            continue
        supplier_type = json_value(raw_type)
        if (supplier_type, sub) in preset_by_key:
            preset_counts[(supplier_type, sub)] = preset_counts.get((supplier_type, sub), 0) + int(count)
            continue
        # Disabled presets are excluded from filter options when not enabled.
        if (supplier_type, sub) in all_preset_keys:
            continue
        pinned = PINNED_CUSTOM_SUB_CATEGORY_PARENTS.get(sub)
        if pinned and pinned in category_names:
            parent_code = pinned
        elif supplier_type in category_names:
            parent_code = supplier_type
        else:
            parent_code = OTHER_SUB_CATEGORY_PARENT
        custom_counts[(parent_code, sub)] = custom_counts.get((parent_code, sub), 0) + int(count)

    items = [
        {
            "code": item.code,
            "name": item.name,
            "parent_code": item.parent_code,
            "parent_name": category_names.get(item.parent_code, item.parent_code),
            "source": "preset",
            "reference_count": preset_counts.get((item.parent_code, item.code), 0),
        }
        for item in enabled_presets
    ]
    for (parent_code, sub), count in sorted(
        custom_counts.items(),
        key=lambda entry: (
            entry[0][0] == OTHER_SUB_CATEGORY_PARENT,
            category_order.get(entry[0][0], len(category_order)),
            entry[0][1],
        ),
    ):
        items.append({
            "code": sub,
            "name": sub,
            "parent_code": parent_code,
            "parent_name": OTHER_SUB_CATEGORY_PARENT_NAME if parent_code == OTHER_SUB_CATEGORY_PARENT else category_names.get(parent_code, parent_code),
            "source": "custom",
            "reference_count": count,
        })
    return {"items": items}


def item_status_conditions(actor, filters):
    conditions = []
    if statuses := filters.get("item_status"):
        conditions.append(SupplierItem.status.in_(statuses))
    if filters.get("low_stock"):
        conditions.append(SupplierItem.status.in_(actor.product.item_codes("tight")))
    return conditions


def inventory_query(actor, filters, sku=None, only_qualified=False):
    require_feature(actor, "enable_inventory_ledger")
    require(actor, "read_inventory")
    scope = filtered_query(actor, {**filters, "keyword": None, "item_status": None, "low_stock": False})
    stmt = select(SupplierItem, Supplier).join(Supplier).where(
        Supplier.id.in_(scope.with_only_columns(Supplier.id)), *item_status_conditions(actor, filters),
    )
    if sku:
        stmt = stmt.where(SupplierItem.sku_code == sku)
    if keyword := filters.get("keyword"):
        stmt = stmt.where(or_(*(column.contains(keyword, autoescape=True) for column in (
            SupplierItem.item_name, SupplierItem.sku_code, SupplierItem.spec,
            Supplier.supplier_name, Supplier.supplier_code,
        ))))
    if only_qualified:
        stmt = stmt.where(Supplier.stage.in_(actor.product.stage_codes("is_qualified")), SupplierItem.status.not_in(actor.product.item_codes("paused")))
    return stmt.order_by(*recent_supplier_order(actor), SupplierItem.id)


def inventory(session, actor, filters, sku, only_qualified, page, page_size):
    stmt = inventory_query(actor, filters, sku, only_qualified)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [item_data(actor, supplier, item, inventory=True) for item, supplier in rows],
            "total": total, "page": page, "page_size": page_size}


def summary(session, actor, filters):
    require(actor, "read_summary")
    rows = session.scalars(filtered_query(actor, filters).options(selectinload(Supplier.items))).all()
    def grouped(field):
        result = {}
        for row in rows:
            key = json_value(getattr(row, field))
            result[key] = result.get(key, 0) + 1
        return result
    product = actor.product
    top_grade = product.entries("grade")[0].code
    qualified, tight = product.stage_codes("is_qualified"), product.item_codes("tight")
    by_type = grouped("supplier_type")
    by_stage = grouped("stage")
    by_grade = grouped("grade")
    result = {
        "total": len(rows), "qualified_count": sum(row.stage in qualified for row in rows),
        "a_grade_ratio": sum(row.grade == top_grade for row in rows) / len(rows) if rows else 0,
        "tight_inventory_count": sum(item.status in tight for row in rows for item in row.items),
        "by_type": by_type, "by_stage": by_stage, "by_grade": by_grade,
        "labels": {
            "type": {code: dict_label(product, "category", code) for code in by_type},
            "stage": {code: stage_label(product, code) for code in by_stage},
            "grade": {code: dict_label(product, "grade", code) for code in by_grade},
            **({"qualification_status": {item.code: item.name for item in product.entries("qualification_status")}}
               if product.features.enable_qualification_tracking else {}),
        },
    }
    if field_scope(actor, "commercial") is not None:
        result["estimated_annual_amount"] = str(sum((row.estimated_annual_amount or 0) for row in rows
                                                   if field_visible(actor, row, "commercial")))
    if product.features.enable_qualification_tracking:
        states = [qualification_status(row.qualification_expire_at, product.rules.qualification_expiring_days) for row in rows]
        result.update(qualification_expiring_count=states.count("expiring"), qualification_expired_count=states.count("expired"))
    return result


def alerts(session, actor, expire_days=None):
    require(actor, "read_alerts")
    product = actor.product
    rows = session.scalars(select(Supplier).where(supplier_scope(actor)).options(selectinload(Supplier.items))).all()
    today = business_today()
    frozen, tight = product.stage_codes("is_frozen"), product.item_codes("tight")
    result = {
        "overdue": [supplier_data(actor, row) for row in rows if
                    row.next_followup_at and row.next_followup_at < today and row.stage not in frozen],
        "qualification_expired": [], "qualification_expiring": [],
        "tight_inventory": [item_data(actor, row, item, inventory=True) for row in rows for item in row.items if item.status in tight],
    }
    if product.features.enable_qualification_tracking:
        days = product.rules.qualification_expiring_days if expire_days is None else expire_days
        for row in rows:
            status = qualification_status(row.qualification_expire_at, days, today)
            if status in {"expired", "expiring"}:
                result[f"qualification_{status}"].append(supplier_data(actor, row))
    return result


def normalize(value):
    return re.sub(r"[\s\-()（）]", "", unicodedata.normalize("NFKC", value or "")).casefold()


def name_matches(candidate_name, name, fuzzy=True):
    query, candidate = normalize(name), normalize(candidate_name)
    return bool(query) and (query == candidate or (fuzzy and (
        query in candidate or candidate in query or SequenceMatcher(None, query, candidate).ratio() >= 0.82
    )))


def duplicate_rows(session, name=None, contact=None, exclude_id=None, fuzzy=True):
    norm_contact = normalize(contact)
    matches = []
    for row in session.scalars(select(Supplier).order_by(Supplier.id)):
        if row.id == exclude_id:
            continue
        name_match = name_matches(row.supplier_name, name, fuzzy)
        if name_match or (norm_contact and norm_contact == normalize(row.contact_info)):
            matches.append(row)
    return matches


def duplicates(session, actor, name, contact, exclude_id):
    if not (allows(actor, "create") or allows(actor, "edit")):
        deny()
    if not name and not contact:
        raise HTTPException(422, "请提供供应商名称或联系方式")
    if exclude_id is not None:
        get_supplier(session, actor, exclude_id)
    matches, restricted = [], False
    for row in duplicate_rows(session, name, contact, exclude_id):
        name_matched = name_matches(row.supplier_name, name)
        if can_view(actor, row) and (name_matched or field_visible(actor, row, "contact")):
            # Do not echo contact details or commercial fields from matched rows.
            matches.append({"id": row.id, "supplier_code": row.supplier_code, "supplier_name": row.supplier_name})
        else:
            restricted = True
    return {"matches": matches, "restricted_match": restricted}


def check_duplicate_write(session, name=None, contact=None, exclude_id=None):
    if duplicate_rows(session, name, contact, exclude_id, fuzzy=False):
        # Same generic response whether the existing row is visible or hidden.
        raise HTTPException(409, "供应商名称或联系方式已存在，请联系采购负责人核对")


def eligible(actor, user, permission):
    if user is None or not user.is_active:
        return False
    policy = actor.product.policy(user.role)
    return (policy is not None and permission in policy.permissions
            and (not department_limited(actor) or user.department_id == actor.user.department_id))


def validate_owner(session, actor, owner_id, collaborator_ids):
    owner = session.get(User, owner_id)
    if not eligible(actor, owner, "eligible_owner"):
        raise HTTPException(422, "负责人必须为启用的总负责人或 AI 专家")
    for collaborator_id in collaborator_ids:
        user = session.get(User, collaborator_id)
        if not eligible(actor, user, "eligible_collaborator") or collaborator_id == owner_id:
            raise HTTPException(422, "协作人必须为负责人以外的有效 AI 专家")
    return owner


def validate_support(session, actor, values, *, assignee_changed=True):
    if values.get("need_support") and not (values.get("support_detail") or "").strip():
        raise HTTPException(422, "需要支持时必须填写支持说明")
    assignee_id = values.get("support_assignee_id")
    if assignee_changed and assignee_id is not None:
        user = session.get(User, assignee_id)
        if not eligible(actor, user, "eligible_collaborator"):
            raise HTTPException(422, "支持人必须为启用的 AI 专家")


def create_supplier(session, actor, payload):
    require(actor, "create")
    data = payload.model_dump()
    reject_ai_freeze(actor, data["stage"])
    validate_fields(actor, data, {"supplier_type": "category", "grade": "grade", "source_channel": "source_channel"})
    data["stage"] = data["stage"] or actor.product.stage_codes("is_default")[0]
    data["grade"] = data["grade"] or actor.product.default("grade")
    assigns_personnel = data["owner_id"] is not None or data["collaborator_ids"] or data["support_assignee_id"] is not None
    if assigns_personnel and (not allows(actor, "assign_web") or actor.client_source != "web"):
        deny("当前身份只能建档至本人，分派须由总负责人在网页端操作")
    owner_id = data.pop("owner_id") or actor.user.id
    owner = validate_owner(session, actor, owner_id, data["collaborator_ids"])
    validate_support(session, actor, data)
    validate_sub_category(actor, data["supplier_type"], data["sub_category"])
    check_duplicate_write(session, data["supplier_name"], data["contact_info"])
    if data["supplier_code"] is None:
        prefix = f"SUP-{business_today().year}-"
        codes = session.scalars(select(Supplier.supplier_code).where(Supplier.supplier_code.startswith(prefix))).all()
        next_number = max((int(c[len(prefix):]) for c in codes if c[len(prefix):].isdigit()), default=0) + 1
        if next_number > 9999:
            raise HTTPException(409, "当年度供应商编码已用尽")
        data["supplier_code"] = f"{prefix}{next_number:04d}"
    row = Supplier(**data, owner_id=owner_id, department_id=owner.department_id)
    definition = actor.product.stage(row.stage)
    if definition is None:
        raise HTTPException(422, "无效的合作阶段")
    if definition.is_frozen:
        require_stage(actor, row, row.stage)
    row.extra_fields = merge_extra_fields(actor, row, {}, data["extra_fields"])
    session.add(row)
    session.flush()
    audit(session, actor, "create", row, row)
    return supplier_data(actor, row)


def update_supplier(session, actor, supplier_id, payload):
    require(actor, "edit")
    reject_ai_freeze(actor, payload.stage)
    row = get_supplier(session, actor, supplier_id)
    require_edit(actor, row)
    data = payload.model_dump(exclude_unset=True)
    if "qualification_expire_at" in data:
        require_feature(actor, "enable_qualification_tracking")
    if "stage" in data:
        require_stage(actor, row, data["stage"])
    if "supplier_name" in data or "contact_info" in data:
        check_duplicate_write(session, data.get("supplier_name"), data.get("contact_info"), row.id)
    fields = {"supplier_type": "category", "grade": "grade", "source_channel": "source_channel"}
    validate_fields(actor, {key: value for key, value in data.items() if getattr(row, key) != value}, fields)
    supplier_type = data.get("supplier_type", row.supplier_type)
    if supplier_type != row.supplier_type:
        data.setdefault("sub_category", None)
    if "sub_category" in data:
        validate_sub_category(
            actor, supplier_type, data["sub_category"],
            existing_type=row.supplier_type, existing_sub_category=row.sub_category,
        )
    if "extra_fields" in data:
        data["extra_fields"] = merge_extra_fields(actor, row, row.extra_fields, data["extra_fields"])
    assignee_changed = data.get("support_assignee_id", row.support_assignee_id) != row.support_assignee_id
    if assignee_changed and (not allows(actor, "assign_web") or actor.client_source != "web"):
        deny("仅总负责人可在网页端指派支持人员")
    validate_support(session, actor, {**columns(row), **data}, assignee_changed=assignee_changed)
    before = columns(row)
    for key, value in data.items():
        setattr(row, key, value)
    session.flush()
    audit(session, actor, "update", row, row, before)
    return supplier_data(actor, row)


def validate_fields(actor, data, dictionary_fields):
    for field, dictionary in dictionary_fields.items():
        if data.get(field) is not None and data[field] not in actor.product.codes(dictionary):
            raise HTTPException(422, f"无效的字典值：{field}")
    if data.get("qualification_expire_at") is not None:
        require_feature(actor, "enable_qualification_tracking")


def validate_sub_category(actor, supplier_type, sub_category, *, existing_type=None, existing_sub_category=None):
    if sub_category is None:
        return
    cleaned = sub_category.strip()
    if not cleaned:
        raise HTTPException(422, "二级分类不能为空")
    category = actor.product.item("category", supplier_type)
    same_parent_presets = [
        item for item in actor.product.entries("sub_category", include_disabled=True)
        if item.parent_code == supplier_type
    ]
    exact_preset = next((item for item in same_parent_presets if item.code == cleaned), None)
    if exact_preset is not None:
        if exact_preset.enabled:
            return
        if existing_type == supplier_type and existing_sub_category == cleaned:
            return
        raise HTTPException(422, "该预设二级分类已停用，不可新选")
    lowered = cleaned.casefold()
    if any(item.code.strip().casefold() == lowered or item.name.strip().casefold() == lowered for item in same_parent_presets):
        raise HTTPException(422, "自定义二级分类不得与同大类已有预设重名，请直接选择预设项")
    if not category or not category.attributes.allow_custom_subcategory:
        raise HTTPException(422, "该类别不允许此二级分类")


def require_sub_category_admin(actor):
    if actor.user.role != Role.COMPANY_LEADER or actor.client_source != "web":
        deny("仅总负责人可在网页端管理二级分类")


def admin_sub_categories(session, actor):
    require_sub_category_admin(actor)
    product = actor.product
    categories = product.entries("category", include_disabled=True)
    category_names = {item.code: item.name for item in categories}
    category_order = {item.code: index for index, item in enumerate(categories)}

    # Company-wide count across ALL pools and stages
    usage_rows = session.execute(
        select(Supplier.supplier_type, Supplier.sub_category, func.count(Supplier.id))
        .where(Supplier.sub_category.is_not(None))
        .group_by(Supplier.supplier_type, Supplier.sub_category)
    ).all()

    all_presets = product.entries("sub_category", include_disabled=True)
    preset_by_key = {(item.parent_code, item.code): item for item in all_presets}
    preset_counts: dict[tuple[str | None, str], int] = {}
    custom_counts: dict[tuple[str, str], int] = {}

    for raw_type, raw_sub, count in usage_rows:
        sub = (raw_sub or "").strip()
        if not sub or count <= 0:
            continue
        supplier_type = json_value(raw_type)
        if (supplier_type, sub) in preset_by_key:
            preset_counts[(supplier_type, sub)] = preset_counts.get((supplier_type, sub), 0) + int(count)
            continue
        pinned = PINNED_CUSTOM_SUB_CATEGORY_PARENTS.get(sub)
        if pinned and pinned in category_names:
            parent_code = pinned
        elif supplier_type in category_names:
            parent_code = supplier_type
        else:
            parent_code = OTHER_SUB_CATEGORY_PARENT
        custom_counts[(parent_code, sub)] = custom_counts.get((parent_code, sub), 0) + int(count)

    items = [
        {
            "code": item.code,
            "name": item.name,
            "parent_code": item.parent_code,
            "parent_name": category_names.get(item.parent_code, item.parent_code),
            "source": "preset",
            "enabled": bool(item.enabled),
            "reference_count": preset_counts.get((item.parent_code, item.code), 0),
            "sort_order": item.sort_order,
        }
        for item in all_presets
    ]
    for (parent_code, sub), count in sorted(
        custom_counts.items(),
        key=lambda entry: (
            entry[0][0] == OTHER_SUB_CATEGORY_PARENT,
            category_order.get(entry[0][0], len(category_order)),
            entry[0][1],
        ),
    ):
        items.append({
            "code": sub,
            "name": sub,
            "parent_code": parent_code,
            "parent_name": OTHER_SUB_CATEGORY_PARENT_NAME if parent_code == OTHER_SUB_CATEGORY_PARENT else category_names.get(parent_code, parent_code),
            "source": "custom",
            "enabled": True,
            "reference_count": count,
            "sort_order": None,
        })
    return {
        "items": items,
        "categories": [
            {
                "code": item.code,
                "name": item.name,
                "enabled": bool(item.enabled),
                "allow_custom_subcategory": bool(item.attributes.allow_custom_subcategory),
            }
            for item in categories
        ],
    }


def toggle_sub_category_status(session, actor, sub_code, payload):
    require_sub_category_admin(actor)
    item = session.scalar(
        select(DictItem).where(DictItem.dict_type == "sub_category", DictItem.code == sub_code)
    )
    if item is None:
        raise HTTPException(404, "预设二级分类不存在")
    before_enabled = bool(item.enabled)
    item.enabled = payload.enabled
    session.flush()
    if before_enabled != item.enabled:
        session.add(AuditLog(
            user_id=actor.user.id,
            client_source=actor.client_source,
            action="toggle_sub_category",
            target_type="supplier",
            target_id=0,
            department_id=actor.user.department_id,
            changes_json=json_value({
                "parent_code": {"before": item.parent_code, "after": item.parent_code},
                "sub_category": {"before": item.code, "after": item.code},
                "enabled": {"before": before_enabled, "after": bool(item.enabled)},
            }),
            switch_token_id=actor.switch_token_id,
        ))
        session.flush()
    return {
        "code": item.code,
        "name": item.name,
        "parent_code": item.parent_code,
        "enabled": bool(item.enabled),
    }


def migrate_sub_category(session, actor, payload):
    require_sub_category_admin(actor)
    parent_code = payload.parent_code.strip()
    source_code = payload.source_code.strip()
    target_code = payload.target_code.strip()
    if not source_code or not target_code:
        raise HTTPException(422, "原分类与目标分类不能为空")
    if source_code == target_code:
        raise HTTPException(422, "目标分类不能与原分类相同")

    all_presets = [
        item for item in actor.product.entries("sub_category", include_disabled=True)
        if item.parent_code == parent_code
    ]
    if any(item.code == source_code for item in all_presets):
        raise HTTPException(422, "预设二级分类请使用启停切换，仅自定义分类支持迁移清理")
    target_preset = next((item for item in all_presets if item.code == target_code and item.enabled), None)
    if target_preset is None:
        raise HTTPException(422, "目标分类必须为同大类下启用中的预设二级分类")

    affected = session.scalars(
        select(Supplier)
        .where(Supplier.supplier_type == parent_code, Supplier.sub_category == source_code)
        .order_by(Supplier.id)
    ).all()
    if not affected:
        raise HTTPException(422, "当前没有引用该自定义二级分类的供应商记录")

    affected_ids = [row.id for row in affected]
    for row in affected:
        row.sub_category = target_code
    session.flush()
    session.add(AuditLog(
        user_id=actor.user.id,
        client_source=actor.client_source,
        action="migrate_sub_category",
        target_type="supplier",
        target_id=affected_ids[0],
        department_id=actor.user.department_id,
        changes_json=json_value({
            "parent_code": {"before": parent_code, "after": parent_code},
            "sub_category": {"before": source_code, "after": target_code},
            "affected_count": {"before": 0, "after": len(affected_ids)},
            "affected_supplier_ids": {"before": [], "after": affected_ids},
        }),
        switch_token_id=actor.switch_token_id,
    ))
    session.flush()
    return {
        "parent_code": parent_code,
        "source_code": source_code,
        "target_code": target_code,
        "affected_count": len(affected_ids),
        "affected_supplier_ids": affected_ids,
    }


def merge_extra_fields(actor, supplier, existing, changes):
    definitions = {field.code: field for field in actor.product.custom_fields}
    result = dict(existing or {})
    for code, value in changes.items():
        field = definitions.get(code)
        if field is None:
            raise HTTPException(422, "存在未定义的自定义字段")
        if not field_visible(actor, supplier, field.field_group):
            deny()
        if value is None:
            result.pop(code, None)
        else:
            try:
                result[code] = validate_custom_value(field, value)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
    return result


def change_stage(session, actor, supplier_id, payload):
    reject_ai_freeze(actor, payload.stage)
    if not (allows(actor, "edit") or allows(actor, "freeze_web")):
        deny()
    row = get_supplier(session, actor, supplier_id)
    require_stage(actor, row, payload.stage)
    before = columns(row)
    row.stage = payload.stage
    session.flush()
    audit(session, actor, "change_stage", row, row, before)
    return supplier_data(actor, row)


def assign_supplier(session, actor, supplier_id, payload):
    require(actor, "assign_web")
    if actor.client_source != "web":
        deny("仅网页端可分派供应商")
    row = get_supplier(session, actor, supplier_id)
    owner = validate_owner(session, actor, payload.owner_id, payload.collaborator_ids)
    before = columns(row)
    row.owner_id, row.department_id = owner.id, owner.department_id
    row.collaborator_ids = payload.collaborator_ids
    session.flush()
    audit(session, actor, "assign", row, row, before)
    return supplier_data(actor, row)


def add_followup(session, actor, supplier_id, payload):
    require(actor, "followup")
    reject_ai_freeze(actor, payload.stage_after)
    supplier = get_supplier(session, actor, supplier_id)
    require_followup(actor, supplier)
    if payload.stage_after is not None:
        require_stage(actor, supplier, payload.stage_after)
    before = columns(supplier)
    data = payload.model_dump()
    validate_fields(actor, data, {"followup_method": "followup_method", "result": "followup_result"})
    row = SupplierFollowup(**data, supplier_id=supplier.id, operator_id=actor.user.id)
    session.add(row)
    # Historical backfills never rewind the current followup schedule.
    if supplier.last_followup_at is None or row.followup_date >= supplier.last_followup_at:
        supplier.last_followup_at = row.followup_date
        if "next_followup_at" in payload.model_fields_set:
            supplier.next_followup_at = row.next_followup_at
    if row.stage_after is not None:
        supplier.stage = row.stage_after
    session.flush()
    audit(session, actor, "add_followup", row, supplier)
    audit(session, actor, "followup_sync", supplier, supplier, before)
    return columns(row)


def create_item(session, actor, supplier_id, payload):
    require(actor, "edit_items")
    supplier = get_supplier(session, actor, supplier_id)
    require_edit(actor, supplier, "edit_items")
    data = payload.model_dump()
    validate_fields(actor, data, {"status": "item_status"})
    data["status"] = data["status"] or actor.product.default("item_status")
    validate_item_timing(actor, supplier, data)
    row = SupplierItem(**data, supplier_id=supplier.id)
    session.add(row)
    session.flush()
    audit(session, actor, "create_item", row, supplier)
    return item_data(actor, supplier, row)


def update_item(session, actor, supplier_id, item_id, payload):
    require(actor, "edit_items")
    supplier = get_supplier(session, actor, supplier_id)
    require_edit(actor, supplier, "edit_items")
    item = session.scalar(select(SupplierItem).where(SupplierItem.id == item_id, SupplierItem.supplier_id == supplier.id))
    if item is None:
        raise HTTPException(404, "供货目录不存在")
    data = payload.model_dump(exclude_unset=True)
    if data.get("status") != item.status:
        validate_fields(actor, data, {"status": "item_status"})
    validate_item_timing(actor, supplier, data)
    before = columns(item)
    for key, value in data.items():
        setattr(item, key, value)
    session.flush()
    audit(session, actor, "update_item", item, supplier, before)
    return item_data(actor, supplier, item)


def validate_item_timing(actor, supplier, data):
    if actor.product.uses_metric(supplier.supplier_type):
        if data.get("lead_time_days") is not None:
            raise HTTPException(422, "该类别请填写完成时间指标")
    elif data.get("completion_time_metric") is not None:
        raise HTTPException(422, "该类别须填写数值交期")
