"""Strict product template schema and database-backed runtime metadata."""

from datetime import date
import json
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import JSON, delete, func, insert, literal, select
import yaml

from backend.models import Role
from backend.models.product import AppSetting, DictItem, RolePolicy, SrmPool, SrmStage

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEMPLATE = ROOT / "templates" / "ai_solution.yaml"
GROUPS = {"commercial", "contact", "internal_note", "attachments"}
PERMISSIONS = {
    "read_suppliers", "read_inventory", "read_summary", "read_alerts", "audit_logs_read", "export",
    "create", "edit", "edit_items", "followup", "collaborator_followup_web", "read_attachments",
    "upload_attachments", "freeze_web", "assign_web", "eligible_owner", "eligible_collaborator",
    "internal_directory",
}
FILE_TYPES = {
    ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
DICT_TYPES = (
    "department", "category", "sub_category", "qualification_status", "item_status",
    "grade", "source_channel", "followup_method", "followup_result",
)
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^,]+$")]


class TemplateModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Branding(TemplateModel):
    app_title: Text
    company_name: Text
    logo_path: str = Field(pattern=r"^/[a-zA-Z0-9/_-]+[.](png|svg|webp|jpg)$")
    entity_label: Text
    currency_symbol: Text

    @model_validator(mode="after")
    def local_asset(self):
        if self.logo_path.startswith("//"):
            raise ValueError("品牌图片必须为同源静态资源")
        return self


class Features(TemplateModel):
    enable_department_isolation: bool = False
    enable_qualification_tracking: bool = True
    enable_inventory_ledger: bool = True
    enable_attachments: bool = True
    enable_alert_overview_page: bool = False
    enable_export: bool = True


class Rules(TemplateModel):
    default_sort: Literal["recent_activity_desc", "created_at_desc"] = "recent_activity_desc"
    allow_multi_select_filters: bool = True
    qualification_expiring_days: int = Field(default=30, ge=0, le=365)
    attachment_max_mb: float = Field(default=10, gt=0, le=100, allow_inf_nan=False)
    attachment_allowed_exts: list[str] = Field(min_length=1, max_length=8)


class Redlines(TemplateModel):
    forbid_freeze_stage: Literal[True] = True
    forbid_physical_delete: Literal[True] = True
    require_switch_token: Literal[True] = True


class Pool(TemplateModel):
    code: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,59}$")]
    name: Text
    sort_order: int
    stage_codes: list[Code] = Field(min_length=1)


class StageDefinition(TemplateModel):
    code: Code
    name: Text
    sort_order: int
    is_default: bool = False
    is_qualified: bool = False
    is_risk: bool = False
    is_frozen: bool = False


class CatalogLabels(TemplateModel):
    tab: Text
    entity: Text
    code: Text
    name: Text
    spec: Text
    stock: Text
    moq: Text
    timing: Text
    cost: Text


class DictAttributes(TemplateModel):
    timing: Literal["days", "metric"] | None = None
    allow_custom_subcategory: bool = False
    labels: CatalogLabels | None = None
    semantic: Literal["normal", "tight", "paused"] | None = None
    is_default: bool = False


class DictionaryEntry(TemplateModel):
    dict_type: Literal[*DICT_TYPES]
    code: Code
    name: Text
    parent_code: Code | None = None
    sort_order: int
    enabled: bool = True
    attributes: DictAttributes = Field(default_factory=DictAttributes)


class CustomField(TemplateModel):
    code: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    name: Text
    type: Literal["text", "integer", "number", "boolean", "date", "select"] = "text"
    field_group: Literal["public", "commercial", "contact", "internal_note", "attachments"] = "public"
    max_length: int = Field(default=200, ge=1, le=500)
    options: list[Text] = Field(default_factory=list, max_length=50)
    show_in_list: bool = False


class Policy(TemplateModel):
    code: Role
    name: Text
    row_scope: Literal["all", "department", "owner_or_collab", "shared_masked", "stage_gated"]
    visible_from_stages: list[Code] = Field(default_factory=list)
    own_field_policy: dict[str, bool] = Field(default_factory=dict)
    other_field_policy: dict[str, bool] = Field(default_factory=dict)
    permissions: list[str]
    write_scope: Literal["all", "owner", "none"] = "none"
    directory_scope: Literal["self", "all", "department"] = "self"


