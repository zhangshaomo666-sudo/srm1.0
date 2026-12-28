"""Scoped queries and transactional writes shared by all HTTP entry points."""

from datetime import date, timedelta
from difflib import SequenceMatcher
import re
import unicodedata

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from backend.core.rbac import (
    CATALOG_ROLES, EDITORS, EXPERTS, FOLLOWUP_ROLES, LEADERS, MANAGERS, can_view, deny, require_edit,
    require_followup, require_role, require_stage, sensitive_visible, supplier_scope,
)
from backend.models import Grade, ItemStatus, Role, Stage, Supplier, SupplierFollowup, SupplierItem, SupplierType, User
from backend.models.enums import SUPPLIER_POOLS
from backend.services.audit import audit
from backend.services.serialization import columns, item_data, json_value, qualification_status, supplier_data


def get_supplier(session, actor, supplier_id):
    stmt = select(Supplier).where(Supplier.id == supplier_id, supplier_scope(actor)).options(
        selectinload(Supplier.items), selectinload(Supplier.followups)
    )
    supplier = session.scalar(stmt)
    if supplier is None:
        raise HTTPException(404, "供应商不存在或不可见")
    return supplier


def recent_supplier_order():
    return func.coalesce(Supplier.last_followup_at, Supplier.created_at).desc(), Supplier.id.desc()


def filtered_query(actor, filters):
    stmt = select(Supplier).where(supplier_scope(actor))
    if actor.user.role in CATALOG_ROLES and (filters.get("owner_id") or filters.get("need_support") is not None):
        deny("当前身份不能按内部字段筛选")
    for key in ("supplier_type", "sub_category", "stage", "owner_id", "grade"):
        if values := filters.get(key):
            stmt = stmt.where(getattr(Supplier, key).in_(values))
    if pool := filters.get("pool"):
        stmt = stmt.where(Supplier.stage.in_(SUPPLIER_POOLS[pool]))
    if filters.get("need_support") is not None:
        stmt = stmt.where(Supplier.need_support == filters["need_support"])
    keyword = filters.get("keyword")
    if keyword:
        conditions = [Supplier.supplier_name.contains(keyword, autoescape=True),
                      Supplier.supplier_code.contains(keyword, autoescape=True)]
        if actor.user.role in LEADERS | {Role.SYSTEM_ADMIN}:
            conditions.append(Supplier.contact_info.contains(keyword, autoescape=True))
        elif actor.user.role in EXPERTS:
            conditions.append((Supplier.owner_id == actor.user.id) & Supplier.contact_info.contains(keyword, autoescape=True))
        stmt = stmt.where(or_(*conditions))
    today = date.today()
    if filters.get("overdue") is not None:
        overdue = (Supplier.next_followup_at < today) & (Supplier.stage != Stage.FROZEN)
        stmt = stmt.where(overdue if filters["overdue"] else or_(Supplier.next_followup_at.is_(None), ~overdue))
    status = filters.get("qualification_status")
    if status:
        expiry = Supplier.qualification_expire_at
        conditions = {
            "expired": expiry < today,
            "expiring": (expiry >= today) & (expiry <= today + timedelta(days=30)),
            "valid": expiry > today + timedelta(days=30),
            "missing": expiry.is_(None),
        }
        stmt = stmt.where(or_(*(conditions[value] for value in status)))
    item_conditions = item_status_conditions(filters)
    if item_conditions:
        stmt = stmt.where(Supplier.items.any(and_(*item_conditions)))
    return stmt


def list_suppliers(session, actor, filters, page, page_size):
    stmt = filtered_query(actor, filters)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(stmt.options(selectinload(Supplier.items)).order_by(*recent_supplier_order()).offset(
        (page - 1) * page_size).limit(page_size)).all()
    return {"items": [supplier_data(actor, row) for row in rows], "total": total,
            "page": page, "page_size": page_size}


def item_status_conditions(filters):
    conditions = []
    if statuses := filters.get("item_status"):
        conditions.append(SupplierItem.status.in_(statuses))
    if filters.get("low_stock"):
        conditions.append(SupplierItem.status == ItemStatus.TIGHT)
    return conditions


def inventory_query(actor, filters, sku=None, only_qualified=False):
    scope = filtered_query(actor, {**filters, "keyword": None, "item_status": None, "low_stock": False})
    stmt = select(SupplierItem, Supplier).join(Supplier).where(
        Supplier.id.in_(scope.with_only_columns(Supplier.id)), *item_status_conditions(filters),
    )
    if sku:
        stmt = stmt.where(SupplierItem.sku_code == sku)
    if keyword := filters.get("keyword"):
        stmt = stmt.where(or_(*(column.contains(keyword, autoescape=True) for column in (
            SupplierItem.item_name, SupplierItem.sku_code, SupplierItem.spec,
            Supplier.supplier_name, Supplier.supplier_code,
        ))))
    if only_qualified:
        stmt = stmt.where(Supplier.stage == Stage.QUALIFIED, SupplierItem.status != ItemStatus.PAUSED)
    return stmt.order_by(*recent_supplier_order(), SupplierItem.id)


