"""Idempotent, fictional SRM fixtures with stable business codes.

Run ``python -m backend.seed_data`` from the repository root. Dates are relative
to today on the first insert; running again never rewrites user-edited rows.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import (
    AuditLog, ClientSource, FollowupMethod, FollowupResult, Grade, ItemStatus,
    Role, SourceChannel, Stage, Supplier, SupplierFollowup, SupplierItem,
    SupplierType, User,
)


DEMO_USERS = (
    (1, "EMP001", "陈董事长（演示）", "董事长", Role.DECISION_MAKER, "company"),
    (2, "EMP002", "林总经理（演示）", "总经理", Role.COMPANY_LEADER, "company"),
    (3, "EMP003", "周采购总监（演示）", "采购总监", Role.DEPARTMENT_MANAGER, "procurement"),
    (4, "EMP004", "采购员甲（演示）", "采购专员", Role.BUYER, "procurement"),
    (5, "EMP005", "采购员乙（演示）", "采购专员", Role.BUYER, "procurement_other"),
    (6, "EMP006", "质检支持（演示）", "质检工程师", Role.PRESALES_SUPPORT, "quality"),
    (7, "EMP007", "法务支持（演示）", "法务专员", Role.PRESALES_SUPPORT, "legal"),
    (8, "EMP008", "业务员（演示）", "一线业务员", Role.SALESPERSON, "sales"),
    (9, "EMP009", "市场专员（演示）", "市场专员", Role.MARKETING, "marketing"),
    (10, "EMP010", "系统管理员（演示）", "IT运维", Role.SYSTEM_ADMIN, "it"),
)

SKU_SPECS = (
    ("SKU-A100", "标准组件A", "铝合金外壳 V2"),
    ("SKU-B200", "标准包装B", "500ml/瓶"),
    ("SKU-C300", "标准辅料C", "通用规格 100件/箱"),
)


def seed_database(session: Session, *, base_date: date | None = None) -> None:
    """Add missing fixtures only; business edits and additional data survive."""
    today = base_date or date.today()
    now = datetime.combine(today, time(8, 0))
    for identity, code, name, title, role, department in DEMO_USERS:
        existing = session.scalar(select(User).where(User.employee_code == code))
        if existing is None:
            session.add(User(
                id=identity, employee_code=code, name=name, job_title=title,
                role=role, department_id=department, is_active=True,
            ))
    session.flush()

    categories = list(SupplierType)
    grades = list(Grade)
    stages = list(Stage)
    channels = list(SourceChannel)
    methods = list(FollowupMethod)
    expiration_offsets = [-10, 0, 10, 30, 31, 90]
    anchor_expirations = {1: 10, 2: -1, 3: 30, 4: 31, 5: 0}

    for number in range(1, 41):
        code = f"SUP-2026-{number:04d}"
        supplier = session.scalar(select(Supplier).where(Supplier.supplier_code == code))
        owner_id = 5 if number % 4 == 2 else 4
        department = "procurement_other" if owner_id == 5 else "procurement"
        supplier_type = categories[(number - 1) // 8]
        needs_support = number == 1 or number % 5 == 0
        stage = Stage.QUALIFIED if number == 1 or number % 4 == 0 else stages[(number - 1) % len(stages)]
        name = f"示例{supplier_type.value}供应商{number:02d}有限公司（脱敏）"
        if number == 1:
            name = "华东示例原料有限公司"
        elif number == 2:
            name = "华东示例原料有限责任公司"
        elif number == 39:
            name = "华东示例原料有限公司（历史查重样本）"
        next_date = today + timedelta(days=-1 if number == 1 else number % 11 - 5)
        expiry_offset = anchor_expirations.get(number, expiration_offsets[(number - 1) % len(expiration_offsets)])
        if supplier is None:
            supplier = Supplier(
                supplier_code=code, supplier_name=name, supplier_type=supplier_type,
                grade=grades[(number - 1) % len(grades)], stage=stage,
                contact_name=f"联系人{number:02d}（脱敏）/采购接口人",
                contact_info=f"138****{(2 if number == 39 else number):04d}; vendor{(2 if number == 39 else number):02d}@example.invalid",
                owner_id=owner_id, collaborator_ids=[4] if number == 2 else [],
                department_id=department, source_channel=channels[(number - 1) % len(channels)],
                lead_time_days=3 + number % 12,
                payment_terms=f"月结{30 if number % 2 else 60}天（虚构）",
                estimated_annual_amount=Decimal(number * 12).quantize(Decimal("0.01")),
                qualification_expire_at=today + timedelta(days=expiry_offset),
                need_support=needs_support,
                support_detail="请核验质量体系及合同模板（虚构支持事项）" if needs_support else None,
                support_assignee_id=(6 if number == 1 or number % 2 else 7) if needs_support else None,
                last_followup_at=now - timedelta(days=2 + number % 3),
                next_followup_at=next_date,
                remark=f"虚构示例{number:02d}：报价底线仅用于权限测试。",
                created_at=now - timedelta(days=90), updated_at=now,
            )
            session.add(supplier)
            session.flush()

        for position, (sku, item_name, spec) in enumerate(SKU_SPECS):
            item = session.scalar(select(SupplierItem).where(
                SupplierItem.supplier_id == supplier.id, SupplierItem.sku_code == sku,
            ))
            if item is not None:
                continue
            tight = (number + position) % 7 == 1
            paused = stage == Stage.FROZEN and position == 2
            session.add(SupplierItem(
                supplier_id=supplier.id, sku_code=sku, item_name=item_name,
                spec=spec, available_stock=0 if paused else (15 if tight else 200 + number * 25 + position * 10),
                moq=10 if position == 0 else 1,
                lead_time_days=None if position == 0 else 5 + position + number % 4,
                unit_cost=Decimal("12.50") + Decimal(number + position),
                status=ItemStatus.PAUSED if paused else (ItemStatus.TIGHT if tight else ItemStatus.NORMAL),
                updated_at=now - timedelta(hours=number % 24),
            ))

        for position, days_ago in enumerate([45, 25, 10, 2 + number % 3], 1):
            key = f"srm-fixture-{number:04d}-{position}"
            if session.scalar(select(SupplierFollowup.id).where(SupplierFollowup.seed_key == key)) is not None:
                continue
            latest = position == 4
            session.add(SupplierFollowup(
                supplier_id=supplier.id, operator_id=owner_id,
                followup_date=now - timedelta(days=days_ago),
                followup_method=methods[(number + position - 2) % len(methods)],
                content=f"虚构考察记录{number:02d}/{position}：核对资质、打样结论与参考库存。"
                        + ("已提交质量/法务评审支持。" if latest and needs_support else ""),
                result=FollowupResult.QUALIFIED if latest and stage == Stage.QUALIFIED else FollowupResult.NEGOTIATING,
                next_plan="按约定复核资质并确认交货排期（演示）",
                next_followup_at=next_date if latest else today - timedelta(days=days_ago - 3),
                stage_after=stage if latest else Stage.QUALIFICATION_REVIEW,
                seed_key=key,
            ))
    session.commit()


def main() -> None:
    from backend.core.config import get_settings
    from backend.core.database import create_db_engine, create_tables, make_session_factory

    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    create_tables(engine)
    with make_session_factory(engine)() as session:
        seed_database(session)
        counts = {
            model.__tablename__: session.scalar(select(func.count()).select_from(model))
            for model in (User, Supplier, SupplierItem, SupplierFollowup, AuditLog)
        }
        print("SRM fixtures ready:", counts)
    engine.dispose()


if __name__ == "__main__":
    main()