class Product(TemplateModel):
    template_code: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,59}$")]
    template_name: Text
    version: Annotated[str, StringConstraints(pattern=r"^[0-9]+(?:[.][0-9]+){0,2}$", max_length=30)]
    branding: Branding
    features: Features
    rules: Rules
    custom_fields: list[CustomField] = Field(max_length=32)
    ai_redlines: Redlines
    pools: list[Pool] = Field(min_length=1, max_length=20)
    stages: list[StageDefinition] = Field(min_length=1, max_length=50)
    dictionaries: list[DictionaryEntry] = Field(min_length=1, max_length=500)
    role_policies: list[Policy] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_references(self):
        unique = (
            [p.code for p in self.pools], [s.code for s in self.stages], [p.code for p in self.role_policies],
            [(d.dict_type, d.code) for d in self.dictionaries], [f.code for f in self.custom_fields],
        )
        if any(len(values) != len(set(values)) for values in unique):
            raise ValueError("模板代码必须唯一")
        if set(unique[0]) & {"overview", "directory", "inventory", "audit", "alerts", "__proto__", "constructor", "prototype"}:
            raise ValueError("板块代码与系统入口冲突")
        stage_codes = set(unique[1])
        assigned = [code for pool in self.pools for code in pool.stage_codes]
        if set(assigned) != stage_codes or len(assigned) != len(stage_codes):
            raise ValueError("每个阶段必须归属且仅归属一个板块")
        if any(s.is_frozen and (s.is_default or s.is_qualified) for s in self.stages):
            raise ValueError("冻结阶段不能是默认或合格阶段")
        if sum(s.is_default for s in self.stages) != 1 or not any(s.is_frozen for s in self.stages):
            raise ValueError("必须有唯一默认阶段且至少保留一个冻结语义阶段")
        categories = self.codes("category")
        for item in self.dictionaries:
            if item.dict_type == "sub_category" and item.parent_code not in categories:
                raise ValueError("二级分类必须关联启用的类别")
        if any(not self.codes(kind) for kind in DICT_TYPES if kind != "sub_category"):
            raise ValueError("缺少必需字典")
        for kind in ("grade", "item_status"):
            if sum(item.attributes.is_default for item in self.entries(kind)) != 1:
                raise ValueError(f"{kind} 必须定义唯一默认项")
        if self.codes("qualification_status") != {"valid", "expiring", "expired", "missing"}:
            raise ValueError("资质字典须使用有效、即将到期、过期、待完善语义代码")
        allowed = set(self.rules.attachment_allowed_exts)
        if not allowed <= FILE_TYPES.keys() or len(allowed) != len(self.rules.attachment_allowed_exts):
            raise ValueError("附件扩展名超出安全白名单或重复")
        if len(set(self.item_codes("normal"))) != 1 or not self.item_codes("tight") or not self.item_codes("paused"):
            raise ValueError("物料状态须包含正常、紧张与暂停语义")
        for policy in self.role_policies:
            if set(policy.permissions) - PERMISSIONS or (policy.own_field_policy.keys() | policy.other_field_policy.keys()) - GROUPS:
                raise ValueError("未知权限或字段分组")
            if set(policy.visible_from_stages) - stage_codes or (policy.row_scope == "stage_gated" and not policy.visible_from_stages):
                raise ValueError("角色可见阶段无效")
            if policy.code in {Role.SALESPERSON, Role.MARKETING} and (
                policy.write_scope != "none" or policy.directory_scope != "self"
                or set(policy.permissions) - {"read_suppliers", "read_inventory", "read_alerts"}
                or any(policy.own_field_policy.values()) or any(policy.other_field_policy.values())
            ):
                raise ValueError("只读兼容身份不得获取敏感字段或升权")
        if any(field.type == "select" and not field.options for field in self.custom_fields):
            raise ValueError("选择型自定义字段须提供选项")
        return self

    def entries(self, kind, *, include_disabled=False):
        return sorted((item for item in self.dictionaries if item.dict_type == kind and (item.enabled or include_disabled)),
                      key=lambda item: (item.sort_order, item.code))

    def codes(self, kind):
        return {item.code for item in self.entries(kind)}

    def item(self, kind, code):
        return next((item for item in self.dictionaries if item.dict_type == kind and item.code == code), None)

    def stage(self, code):
        return next((stage for stage in self.stages if stage.code == code), None)

    def stage_codes(self, flag):
        return [stage.code for stage in self.stages if getattr(stage, flag)]

    def item_codes(self, semantic):
        return [item.code for item in self.entries("item_status", include_disabled=True)
                if item.attributes.semantic == semantic]

    def default(self, kind):
        return next(item.code for item in self.entries(kind) if item.attributes.is_default)

    def uses_metric(self, category):
        item = self.item("category", category)
        return item is not None and item.attributes.timing == "metric"

    def policy(self, role):
        return next((policy for policy in self.role_policies if policy.code == role), None)

    def public(self, compact=False):
        result = self.model_dump(mode="json", exclude={"role_policies"} if compact else set())
        for group in ("pools", "stages", "dictionaries"):
            result[group].sort(key=lambda row: (row["sort_order"], row["code"]))
        return result


class UniqueYamlLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        if any(key.tag == "tag:yaml.org,2002:merge" for key, _ in node.value):
            raise ValueError("模板禁止 YAML 合并键")
        fields = super().construct_mapping(node, deep=deep)
        if len(fields) != len(node.value):
            raise ValueError("模板包含重复键")
        return fields


def unique_json(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("模板包含重复键")
    return result


def normalize_template_keys(data):
    """Translate file-only shorthand without changing the storage or API model."""
    if not isinstance(data, dict):
        return data

    for shorthand, legacy in (("dicts", "dictionaries"), ("roles", "role_policies")):
        if shorthand in data and legacy in data:
            raise ValueError(f"模板不能同时声明 {shorthand} 和 {legacy}，请仅保留一种写法")

    normalized = dict(data)
    if "roles" in normalized:
        normalized["role_policies"] = normalized.pop("roles")
    if "dicts" in normalized:
        groups = normalized.pop("dicts")
        if not isinstance(groups, dict):
            raise ValueError("dicts 必须按字典类型分组，每组为列表")

        entries = []
        for kind, items in groups.items():
            if kind not in DICT_TYPES:
                raise ValueError(f"dicts 包含未知字典类型：{kind}")
            if not isinstance(items, list):
                raise ValueError(f"dicts.{kind} 必须为字典项列表")
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError(f"dicts.{kind} 的每个字典项必须为对象")
                if "dict_type" in item and item["dict_type"] != kind:
                    raise ValueError(f"dicts.{kind} 中的 dict_type 必须与分组一致")
                entries.append({**item, "dict_type": kind})
        normalized["dictionaries"] = entries
    return normalized


def read_template(path=DEFAULT_TEMPLATE):
    path = Path(path)
    if path.suffix.lower() not in {".yaml", ".yml", ".json"} or path.stat().st_size > 256 * 1024:
        raise ValueError("请提供 256 KB 以内的 YAML 或 JSON 模板")
    content = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(content, object_pairs_hook=unique_json)
    else:
        if any(isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken)) for token in yaml.scan(content)):
            raise ValueError("模板禁止 YAML 锚点和别名")
        data = yaml.load(content, Loader=UniqueYamlLoader)
    return Product.model_validate(normalize_template_keys(data))


TABLES = {"pools": SrmPool.__table__, "stages": SrmStage.__table__, "dictionaries": DictItem.__table__,
          "role_policies": RolePolicy.__table__}
SETTINGS = AppSetting.__table__


def installed_product(executor):
    # One SQLite statement gives a consistent snapshot while another process applies a template.
    collections = []
    for key, table in TABLES.items():
        fields = [part for column in table.c for part in (
            literal(column.name), func.json(column) if isinstance(column.type, JSON) else column,
        )]
        collections.append(select(func.json_group_array(func.json_object(*fields))).select_from(table).scalar_subquery().label(key))
    row = executor.execute(select(*SETTINGS.c, *collections).where(SETTINGS.c.id == 1)).mappings().first()
    if row is None:
        return None
    data = {key: (json.loads(value) if key in TABLES else value) for key, value in row.items() if key != "id"}
    return Product.model_validate(data)


def store_product(connection, product):
    data = product.model_dump(mode="json")
    for key, table in TABLES.items():
        connection.execute(delete(table))
        if rows := data.pop(key):
            connection.execute(insert(table), rows)
    connection.execute(delete(SETTINGS))
    connection.execute(insert(SETTINGS).values(id=1, **data))


def validate_custom_value(field, value):
    if field.type == "text":
        if isinstance(value, str) and 1 <= len(value.strip()) <= field.max_length:
            return value.strip()
    elif field.type == "select":
        if value in field.options:
            return value
    elif field.type == "boolean":
        if type(value) is bool:
            return value
    elif field.type == "integer":
        if type(value) is int and abs(value) <= 2**53 - 1:
            return value
    elif field.type == "number":
        if type(value) in (int, float) and abs(value) <= 2**53 - 1 and math.isfinite(value):
            return value
    elif isinstance(value, str) and len(value) == 10:
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise ValueError(f"自定义字段格式无效：{field.name}")