def inventory(session, actor, filters, sku, only_qualified, page, page_size):
    stmt = inventory_query(actor, filters, sku, only_qualified)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [item_data(actor, supplier, item, inventory=True) for item, supplier in rows],
            "total": total, "page": page, "page_size": page_size}


def summary(session, actor, filters):
    require_role(actor, LEADERS | {Role.SYSTEM_ADMIN})
    rows = session.scalars(filtered_query(actor, filters).options(selectinload(Supplier.items))).all()
    def grouped(field):
        result = {}
        for row in rows:
            key = json_value(getattr(row, field))
            result[key] = result.get(key, 0) + 1
        return result
    return {
        "total": len(rows), "qualified_count": sum(r.stage == Stage.QUALIFIED for r in rows),
        "a_grade_ratio": sum(r.grade == Grade.CORE for r in rows) / len(rows) if rows else 0,
        "estimated_annual_amount": str(sum((r.estimated_annual_amount or 0) for r in rows)),
        "qualification_expiring_count": sum(qualification_status(r.qualification_expire_at) == "expiring" for r in rows),
        "qualification_expired_count": sum(qualification_status(r.qualification_expire_at) == "expired" for r in rows),
        "tight_inventory_count": sum(i.status == ItemStatus.TIGHT for r in rows for i in r.items),
        "by_type": grouped("supplier_type"), "by_stage": grouped("stage"), "by_grade": grouped("grade"),
    }


def alerts(session, actor, expire_days=30):
    rows = session.scalars(select(Supplier).where(supplier_scope(actor)).options(selectinload(Supplier.items))).all()
    today = date.today()
    return {
        "overdue": [supplier_data(actor, r) for r in rows if r.next_followup_at and r.next_followup_at < today and r.stage != Stage.FROZEN],
        "qualification_expired": [supplier_data(actor, r) for r in rows if r.qualification_expire_at and r.qualification_expire_at < today],
        "qualification_expiring": [supplier_data(actor, r) for r in rows if r.qualification_expire_at and today <= r.qualification_expire_at <= today + timedelta(days=expire_days)],
        "tight_inventory": [item_data(actor, r, i, inventory=True) for r in rows for i in r.items if i.status == ItemStatus.TIGHT],
    }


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
    require_role(actor, EDITORS)
    if not name and not contact:
        raise HTTPException(422, "请提供供应商名称或联系方式")
    if exclude_id is not None:
        get_supplier(session, actor, exclude_id)
    matches, restricted = [], False
    for row in duplicate_rows(session, name, contact, exclude_id):
        name_matched = name_matches(row.supplier_name, name)
        if can_view(actor, row) and (name_matched or sensitive_visible(actor, row)):
            # Do not echo contact details or commercial fields from matched rows.
            matches.append({"id": row.id, "supplier_code": row.supplier_code, "supplier_name": row.supplier_name})
        else:
            restricted = True
    return {"matches": matches, "restricted_match": restricted}


def check_duplicate_write(session, name=None, contact=None, exclude_id=None):
    if duplicate_rows(session, name, contact, exclude_id, fuzzy=False):
        # Same generic response whether the existing row is visible or hidden.
        raise HTTPException(409, "供应商名称或联系方式已存在，请联系采购负责人核对")


def validate_owner(session, owner_id, collaborator_ids):
    owner = session.get(User, owner_id)
    if owner is None or not owner.is_active or owner.role not in EDITORS:
        raise HTTPException(422, "负责人必须为启用的总负责人或 AI 专家")
    for collaborator_id in collaborator_ids:
        user = session.get(User, collaborator_id)
        if user is None or not user.is_active or user.role not in EXPERTS or collaborator_id == owner_id:
            raise HTTPException(422, "协作人必须为负责人以外的有效 AI 专家")
    return owner


def validate_support(session, values, *, assignee_changed=True):
    if values.get("need_support") and not (values.get("support_detail") or "").strip():
        raise HTTPException(422, "需要支持时必须填写支持说明")
    assignee_id = values.get("support_assignee_id")
    if assignee_changed and assignee_id is not None:
        user = session.get(User, assignee_id)
        if user is None or not user.is_active or user.role not in EXPERTS:
            raise HTTPException(422, "支持人必须为启用的 AI 专家")


