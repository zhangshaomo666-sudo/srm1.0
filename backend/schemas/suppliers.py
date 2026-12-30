"""Validated write contracts; scope and state transitions belong to services."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PositiveId = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
PositiveDays = Annotated[int, Field(strict=True, gt=0, le=36500)]
Stock = Annotated[int, Field(strict=True, ge=0, le=9223372036854775807)]
Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
SubCategory = Annotated[str, Field(min_length=1, max_length=100)]
Vocabulary = Annotated[str, Field(min_length=1, max_length=100)]
ExtraFields = Annotated[dict[str, Any], Field(max_length=32)]
CompletionMetric = Annotated[str, Field(max_length=200)]
Sku = Annotated[str, Field(min_length=5, max_length=60, pattern=r"^SKU-[A-Z0-9][A-Z0-9-]*$")]


class WriteModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SupplierCreate(WriteModel):
    supplier_code: Annotated[str, Field(pattern=r"^SUP-\d{4}-\d{4}$")] | None = None
    supplier_name: Name
    supplier_type: Vocabulary
    sub_category: SubCategory | None = None
    grade: Vocabulary | None = None
    stage: Vocabulary | None = None
    contact_name: Annotated[str, Field(min_length=1, max_length=100)]
    contact_info: Annotated[str, Field(min_length=1, max_length=200)]
    owner_id: PositiveId | None = None
    collaborator_ids: list[PositiveId] = Field(default_factory=list, max_length=100)
    source_channel: Vocabulary
    lead_time_days: PositiveDays | None = None
    payment_terms: Annotated[str, Field(max_length=300)] | None = None
    estimated_annual_amount: Money | None = None
    qualification_expire_at: date | None = None
    need_support: bool = Field(default=False, strict=True)
    support_detail: Annotated[str, Field(max_length=10000)] | None = None
    support_assignee_id: PositiveId | None = None
    next_followup_at: date | None = None
    remark: Annotated[str, Field(max_length=10000)] | None = None
    extra_fields: ExtraFields = Field(default_factory=dict)

    @field_validator("collaborator_ids")
    @classmethod
    def unique_collaborators(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("collaborator_ids 不得重复")
        return value

    @model_validator(mode="after")
    def require_support_detail(self) -> "SupplierCreate":
        if self.need_support and not self.support_detail:
            raise ValueError("需要支持时必须填写 support_detail")
        return self


class SupplierUpdate(WriteModel):
    supplier_name: Name | None = None
    supplier_type: Vocabulary | None = None
    sub_category: SubCategory | None = None
    grade: Vocabulary | None = None
    stage: Vocabulary | None = None
    contact_name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    contact_info: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    source_channel: Vocabulary | None = None
    lead_time_days: PositiveDays | None = None
    payment_terms: Annotated[str, Field(max_length=300)] | None = None
    estimated_annual_amount: Money | None = None
    qualification_expire_at: date | None = None
    need_support: Annotated[bool, Field(strict=True)] | None = None
    support_detail: Annotated[str, Field(max_length=10000)] | None = None
    support_assignee_id: PositiveId | None = None
    next_followup_at: date | None = None
    remark: Annotated[str, Field(max_length=10000)] | None = None
    extra_fields: ExtraFields = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def disallow_required_nulls(cls, data: Any) -> Any:
        required = {
            "supplier_name", "supplier_type", "grade", "stage", "contact_name",
            "contact_info", "source_channel", "need_support",
        }
        if isinstance(data, dict) and any(key in data and data[key] is None for key in required):
            raise ValueError("必填字段不可设为 null")
        return data


class StageChange(WriteModel):
    stage: Vocabulary


class SubCategoryStatusChange(WriteModel):
    enabled: Annotated[bool, Field(strict=True)]


class SubCategoryMigrate(WriteModel):
    parent_code: Vocabulary
    source_code: SubCategory
    target_code: SubCategory


class AssignmentChange(WriteModel):
    owner_id: PositiveId
    collaborator_ids: list[PositiveId] = Field(default_factory=list, max_length=100)

    @field_validator("collaborator_ids")
    @classmethod
    def unique_collaborators(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("collaborator_ids 不得重复")
        return value


class FollowupCreate(WriteModel):
    followup_date: datetime = Field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None))
    followup_method: Vocabulary
    content: Annotated[str, Field(min_length=1, max_length=20000)]
    result: Vocabulary
    next_plan: Annotated[str, Field(max_length=500)] | None = None
    next_followup_at: date | None = None
    stage_after: Vocabulary | None = None

    @field_validator("followup_date")
    @classmethod
    def utc_naive(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            return value.astimezone(UTC).replace(tzinfo=None)
        return value


class ItemCreate(WriteModel):
    sku_code: Sku
    item_name: Name
    spec: Annotated[str, Field(max_length=300)] | None = None
    available_stock: Stock = 0
    moq: PositiveId = 1
    lead_time_days: PositiveDays | None = None
    unit_cost: Money | None = None
    completion_time_metric: CompletionMetric | None = None
    status: Vocabulary | None = None


class ItemUpdate(WriteModel):
    sku_code: Sku | None = None
    item_name: Name | None = None
    spec: Annotated[str, Field(max_length=300)] | None = None
    available_stock: Stock | None = None
    moq: PositiveId | None = None
    lead_time_days: PositiveDays | None = None
    unit_cost: Money | None = None
    completion_time_metric: CompletionMetric | None = None
    status: Vocabulary | None = None

    @model_validator(mode="before")
    @classmethod
    def disallow_required_nulls(cls, data: Any) -> Any:
        required = {"sku_code", "item_name", "available_stock", "moq", "status"}
        if isinstance(data, dict) and any(key in data and data[key] is None for key in required):
            raise ValueError("必填字段不可设为 null")
        return data
