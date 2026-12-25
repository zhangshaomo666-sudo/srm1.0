"""Idempotent, fictional SRM fixtures with stable business codes.

Run ``python -m backend.seed_data`` from the repository root. Dates are relative
to today on the first insert. Scheme B updates legacy assignments once and
fills missing service categories; ordinary replays preserve business edits.
"""

from argparse import ArgumentParser
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import (
    AuditLog, FollowupMethod, FollowupResult, Grade, ItemStatus,
    Role, SourceChannel, Stage, Supplier, SupplierFollowup, SupplierItem,
    SupplierType, User,
)


DEMO_USERS = (
    (2, "EMP002", "林总经理", "总经理", Role.COMPANY_LEADER, "company"),
    (3, "EMP003", "周采购总监", "采购总监", Role.DEPARTMENT_MANAGER, "procurement"),
    (4, "EMP004", "采购员甲", "采购专员", Role.BUYER, "procurement"),
    (5, "EMP005", "采购员乙", "采购专员", Role.BUYER, "procurement"),
    (6, "EMP006", "质检支持", "质检工程师", Role.PRESALES_SUPPORT, "quality"),
    (8, "EMP008", "一线业务员", "一线业务员", Role.SALESPERSON, "sales"),
    (10, "EMP010", "系统管理员", "IT运维", Role.SYSTEM_ADMIN, "it"),
)
RETIRED_CODES = ("EMP001", "EMP007", "EMP009")
SERVICE_SUB_CATEGORIES = ("法务外包", "财务外包", "IT外包", "人力资源外包", "咨询服务")
RECLASSIFIED = {
    33: SupplierType.OEM, 34: SupplierType.LOGISTICS, 35: SupplierType.CONSUMABLES,
    36: SupplierType.OEM, 37: SupplierType.CONSUMABLES, 38: SupplierType.RAW_MATERIAL,
    39: SupplierType.RAW_MATERIAL, 45: SupplierType.LOGISTICS,
}

SKU_SPECS = (
    ("SKU-A100", "标准组件A", "铝合金外壳 V2"),
    ("SKU-B200", "标准包装B", "500ml/瓶"),
    ("SKU-C300", "标准辅料C", "通用规格 100件/箱"),
)

ORIGINAL_SUPPLIER_COUNT = 40
SEED_SUPPLIER_COUNT = 150

CATEGORY_SKUS = {
    SupplierType.RAW_MATERIAL: (("SKU-R110", "冷轧钢板", "SPCC 1.2mm"),
                                ("SKU-R120", "铝合金型材", "6063-T5 40×40mm")),
    SupplierType.OEM: (("SKU-P210", "机加工支架", "CNC 阳极氧化"),
                       ("SKU-P220", "注塑护盖", "ABS 黑色")),
    SupplierType.LOGISTICS: (("SKU-L310", "周转托盘", "1200×1000mm"),
                             ("SKU-L320", "折叠周转箱", "600×400mm")),
    SupplierType.CONSUMABLES: (("SKU-C410", "防护泡棉", "EPE 5mm"),
                               ("SKU-C420", "密封胶带", "48mm×50m")),
    SupplierType.OUTSOURCING: (("SKU-S510", "巡检服务包", "单站点/次"),
                               ("SKU-S520", "设备维护包", "单台/次")),
}

