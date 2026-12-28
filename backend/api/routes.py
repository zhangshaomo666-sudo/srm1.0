from datetime import datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import func, select
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from backend.api.dependencies import ActorDep, SessionDep
from backend.core.rbac import AUDIT_ROLES, EDITORS, FOLLOWUP_ROLES, MANAGERS, require_edit, require_role
from backend.models import AuditLog, Grade, ItemStatus, Role, SupplierType, Stage, User
from backend.models.entities import utc_now
from backend.models.enums import QualificationStatus, SUPPLIER_POOLS
from backend.schemas import AssignmentChange, FollowupCreate, ItemCreate, ItemUpdate, StageChange, SupplierCreate, SupplierUpdate
from backend.services import suppliers as service
from backend.services import attachments
from backend.services.exports import export_csv, export_inventory_csv
from backend.services.serialization import columns, supplier_data

router = APIRouter(prefix="/api")
Page = Annotated[int, Query(ge=1, le=1000000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
EntityId = Annotated[int, Query(ge=1, le=9223372036854775807)]
PathId = Annotated[int, Path(ge=1, le=9223372036854775807)]
Multi = Annotated[list[str] | None, Query()]
FILTER_TYPES = {
    "supplier_type": SupplierType, "stage": Stage, "qualification_status": QualificationStatus,
    "item_status": ItemStatus, "owner_id": EntityId, "grade": Grade,
    "sub_category": Annotated[str, StringConstraints(min_length=1, max_length=100)],
}
FILTER_ADAPTERS = {key: TypeAdapter(list[value]) for key, value in FILTER_TYPES.items()}


def supplier_filters(
    keyword: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    supplier_type: Multi = None, sub_category: Multi = None, stage: Multi = None,
    qualification_status: Multi = None, item_status: Multi = None, owner_id: Multi = None,
    grade: Multi = None, pool: Literal["admission", "qualified", "risk"] | None = None,
    need_support: bool | None = None, overdue: bool | None = None,
    low_stock: bool | None = None,
):
    filters = locals()
    for field, adapter in FILTER_ADAPTERS.items():
        raw = filters[field]
        if raw is not None:
            parts = list(dict.fromkeys(part.strip() for value in raw for part in value.split(",")))
            if len(parts) > 100 or not all(parts):
                raise HTTPException(422, f"无效的筛选条件：{field}")
            try:
                filters[field] = adapter.validate_python(parts)
            except ValidationError:
                raise HTTPException(422, f"无效的筛选条件：{field}") from None
    return filters


Filters = Annotated[dict, Depends(supplier_filters)]


def editor_actor(actor: ActorDep):
    require_role(actor, EDITORS)
    return actor


def stage_actor(actor: ActorDep):
    require_role(actor, EDITORS)
    return actor


def assignment_actor(actor: ActorDep):
    require_role(actor, MANAGERS)
    if actor.client_source != "web":
        raise HTTPException(403, "仅网页端可分派供应商")
    return actor


def followup_actor(actor: ActorDep):
    require_role(actor, FOLLOWUP_ROLES)
    return actor


EditorDep = Annotated[object, Depends(editor_actor)]
StageDep = Annotated[object, Depends(stage_actor)]
AssignmentDep = Annotated[object, Depends(assignment_actor)]
FollowupDep = Annotated[object, Depends(followup_actor)]


@router.get("/users")
def users(session: SessionDep, actor: ActorDep):
    current = actor.user
    statement = select(User).where(User.is_active.is_(True))
    if current.role in {Role.SALESPERSON, Role.MARKETING}:
        statement = statement.where(User.id == current.id)
    else:
        statement = statement.where(User.role.in_(EDITORS | {Role.SYSTEM_ADMIN}))
    return [columns(user) for user in session.scalars(statement.order_by(User.id))]


@router.get("/suppliers")
def suppliers(session: SessionDep, actor: ActorDep, filters: Filters, page: Page = 1, page_size: PageSize = 20):
    return service.list_suppliers(session, actor, filters, page, page_size)


@router.get("/suppliers/inventory")
def inventory(session: SessionDep, actor: ActorDep, filters: Filters,
              sku: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
              only_qualified: bool = False, page: Page = 1, page_size: PageSize = 20):
    return service.inventory(session, actor, filters, sku, only_qualified, page, page_size)


@router.get("/suppliers/inventory/export")
def inventory_export(session: SessionDep, actor: ActorDep, filters: Filters):
    return Response(export_inventory_csv(session, actor, filters), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="supplier-inventory.csv"'})


@router.get("/suppliers/summary")
def summary(session: SessionDep, actor: ActorDep, filters: Filters):
    return service.summary(session, actor, filters)


@router.get("/suppliers/alerts")
def alerts(session: SessionDep, actor: ActorDep, expire_days: Annotated[int, Query(ge=0, le=365)] = 30):
    return service.alerts(session, actor, expire_days)


@router.get("/suppliers/duplicates")
def duplicates(session: SessionDep, actor: ActorDep,
               supplier_name: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
               contact_info: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
               exclude_id: EntityId | None = None):
    return service.duplicates(session, actor, supplier_name, contact_info, exclude_id)


@router.get("/suppliers/export")
def export(session: SessionDep, actor: ActorDep, filters: Filters):
    return Response(export_csv(session, actor, filters), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="suppliers.csv"'})


@router.get("/suppliers/{supplier_id}")
def supplier_detail(supplier_id: PathId, session: SessionDep, actor: ActorDep):
    return supplier_data(actor, service.get_supplier(session, actor, supplier_id), with_followups=True)


@router.post("/suppliers", status_code=201)
def create_supplier(payload: SupplierCreate, session: SessionDep, actor: EditorDep):
    return service.create_supplier(session, actor, payload)


@router.patch("/suppliers/{supplier_id}")
def update_supplier(supplier_id: PathId, payload: SupplierUpdate, session: SessionDep, actor: EditorDep):
    return service.update_supplier(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/stage")
def change_stage(supplier_id: PathId, payload: StageChange, session: SessionDep, actor: StageDep):
    return service.change_stage(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/assignment")
def assignment(supplier_id: PathId, payload: AssignmentChange, session: SessionDep, actor: AssignmentDep):
    return service.assign_supplier(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/followups", status_code=201)
def add_followup(supplier_id: PathId, payload: FollowupCreate, session: SessionDep, actor: FollowupDep):
    return service.add_followup(session, actor, supplier_id, payload)


@router.post("/suppliers/{supplier_id}/items", status_code=201)
def create_item(supplier_id: PathId, payload: ItemCreate, session: SessionDep, actor: EditorDep):
    return service.create_item(session, actor, supplier_id, payload)


@router.patch("/suppliers/{supplier_id}/items/{item_id}")
def update_item(supplier_id: PathId, item_id: PathId, payload: ItemUpdate, session: SessionDep, actor: EditorDep):
    return service.update_item(session, actor, supplier_id, item_id, payload)


@router.get("/suppliers/{supplier_id}/attachments")
def supplier_attachments(supplier_id: PathId, session: SessionDep, actor: ActorDep):
    attachments.readable_supplier(session, actor, supplier_id)
    return {"items": attachments.list_attachments(session, supplier_id)}


@router.post("/suppliers/{supplier_id}/attachments", status_code=201, openapi_extra={
    "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["file"],
        "properties": {"file": {"type": "string", "format": "binary"},
                       "category": {"type": "string", "enum": sorted(attachments.CATEGORIES)}},
    }}}},
})
async def upload_attachment(supplier_id: PathId, request: Request, session: SessionDep, actor: EditorDep):
    supplier = await run_in_threadpool(attachments.readable_supplier, session, actor, supplier_id)
    require_edit(actor, supplier)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "附件上传须使用 multipart/form-data")

    async def bounded_stream():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > attachments.MAX_REQUEST_BYTES:
                raise HTTPException(413, "单个附件不得超过 10 MB")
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
def download_attachment(supplier_id: PathId, attachment_id: PathId, request: Request, session: SessionDep, actor: ActorDep):
    attachments.readable_supplier(session, actor, supplier_id)
    row, path = attachments.get_attachment(session, supplier_id, attachment_id, request.app.state.settings.uploads_dir)
    return FileResponse(path, filename=row.original_filename, media_type=row.content_type,
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/audit-logs")
def audit_logs(
    session: SessionDep, actor: ActorDep, page: Page = 1, page_size: PageSize = 20,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    action: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
    user_id: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
):
    require_role(actor, AUDIT_ROLES)
    if actor.client_source == "ai_skill":
        if actor.switch_token_id is None:
            raise HTTPException(403, "查询审计日志需要有效的 SRM 短时切换令牌")
    stmt = select(AuditLog)
    if days is not None:
        today = datetime.combine(utc_now().date(), time.min)
        stmt = stmt.where(AuditLog.created_at >= today - timedelta(days=days - 1),
                          AuditLog.created_at < today + timedelta(days=1))
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"items": [columns(row) for row in rows], "total": total, "page": page, "page_size": page_size}
