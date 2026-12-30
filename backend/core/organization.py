"""Default seed accounts and the one-time migration of pre-v2 identities.

Runtime scope and permissions come from the installed product, not this roster.
"""

from sqlalchemy import select, update

from backend.models import Role, Supplier, User
from backend.models.enums import Department


PERSONNEL = (
    (2, "EMP002", "晟总", "总负责人", Role.COMPANY_LEADER, Department.PRESIDENT_OFFICE),
    (3, "EMP003", "郭总", "总负责人", Role.COMPANY_LEADER, Department.PRESIDENT_OFFICE),
    (4, "EMP004", "岑", "AI 专家", Role.AI_EXPERT, Department.MARKETING),
    (5, "EMP005", "庞", "AI 专家", Role.AI_EXPERT, Department.MARKETING),
    (6, "EMP006", "张", "AI 专家", Role.AI_EXPERT, Department.SALES),
    (11, "EMP011", "马", "AI 专家", Role.AI_EXPERT, Department.SALES),
    (10, "EMP010", "系统管理员", "AI 综合专家", Role.SYSTEM_ADMIN, Department.PRESIDENT_OFFICE),
)
SKILL_IDENTITY = (8, "EMP008", "AI 询货", "只读服务身份", Role.SALESPERSON, Department.SALES)
RETIRED_CODES = ("EMP001", "EMP007", "EMP009")


def migrate_personnel(connection):
    users = User.__table__
    suppliers = Supplier.__table__
    known = dict(connection.execute(select(users.c.employee_code, users.c.id)).all())
    if not {"EMP002", "EMP003", "EMP008"} <= known.keys():
        return
    for _, code, name, title, role, department in (*PERSONNEL, SKILL_IDENTITY):
        profile = dict(name=name, job_title=title, role=role, department_id=department.value)
        if code == "EMP011" and code not in known:
            connection.execute(users.insert().values(employee_code=code, is_active=True, **profile))
        elif code in known:
            identity = known[code]
            connection.execute(update(users).where(users.c.id == identity).values(**profile))
            connection.execute(update(suppliers).where(suppliers.c.owner_id == identity)
                               .values(department_id=department.value))
    connection.execute(update(users).where(users.c.employee_code.in_(RETIRED_CODES)).values(is_active=False))