COMPANY_REGIONS = (
    "临浦", "宁川", "江宁", "东澜", "云溪", "泾南", "清源", "松阳",
    "海陵", "越州", "南沄", "嘉泽", "锦川", "澄江", "北汀",
)
COMPANY_STEMS = ("澄岳", "岚序", "衡拓", "桐屿", "旭湾", "沅帆", "珩越", "岳序", "润峤", "砚川")
COMPANY_TRADES = {
    SupplierType.RAW_MATERIAL: "材料贸易",
    SupplierType.OEM: "精密制造",
    SupplierType.LOGISTICS: "物流仓储",
    SupplierType.CONSUMABLES: "工业辅料",
    SupplierType.OUTSOURCING: "运营服务",
}
ANCHOR_NAMES = {
    1: "华东恒瑞原料有限公司",
    2: "华东恒瑞原料有限责任公司",
    39: "华东恒瑞原料贸易有限公司",
    40: "宁浦启言运营服务有限公司",
}
CONTACT_SURNAMES = tuple("陈林周许赵孙李郑吴徐蒋何沈方梁")
CONTACT_GIVEN_NAMES = ("敏", "晓宁", "志远", "佳慧", "子峰", "文婷", "嘉诚", "晓峰", "雅琴", "明宇")
FOLLOWUP_NOTES = (
    "已确认供货范围，约定提交资质文件与产能说明。",
    "复核资质文件及供货条件，安排下一轮评审。",
    "核对近期交付记录与参考库存，确认交期更新。",
    "确认本周供货计划，约定下次核对交货排期。",
)


def fixture_owner(number):
    return (4, 5, 3)[(number - 1) % 3]


def fixture_collaborators(number):
    return {1: [5], 2: [4]}.get(number, [])


def fixture_name(number, supplier_type):
    group, region = divmod(number - 1, len(COMPANY_REGIONS))
    stem = (group + region) % len(COMPANY_STEMS)
    return ANCHOR_NAMES.get(number, f"{COMPANY_REGIONS[region]}{COMPANY_STEMS[stem]}{COMPANY_TRADES[supplier_type]}有限公司")


def initialize_people(session):
    users = {user.employee_code: user for user in session.scalars(select(User))}
    legacy = users.get("EMP005") is not None and users["EMP005"].department_id == "procurement_other"
    if legacy:
        users["EMP005"].department_id = "procurement"
    for identity, code, name, title, role, department in DEMO_USERS:
        user = users.get(code)
        if user is None:
            user = User(id=identity, employee_code=code, name=name, job_title=title,
                        role=role, department_id=department, is_active=True)
            session.add(user)
            users[code] = user
        elif user.name == f"{name}（演示）":
            user.name = name
    for code in RETIRED_CODES:
        if code in users:
            users[code].is_active = False
    session.flush()
    return users, legacy


def migrate_assignments(session, users, seeded_supplier_numbers):
    retired = {users[code].id for code in RETIRED_CODES if code in users}
    old_support = users.get("EMP007")
    for supplier in session.scalars(select(Supplier)):
        number = seeded_supplier_numbers.get(supplier.id)
        if number is not None:
            supplier.owner_id = fixture_owner(number)
            supplier.department_id = "procurement"
            supplier.collaborator_ids = fixture_collaborators(number)
            category = RECLASSIFIED.get(number)
            # Preserve custom classifications and names entered since v1.0.
            if (category and supplier.supplier_type == SupplierType.OUTSOURCING
                    and not (supplier.sub_category or "").strip()
                    and supplier.supplier_name == fixture_name(number, SupplierType.OUTSOURCING)):
                supplier.supplier_type = category
                supplier.supplier_name = fixture_name(number, category)
                if number == 45:
                    old_specs = CATEGORY_SKUS[SupplierType.OUTSOURCING]
                    replacements = {old[0]: (old[1:], new[1:]) for old, new in zip(old_specs, CATEGORY_SKUS[category])}
                    for item in supplier.items:
                        if item.sku_code in replacements:
                            previous, revised = replacements[item.sku_code]
                            if (item.item_name, item.spec) == previous:
                                item.item_name, item.spec = revised
        if supplier.owner_id in retired:
            supplier.owner_id = users["EMP003"].id
            supplier.department_id = "procurement"
        if supplier.department_id == "procurement_other" and supplier.owner_id == users["EMP005"].id:
            supplier.department_id = "procurement"
        if retired.intersection(supplier.collaborator_ids or []):
            supplier.collaborator_ids = [identity for identity in supplier.collaborator_ids if identity not in retired]
        if old_support and supplier.support_assignee_id == old_support.id:
            supplier.support_assignee_id = users["EMP006"].id


