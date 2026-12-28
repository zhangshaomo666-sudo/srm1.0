"""Independent SRM vocabulary; role values follow the CRM identity contract."""

from enum import Enum


class Role(str, Enum):
    DECISION_MAKER = "decision_maker"
    COMPANY_LEADER = "company_leader"
    DEPARTMENT_MANAGER = "department_manager"
    BUYER = "buyer"
    AI_EXPERT = "ai_expert"
    PRESALES_SUPPORT = "presales_support"
    SALESPERSON = "salesperson"
    MARKETING = "marketing"
    SYSTEM_ADMIN = "system_admin"


class SupplierType(str, Enum):
    RAW_MATERIAL = "原材料"
    OEM = "代工生产"
    LOGISTICS = "物流仓储"
    CONSUMABLES = "耗材辅料"
    OUTSOURCING = "服务外包"
    HARDWARE = "硬件设备"


class Department(str, Enum):
    PRESIDENT_OFFICE = "总裁办"
    MARKETING = "市场部"
    SALES = "销售部"


class Grade(str, Enum):
    CORE = "A级核心"
    REGULAR = "B级常规"
    ALTERNATIVE = "C级备选"
    PENDING = "待评估"


class Stage(str, Enum):
    QUALIFICATION_REVIEW = "资质初审"
    SAMPLE_TESTING = "打样评测"
    NEGOTIATION = "商务议价"
    QUALIFIED = "合格准入"
    RECTIFICATION = "观察整改"
    FROZEN = "冻结停用"


SUPPLIER_POOLS = {
    "admission": (Stage.QUALIFICATION_REVIEW, Stage.SAMPLE_TESTING, Stage.NEGOTIATION),
    "qualified": (Stage.QUALIFIED,),
    "risk": (Stage.RECTIFICATION, Stage.FROZEN),
}


class QualificationStatus(str, Enum):
    VALID = "valid"
    EXPIRING = "expiring"
    EXPIRED = "expired"
    MISSING = "missing"


class SourceChannel(str, Enum):
    EXHIBITION = "行业展会"
    SOURCING = "主动寻源"
    REFERRAL = "内部推荐"
    WEBSITE = "官网询盘"
    TENDER = "招标入库"
    OTHER = "其他"


class ItemStatus(str, Enum):
    NORMAL = "正常供货"
    TIGHT = "紧张预警"
    PAUSED = "暂停供货"


class FollowupMethod(str, Enum):
    FACTORY_VISIT = "验厂考察"
    SAMPLE_TEST = "样品评测"
    ONLINE_MEETING = "线上会议"
    BUSINESS_VISIT = "商务来访"
    PHONE = "电话"
    WECHAT = "微信"
    EMAIL = "邮件"


class FollowupResult(str, Enum):
    PASSED = "通过"
    NEGOTIATING = "持续洽谈"
    RECTIFICATION = "需整改"
    DOCUMENTS_PENDING = "待补资料"
    QUALIFIED = "准入合格"
    PAUSED = "暂停合作"
    REJECTED = "淘汰"


class ClientSource(str, Enum):
    WEB = "web"
    AI_SKILL = "ai_skill"
