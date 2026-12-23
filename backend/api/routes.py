from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy import func, select

from backend.api.dependencies import ActorDep, SessionDep
from backend.core.rbac import EDITORS, LEADERS, MANAGERS, require_role
from backend.models import AuditLog, Grade, Role, Stage, SupplierType, User
from backend.schemas import AssignmentChange, FollowupCreate, ItemCreate, ItemUpdate, StageChange, SupplierCreate, SupplierUpdate
from backend.services import suppliers as service
from backend.services.exports import export_csv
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
    return [columns(user) for user in session.scalars(select(User).where(User.is_active.is_(True)).order_by(User.id))]


@router.get("/suppliers")
def suppliers(session: SessionDep, actor: ActorDep, filters: Filters, page: Page = 1, page_size: PageSize = 20):
    return service.list_suppliers(session, actor, filters, page, page_size)


@router.get("/suppliers/inventory")
def inventory(session: SessionDep, actor: ActorDep,
              sku: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
              keyword: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
              only_qualified: bool = False, page: Page = 1, page_size: PageSize = 20):
    return service.inventory(session, actor, sku, keyword, only_qualified, page, page_size)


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


@router.get("/audit-logs")
def audit_logs(session: SessionDep, actor: ActorDep, page: Page = 1, page_size: PageSize = 20):
    require_role(actor, LEADERS | {Role.DEPARTMENT_MANAGER, Role.SYSTEM_ADMIN})
    stmt = select(AuditLog)
    if actor.user.role == Role.DEPARTMENT_MANAGER:
        stmt = stmt.where(AuditLog.department_id == actor.user.department_id)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"items": [columns(row) for row in rows], "total": total, "page": page, "page_size": page_size}