def backfill_service_categories(session):
    services = session.scalars(select(Supplier).where(
        Supplier.supplier_type == SupplierType.OUTSOURCING,
    ).order_by(Supplier.supplier_code))
    for index, supplier in enumerate(services):
        if not (supplier.sub_category or "").strip():
            supplier.sub_category = SERVICE_SUB_CATEGORIES[index % len(SERVICE_SUB_CATEGORIES)]


def seed_database(session: Session, *, base_date: date | None = None) -> None:
    """Apply Scheme B and add missing fixtures without recreating the database."""
    today = base_date or date.today()
    now = datetime.combine(today, time(8, 0))
    users, legacy = initialize_people(session)

    categories = list(SupplierType)
    grades = list(Grade)
    stages = list(Stage)
    channels = list(SourceChannel)
    methods = list(FollowupMethod)
    anchor_expirations = {1: 10, 2: -1, 3: 30, 4: 31, 5: 0}

    codes = [f"SUP-2026-{number:04d}" for number in range(1, SEED_SUPPLIER_COUNT + 1)]
    existing_suppliers = {row.supplier_code: row for row in session.scalars(
        select(Supplier).where(Supplier.supplier_code.in_(codes))
    )}
    existing_ids = [row.id for row in existing_suppliers.values()]
    existing_items = set(session.execute(select(SupplierItem.supplier_id, SupplierItem.sku_code).where(
        SupplierItem.supplier_id.in_(existing_ids),
    )))
    existing_followups = set(session.execute(select(SupplierFollowup.supplier_id, SupplierFollowup.seed_key).where(
        SupplierFollowup.supplier_id.in_(existing_ids), SupplierFollowup.seed_key.is_not(None),
    )))
    seeded_supplier_ids = {supplier_id for supplier_id, _ in existing_followups}
    if legacy:
        migrate_assignments(session, users, {row.id: number for number, code in enumerate(codes, 1)
                                            if (row := existing_suppliers.get(code)) and row.id in seeded_supplier_ids})
    stage_counts = Counter()
    for number, code in enumerate(codes, 1):
        supplier = existing_suppliers.get(code)
        owner_id = fixture_owner(number)
        needs_support = number == 1 or number % 5 == 0
        if number <= ORIGINAL_SUPPLIER_COUNT:
            supplier_type = categories[(number - 1) // 8]
            stage = Stage.QUALIFIED if number == 1 or number % 4 == 0 else stages[(number - 1) % len(stages)]
            sku_specs = SKU_SPECS
        else:
            supplier_type = categories[(number - ORIGINAL_SUPPLIER_COUNT - 1) % len(categories)]
            stage = min(stages, key=lambda value: stage_counts[value])
            sku_specs = (SKU_SPECS[0], *CATEGORY_SKUS[supplier_type])
        supplier_type = RECLASSIFIED.get(number, supplier_type)
        if number == 45:
            old_specs = CATEGORY_SKUS[SupplierType.OUTSOURCING]
            renamed_specs = tuple((old[0], new[1], new[2]) for old, new in zip(old_specs, CATEGORY_SKUS[supplier_type]))
            sku_specs = (SKU_SPECS[0], *renamed_specs)
        stage_counts[stage] += 1
        name_group, region_index = divmod(number - 1, len(COMPANY_REGIONS))
        stem_index = (name_group + region_index) % len(COMPANY_STEMS)
        name = fixture_name(number, supplier_type)
        if (supplier is not None and number > ORIGINAL_SUPPLIER_COUNT
                and supplier.id not in seeded_supplier_ids and supplier.supplier_name != name):
            # A supplier created before the fixture expansion may already use this code.
            continue
        followup_offset = 2 + number % 19
        if number % 5 == 1 and stage != Stage.FROZEN:
            followup_offset = -1 - number // 5 % 7
        next_date = today + timedelta(days=followup_offset)
        expiry_offset = 75 + number * 17 % 250
        if number % 6 == 0:
            expiry_offset = -3 if number % 24 == 0 else 5 + number % 19
        expiry_offset = anchor_expirations.get(number, expiry_offset)
        if supplier is None:
            supplier = Supplier(
                supplier_code=code, supplier_name=name, supplier_type=supplier_type,
                grade=grades[(number - 1) % len(grades)], stage=stage,
                contact_name=f"{CONTACT_SURNAMES[region_index]}{CONTACT_GIVEN_NAMES[stem_index]}",
                contact_info=f"138****{(2 if number == 39 else number):04d}; vendor{(2 if number == 39 else number):02d}@example.invalid",
                owner_id=owner_id, collaborator_ids=fixture_collaborators(number),
                department_id="procurement", source_channel=channels[(number - 1) % len(channels)],
                lead_time_days=None if supplier_type == SupplierType.OUTSOURCING else 3 + number % 12,
                payment_terms=f"月结{30 if number % 2 else 60}天",
                estimated_annual_amount=Decimal(number * 12).quantize(Decimal("0.01")),
                qualification_expire_at=today + timedelta(days=expiry_offset),
                need_support=needs_support,
                support_detail="请复核质量体系及合同条款" if needs_support else None,
                support_assignee_id=6 if needs_support else None,
                last_followup_at=now - timedelta(days=2 + number % 3),
                next_followup_at=next_date,
                remark="批量订单按季度复核报价及交期。",
                created_at=now - timedelta(days=90), updated_at=now,
            )
            session.add(supplier)
            session.flush()

        for position, (sku, item_name, spec) in enumerate(sku_specs):
            if (supplier.id, sku) in existing_items:
                continue
            tight = (number * len(sku_specs) + position) % 11 in (3, 9)
            paused = stage == Stage.FROZEN and position == 2
            stock = 200 + number * 25 + position * 10
            if paused:
                stock = 0
            elif tight:
                stock = 14 + (number + position) % 9
            session.add(SupplierItem(
                supplier_id=supplier.id, sku_code=sku, item_name=item_name,
                spec=spec, available_stock=stock,
                moq=10 if position == 0 else 1,
                lead_time_days=None if position == 0 or supplier_type == SupplierType.OUTSOURCING else 5 + position + number % 4,
                unit_cost=Decimal("12.50") + Decimal(number + position),
                status=ItemStatus.PAUSED if paused else (ItemStatus.TIGHT if tight else ItemStatus.NORMAL),
                updated_at=now - timedelta(hours=number % 24),
            ))

        for position, days_ago in enumerate([45, 25, 10, 2 + number % 3], 1):
            key = f"srm-fixture-{number:04d}-{position}"
            if (supplier.id, key) in existing_followups:
                continue
            latest = position == 4
            session.add(SupplierFollowup(
                supplier_id=supplier.id, operator_id=owner_id,
                followup_date=now - timedelta(days=days_ago),
                followup_method=methods[(number + position - 2) % len(methods)],
                content=FOLLOWUP_NOTES[position - 1] + ("已提交质量或法务评审。" if latest and needs_support else ""),
                result=FollowupResult.QUALIFIED if latest and stage == Stage.QUALIFIED else FollowupResult.NEGOTIATING,
                next_plan="按约定复核资质并确认交货排期",
                next_followup_at=next_date if latest else today - timedelta(days=days_ago - 3),
                stage_after=stage if latest else Stage.QUALIFICATION_REVIEW,
                seed_key=key,
            ))
    session.flush()
    backfill_service_categories(session)
    session.commit()


def main() -> None:
    from backend.core.config import get_settings
    from backend.core.database import create_db_engine, create_tables, make_session_factory

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, help="Use an explicit local SQLite file instead of deployment settings")
    args = parser.parse_args()
    database_url = f"sqlite:///{args.database.resolve().as_posix()}" if args.database else get_settings().database_url
    engine = create_db_engine(database_url)
    create_tables(engine)
    with make_session_factory(engine)() as session:
        seed_database(session)
        counts = {
            model.__tablename__: session.scalar(select(func.count()).select_from(model))
            for model in (User, Supplier, SupplierItem, SupplierFollowup, AuditLog)
        }
        counts["active_users"] = session.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True)))
        print("SRM fixtures ready:", counts)
    engine.dispose()


if __name__ == "__main__":
    main()