def create_supplier(session, actor, payload):
    require_role(actor, EDITORS)
    data = payload.model_dump()
    assigns_personnel = data["owner_id"] is not None or data["collaborator_ids"] or data["support_assignee_id"] is not None
    if assigns_personnel and (actor.user.role not in MANAGERS or actor.client_source != "web"):
        deny("当前身份只能建档至本人，分派须由总负责人在网页端操作")
    owner_id = data.pop("owner_id") or actor.user.id
    owner = validate_owner(session, owner_id, data["collaborator_ids"])
    validate_support(session, data)
    validate_sub_category(data["supplier_type"], data["sub_category"])
    check_duplicate_write(session, data["supplier_name"], data["contact_info"])
    if data["supplier_code"] is None:
        prefix = f"SUP-{date.today().year}-"
        codes = session.scalars(select(Supplier.supplier_code).where(Supplier.supplier_code.startswith(prefix))).all()
        next_number = max((int(c[len(prefix):]) for c in codes if c[len(prefix):].isdigit()), default=0) + 1
        if next_number > 9999:
            raise HTTPException(409, "当年度供应商编码已用尽")
        data["supplier_code"] = f"{prefix}{next_number:04d}"
    row = Supplier(**data, owner_id=owner_id, department_id=owner.department_id)
    require_stage(actor, row, row.stage)
    session.add(row)
    session.flush()
    audit(session, actor, "create", row, row)
    return supplier_data(actor, row)


def update_supplier(session, actor, supplier_id, payload):
    require_role(actor, EDITORS)
    row = get_supplier(session, actor, supplier_id)
    require_edit(actor, row)
    data = payload.model_dump(exclude_unset=True)
    if "stage" in data:
        require_stage(actor, row, data["stage"])
    if "supplier_name" in data or "contact_info" in data:
        check_duplicate_write(session, data.get("supplier_name"), data.get("contact_info"), row.id)
    supplier_type = data.get("supplier_type", row.supplier_type)
    if supplier_type != SupplierType.OUTSOURCING and "supplier_type" in data:
        data.setdefault("sub_category", None)
    validate_sub_category(supplier_type, data.get("sub_category", row.sub_category))
    assignee_changed = data.get("support_assignee_id", row.support_assignee_id) != row.support_assignee_id
    if assignee_changed and (actor.user.role not in MANAGERS or actor.client_source != "web"):
        deny("仅总负责人可在网页端指派支持人员")
    validate_support(session, {**columns(row), **data}, assignee_changed=assignee_changed)
    before = columns(row)
    for key, value in data.items():
        setattr(row, key, value)
    session.flush()
    audit(session, actor, "update", row, row, before)
    return supplier_data(actor, row)


def validate_sub_category(supplier_type, sub_category):
    if sub_category is not None and supplier_type != SupplierType.OUTSOURCING:
        raise HTTPException(422, "仅服务外包可设置二级分类")


def change_stage(session, actor, supplier_id, payload):
    require_role(actor, EDITORS)
    row = get_supplier(session, actor, supplier_id)
    require_stage(actor, row, payload.stage)
    before = columns(row)
    row.stage = payload.stage
    session.flush()
    audit(session, actor, "change_stage", row, row, before)
    return supplier_data(actor, row)


def assign_supplier(session, actor, supplier_id, payload):
    require_role(actor, MANAGERS)
    if actor.client_source != "web":
        deny("仅网页端可分派供应商")
    row = get_supplier(session, actor, supplier_id)
    owner = validate_owner(session, payload.owner_id, payload.collaborator_ids)
    before = columns(row)
    row.owner_id, row.department_id = owner.id, owner.department_id
    row.collaborator_ids = payload.collaborator_ids
    session.flush()
    audit(session, actor, "assign", row, row, before)
    return supplier_data(actor, row)


def add_followup(session, actor, supplier_id, payload):
    require_role(actor, FOLLOWUP_ROLES)
    supplier = get_supplier(session, actor, supplier_id)
    require_followup(actor, supplier)
    if payload.stage_after is not None:
        require_stage(actor, supplier, payload.stage_after)
    before = columns(supplier)
    row = SupplierFollowup(**payload.model_dump(), supplier_id=supplier.id, operator_id=actor.user.id)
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
    require_role(actor, EDITORS)
    supplier = get_supplier(session, actor, supplier_id)
    require_edit(actor, supplier)
    data = payload.model_dump()
    validate_item_timing(supplier, data)
    row = SupplierItem(**data, supplier_id=supplier.id)
    session.add(row)
    session.flush()
    audit(session, actor, "create_item", row, supplier)
    return item_data(actor, supplier, row)


def update_item(session, actor, supplier_id, item_id, payload):
    require_role(actor, EDITORS)
    supplier = get_supplier(session, actor, supplier_id)
    require_edit(actor, supplier)
    item = session.scalar(select(SupplierItem).where(SupplierItem.id == item_id, SupplierItem.supplier_id == supplier.id))
    if item is None:
        raise HTTPException(404, "供货目录不存在")
    data = payload.model_dump(exclude_unset=True)
    validate_item_timing(supplier, data)
    before = columns(item)
    for key, value in data.items():
        setattr(item, key, value)
    session.flush()
    audit(session, actor, "update_item", item, supplier, before)
    return item_data(actor, supplier, item)


def validate_item_timing(supplier, data):
    if supplier.supplier_type == SupplierType.OUTSOURCING:
        if data.get("lead_time_days") is not None:
            raise HTTPException(422, "服务外包请填写完成时间指标")
    elif data.get("completion_time_metric") is not None:
        raise HTTPException(422, "仅服务外包可设置完成时间指标")
