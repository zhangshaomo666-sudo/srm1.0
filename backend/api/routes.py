from dataclasses import replace
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import func, select
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from backend.api.dependencies import ActorDep, SessionDep
from backend.core.clock import business_day_utc_bounds, business_today
from backend.core.product import installed_product
from backend.core.rbac import Actor, allows, department_limited, require, require_edit
from backend.models import AuditLog, User
from backend.schemas import (
    AssignmentChange, FollowupCreate, ItemCreate, ItemUpdate, StageChange,
    SubCategoryMigrate, SubCategoryStatusChange, SupplierCreate, SupplierUpdate,
)
from backend.services import suppliers as service
from backend.services import attachments
from backend.services.audit import audit_data
from backend.services.exports import export_csv, export_inventory_csv
from backend.services.serialization import columns, supplier_data

router = APIRouter(prefix="/api")
Page = Annotated[int, Query(ge=1, le=1000000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
EntityId = Annotated[int, Query(ge=1, le=9223372036854775807)]
PathId = Annotated[int, Path(ge=1, le=9223372036854775807)]
Multi = Annotated[list[str] | None, Query()]
FILTER_DICTIONARIES = {"supplier_type": "category", "qualification_status": "qualification_status",
                       "item_status": "item_status", "grade": "grade"}
FILTER_FIELDS = (*FILTER_DICTIONARIES, "stage", "owner_id", "sub_category")
FILTER_STRINGS = TypeAdapter(list[Annotated[str, StringConstraints(min_length=1, max_length=100)]])
FILTER_IDS = TypeAdapter(list[EntityId])


def product_actor(actor: ActorDep, session: SessionDep):
    connection = session.connection()
    # Read the template and business data in the same SQLite transaction.
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")
    product = installed_product(session)
    return replace(actor, product=product)


ProductActor = Annotated[Actor, Depends(product_actor)]


@router.get("/meta/config")
def meta_config(response: Response, actor: ProductActor):
    response.headers["Cache-Control"] = "no-store"
    return actor.product.public()


@router.get("/meta/schema")
def meta_schema(response: Response, actor: ProductActor):
    response.headers["Cache-Control"] = "no-store"
    schema = actor.product.public(compact=True)
    schema["role_policy"] = actor.policy.model_dump(mode="json")
    # Capability metadata must never advertise a configurable AI freeze/delete bypass.
    schema["filter_fields"] = [*FILTER_FIELDS, "pool", "keyword"]
    return schema


def supplier_filters(
    actor: ProductActor, keyword: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    supplier_type: Multi = None, sub_category: Multi = None, stage: Multi = None,
    qualification_status: Multi = None, item_status: Multi = None, owner_id: Multi = None,
    grade: Multi = None, pool: Annotated[str | None, Query(max_length=100)] = None,
    need_support: bool | None = None, overdue: bool | None = None,
    low_stock: bool | None = None,
):
    filters = dict(locals())
    filters.pop("actor")
    product = actor.product
    if pool is not None and not any(item.code == pool for item in product.pools):
        raise HTTPException(422, "无效的供应商板块")
    for field in FILTER_FIELDS:
        raw = filters[field]
        if raw is not None:
            parts = list(dict.fromkeys(part.strip() for value in raw for part in value.split(",")))
            limit = 100 if product.rules.allow_multi_select_filters else 1
            if len(parts) > limit or not all(parts):
                raise HTTPException(422, f"无效的筛选条件：{field}")
            try:
                filters[field] = (FILTER_IDS if field == "owner_id" else FILTER_STRINGS).validate_python(parts)
            except ValidationError:
                raise HTTPException(422, f"无效的筛选条件：{field}") from None
            if field in FILTER_DICTIONARIES:
                dictionary = FILTER_DICTIONARIES[field]
                allowed = {item.code for item in product.entries(dictionary, include_disabled=True)}
            elif field == "stage":
                allowed = {stage.code for stage in product.stages}
            else:
                continue
            if set(parts) - allowed:
                raise HTTPException(422, f"无效的筛选条件：{field}")
    return filters


Filters = Annotated[dict, Depends(supplier_filters)]


def write_permission(permission):
    def authorize(actor: ProductActor):
        require(actor, permission)
    return Depends(authorize)


def authorize_stage(actor: ProductActor):
    if not (allows(actor, "edit") or allows(actor, "freeze_web")):
        require(actor, "edit")


def authorize_assignment(actor: ProductActor):
    require(actor, "assign_web")
    if actor.client_source != "web":
        raise HTTPException(403, "仅网页端可分派供应商")


@router.get("/users")
def users(session: SessionDep, actor: ProductActor):
    current = actor.user
    statement = select(User).where(User.is_active.is_(True))
    if actor.policy.directory_scope == "self":
        statement = statement.where(User.id == current.id)
    else:
        roles = [policy.code for policy in actor.product.role_policies if "internal_directory" in policy.permissions]
        statement = statement.where(User.role.in_(roles))
        if actor.policy.directory_scope == "department" or department_limited(actor):
            statement = statement.where(User.department_id == current.department_id)
    return [columns(user) for user in session.scalars(statement.order_by(User.id))]


@router.get("/suppliers")
def suppliers(session: SessionDep, actor: ProductActor, filters: Filters, page: Page = 1, page_size: PageSize = 20):
    return service.list_suppliers(session, actor, filters, page, page_size)


@router.get("/suppliers/sub-category-options")
def sub_category_options(response: Response, session: SessionDep, actor: ProductActor):
    response.headers["Cache-Control"] = "no-store"
    return service.sub_category_options(session, actor)


@router.get("/admin/sub-categories")
def admin_sub_categories(response: Response, session: SessionDep, actor: ProductActor):
    response.headers["Cache-Control"] = "no-store"
    return service.admin_sub_categories(session, actor)


@router.patch("/admin/sub-categories/{sub_code}/status")
def toggle_sub_category_status(
    sub_code: Annotated[str, Path(min_length=1, max_length=100)],
    payload: SubCategoryStatusChange,
    session: SessionDep,
    actor: ProductActor,
):
    return service.toggle_sub_category_status(session, actor, sub_code, payload)


@router.post("/admin/sub-categories/migrate")
def migrate_sub_category(payload: SubCategoryMigrate, session: SessionDep, actor: ProductActor):
    return service.migrate_sub_category(session, actor, payload)


@router.get("/suppliers/inventory")
def inventory(session: SessionDep, actor: ProductActor, filters: Filters,
              sku: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
              only_qualified: bool = False, page: Page = 1, page_size: PageSize = 20):
    return service.inventory(session, actor, filters, sku, only_qualified, page, page_size)


@router.get("/suppliers/inventory/export")
def inventory_export(session: SessionDep, actor: ProductActor, filters: Filters):
    return Response(export_inventory_csv(session, actor, filters), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="supplier-inventory.csv"'})


@router.get("/suppliers/summary")
def summary(session: SessionDep, actor: ProductActor, filters: Filters):
    return service.summary(session, actor, filters)


@router.get("/suppliers/alerts")
def alerts(session: SessionDep, actor: ProductActor, expire_days: Annotated[int | None, Query(ge=0, le=365)] = None):
    return service.alerts(session, actor, expire_days)


@router.get("/suppliers/duplicates")
def duplicates(session: SessionDep, actor: ProductActor,
               supplier_name: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
               contact_info: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
               exclude_id: EntityId | None = None):
    return service.duplicates(session, actor, supplier_name, contact_info, exclude_id)


@router.get("/suppliers/export")
def export(session: SessionDep, actor: ProductActor, filters: Filters):
    return Response(export_csv(session, actor, filters), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="suppliers.csv"'})


@router.get("/suppliers/{supplier_id}")
def supplier_detail(supplier_id: PathId, session: SessionDep, actor: ProductActor):
    return supplier_data(actor, service.get_supplier(session, actor, supplier_id), with_followups=True)


@router.post("/suppliers", status_code=201, dependencies=[write_permission("create")])
def create_supplier(payload: SupplierCreate, session: SessionDep, actor: ProductActor):
    return service.create_supplier(session, actor, payload)


@router.patch("/suppliers/{supplier_id}", dependencies=[write_permission("edit")])
def update_supplier(supplier_id: PathId, payload: SupplierUpdate, session: SessionDep, actor: ProductActor):
    return service.update_supplier(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/stage", dependencies=[Depends(authorize_stage)])
def change_stage(supplier_id: PathId, payload: StageChange, session: SessionDep, actor: ProductActor):
    return service.change_stage(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/assignment", dependencies=[Depends(authorize_assignment)])
def assignment(supplier_id: PathId, payload: AssignmentChange, session: SessionDep, actor: ProductActor):
    return service.assign_supplier(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/followups", status_code=201, dependencies=[write_permission("followup")])
def add_followup(supplier_id: PathId, payload: FollowupCreate, session: SessionDep, actor: ProductActor):
    return service.add_followup(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/items", status_code=201, dependencies=[write_permission("edit_items")])
def create_item(supplier_id: PathId, payload: ItemCreate, session: SessionDep, actor: ProductActor):
    return service.create_item(session, actor, supplier_id, payload)


@router.patch("/suppliers/{supplier_id}/items/{item_id}", dependencies=[write_permission("edit_items")])
def update_item(supplier_id: PathId, item_id: PathId, payload: ItemUpdate, session: SessionDep, actor: ProductActor):
    return service.update_item(session, actor, supplier_id, item_id, payload)


@router.get("/suppliers/{supplier_id}/attachments")
def supplier_attachments(supplier_id: PathId, session: SessionDep, actor: ProductActor):
    attachments.readable_supplier(session, actor, supplier_id)
    return {"items": attachments.list_attachments(session, supplier_id)}


@router.post("/suppliers/{supplier_id}/attachments", status_code=201, openapi_extra={
    "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["file"],
        "properties": {"file": {"type": "string", "format": "binary"},
                       "category": {"type": "string", "enum": sorted(attachments.CATEGORIES)}},
    }}}},
})
async def upload_attachment(supplier_id: PathId, request: Request, session: SessionDep, actor: ProductActor):
    require(actor, "upload_attachments")
    supplier = await run_in_threadpool(attachments.readable_supplier, session, actor, supplier_id)
    require_edit(actor, supplier, "upload_attachments")
    limit = attachments.max_file_bytes(actor) + 64 * 1024
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "附件上传须使用 multipart/form-data")

    async def bounded_stream():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                raise HTTPException(413, attachments.size_error(actor))
            yield chunk

    try:
        form = await MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=1, max_part_size=1024).parse()
    except MultiPartException as exc:
        raise HTTPException(422, "请上传一个附件及其分类") from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or set(form) - {"file", "category"}:
            raise HTTPException(422, "请上传一个附件及其分类")
        return await run_in_threadpool(
            attachments.save_attachment, session, actor, supplier, request.app.state.settings.uploads_dir,
            file, form.get("category", "其他"),
        )
    finally:
        await form.close()


@router.get("/suppliers/{supplier_id}/attachments/{attachment_id}/download")
def download_attachment(supplier_id: PathId, attachment_id: PathId, request: Request, session: SessionDep, actor: ProductActor):
    attachments.readable_supplier(session, actor, supplier_id)
    row, path = attachments.get_attachment(session, supplier_id, attachment_id, request.app.state.settings.uploads_dir)
    return FileResponse(path, filename=row.original_filename, media_type=row.content_type,
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/audit-logs")
def audit_logs(
    session: SessionDep, actor: ProductActor, page: Page = 1, page_size: PageSize = 20,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    action: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
    user_id: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
):
    require(actor, "audit_logs_read")
    if actor.client_source == "ai_skill":
        if actor.switch_token_id is None:
            raise HTTPException(403, "查询审计日志需要有效的 SRM 短时切换令牌")
    stmt = select(AuditLog)
    if department_limited(actor):
        stmt = stmt.where(AuditLog.department_id == actor.user.department_id)
    if days is not None:
        today = business_today()
        start_utc, end_utc = business_day_utc_bounds(today - timedelta(days=days - 1), today)
        stmt = stmt.where(AuditLog.created_at >= start_utc, AuditLog.created_at < end_utc)
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": audit_data(session, actor, rows), "total": total, "page": page, "page_size": page_size}
