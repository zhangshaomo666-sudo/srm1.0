from datetime import datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from backend.api.dependencies import ActorDep, SessionDep
from backend.core.rbac import EDITORS, LEADERS, MANAGERS, require_edit, require_role
from backend.models import AuditLog, Grade, Role, Stage, SupplierType, User
from backend.models.entities import utc_now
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


def supplier_filters(
    keyword: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    supplier_type: SupplierType | None = None, stage: Stage | None = None,
    grade: Grade | None = None, owner_id: EntityId | None = None,
    need_support: bool | None = None, overdue: bool | None = None,
    qualification_status: Literal["expired", "expiring", "valid", "missing"] | None = None,
    sub_category: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    low_stock: bool | None = None,
):
    return locals()


Filters = Annotated[dict, Depends(supplier_filters)]


def editor_actor(actor: ActorDep):
    require_role(actor, EDITORS)
    return actor


def stage_actor(actor: ActorDep):
    require_role(actor, EDITORS | LEADERS)
    return actor


def assignment_actor(actor: ActorDep):
    require_role(actor, MANAGERS)
    return actor


def followup_actor(actor: ActorDep):
    require_role(actor, EDITORS | LEADERS | {Role.PRESALES_SUPPORT})
    return actor


EditorDep = Annotated[object, Depends(editor_actor)]
StageDep = Annotated[object, Depends(stage_actor)]
AssignmentDep = Annotated[object, Depends(assignment_actor)]
FollowupDep = Annotated[object, Depends(followup_actor)]


@router.get("/users")
def users(session: SessionDep, actor: ActorDep):
    current = actor.user
    statement = select(User).where(User.is_active.is_(True))
    if current.role == Role.DEPARTMENT_MANAGER:
        statement = statement.where(or_(User.department_id == current.department_id, User.role == Role.PRESALES_SUPPORT))
    elif current.role == Role.BUYER:
        statement = statement.where(or_(User.id == current.id, User.role == Role.PRESALES_SUPPORT))
    elif current.role not in LEADERS:
        statement = statement.where(User.id == current.id)
    return [columns(user) for user in session.scalars(statement.order_by(User.id))]


@router.get("/suppliers")
def suppliers(session: SessionDep, actor: ActorDep, filters: Filters, page: Page = 1, page_size: PageSize = 20):
    return service.list_suppliers(session, actor, filters, page, page_size)


@router.get("/suppliers/inventory")
def inventory(session: SessionDep, actor: ActorDep,
              sku: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
              keyword: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
              only_qualified: bool = False, page: Page = 1, page_size: PageSize = 20, low_stock: bool = False):
    return service.inventory(session, actor, sku, keyword, only_qualified, page, page_size, low_stock)


@router.get("/suppliers/inventory/export")
def inventory_export(session: SessionDep, actor: ActorDep,
                     keyword: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
                     low_stock: bool = False):
    return Response(export_inventory_csv(session, actor, keyword, low_stock), media_type="text/csv; charset=utf-8",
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
):
    audit_roles = {Role.COMPANY_LEADER, Role.DEPARTMENT_MANAGER, Role.SYSTEM_ADMIN}
    if actor.client_source == "ai_skill":
        require_role(actor, audit_roles)
        if actor.switch_token_id is None:
            raise HTTPException(403, "查询审计日志需要有效的 SRM 短时切换令牌")
    else:
        require_role(actor, audit_roles | LEADERS)
    stmt = select(AuditLog)
    if actor.user.role == Role.DEPARTMENT_MANAGER:
        departments = [actor.user.department_id]
        if actor.user.department_id == "procurement":
            # Retain the historical department snapshot when the demo teams merge.
            departments.append("procurement_other")
        stmt = stmt.where(AuditLog.department_id.in_(departments))
    if days is not None:
        today = datetime.combine(utc_now().date(), time.min)
        stmt = stmt.where(AuditLog.created_at >= today - timedelta(days=days - 1),
                          AuditLog.created_at < today + timedelta(days=1))
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"items": [columns(row) for row in rows], "total": total, "page": page, "page_size": page_size}
