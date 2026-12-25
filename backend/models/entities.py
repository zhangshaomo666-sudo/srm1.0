"""SRM tables with no ORM deletion cascade or dependency on the CRM store."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, Enum as SAEnum,
    ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.ext.mutable import MutableList
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base
from backend.models.enums import (
    ClientSource, FollowupMethod, FollowupResult, Grade, ItemStatus,
    Role, SourceChannel, Stage, SupplierType,
)


def utc_now() -> datetime:
    """Store UTC without a timezone suffix because SQLite uses naive timestamps."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def enum_type(enum_class: type[Enum], name: str) -> SAEnum:
    return SAEnum(
        enum_class, name=name, native_enum=False, create_constraint=True,
        validate_strings=True, values_callable=lambda values: [value.value for value in values],
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    job_title: Mapped[str] = mapped_column(String(100))
    role: Mapped[Role] = mapped_column(enum_type(Role, "user_role"), index=True)
    department_id: Mapped[str] = mapped_column(String(50), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        CheckConstraint("lead_time_days IS NULL OR lead_time_days > 0", name="ck_supplier_lead_time"),
        CheckConstraint("estimated_annual_amount IS NULL OR estimated_annual_amount >= 0", name="ck_supplier_amount"),
        CheckConstraint(
            "need_support = 0 OR (support_detail IS NOT NULL AND length(trim(support_detail)) > 0)",
            name="ck_supplier_support_detail",
        ),
        Index("ix_supplier_support", "need_support", "support_assignee_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    supplier_name: Mapped[str] = mapped_column(String(200), index=True)
    supplier_type: Mapped[SupplierType] = mapped_column(enum_type(SupplierType, "supplier_type"), index=True)
    sub_category: Mapped[str | None] = mapped_column(String(100))
    grade: Mapped[Grade] = mapped_column(enum_type(Grade, "supplier_grade"), index=True)
    stage: Mapped[Stage] = mapped_column(enum_type(Stage, "supplier_stage"), index=True)
    contact_name: Mapped[str] = mapped_column(String(100))
    contact_info: Mapped[str] = mapped_column(String(300), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    collaborator_ids: Mapped[list[int]] = mapped_column(MutableList.as_mutable(JSON), default=list)
    department_id: Mapped[str] = mapped_column(String(50), index=True)
    source_channel: Mapped[SourceChannel] = mapped_column(enum_type(SourceChannel, "supplier_source"))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    payment_terms: Mapped[str | None] = mapped_column(String(300))
    estimated_annual_amount: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    qualification_expire_at: Mapped[date | None] = mapped_column(Date, index=True)
    need_support: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    support_detail: Mapped[str | None] = mapped_column(Text)
    support_assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    last_followup_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_followup_at: Mapped[date | None] = mapped_column(Date, index=True)
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

    owner: Mapped[User] = relationship(foreign_keys=[owner_id])
    support_assignee: Mapped[User | None] = relationship(foreign_keys=[support_assignee_id])
    items: Mapped[list[SupplierItem]] = relationship(back_populates="supplier")
    followups: Mapped[list[SupplierFollowup]] = relationship(
        back_populates="supplier", order_by="desc(SupplierFollowup.followup_date)",
    )


class SupplierItem(Base):
    __tablename__ = "supplier_items"
    __table_args__ = (
        UniqueConstraint("supplier_id", "sku_code", name="uq_supplier_item_sku"),
        CheckConstraint("available_stock >= 0", name="ck_item_stock"),
        CheckConstraint("moq > 0", name="ck_item_moq"),
        CheckConstraint("lead_time_days IS NULL OR lead_time_days > 0", name="ck_item_lead_time"),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="ck_item_cost"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    sku_code: Mapped[str] = mapped_column(String(60), index=True)
    item_name: Mapped[str] = mapped_column(String(200), index=True)
    spec: Mapped[str | None] = mapped_column(String(300))
    available_stock: Mapped[int] = mapped_column(Integer, default=0)
    moq: Mapped[int] = mapped_column(Integer, default=1)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    completion_time_metric: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[ItemStatus] = mapped_column(enum_type(ItemStatus, "item_status"), default=ItemStatus.NORMAL)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

    supplier: Mapped[Supplier] = relationship(back_populates="items")


class SupplierAttachment(Base):
    __tablename__ = "supplier_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    storage_name: Mapped[str] = mapped_column(String(40), unique=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer)
    content_type: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(30))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    client_source: Mapped[ClientSource] = mapped_column(enum_type(ClientSource, "attachment_client_source"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class SupplierFollowup(Base):
    __tablename__ = "supplier_followups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    followup_date: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    followup_method: Mapped[FollowupMethod] = mapped_column(enum_type(FollowupMethod, "followup_method"))
    content: Mapped[str] = mapped_column(Text)
    result: Mapped[FollowupResult] = mapped_column(enum_type(FollowupResult, "followup_result"))
    next_plan: Mapped[str | None] = mapped_column(String(500))
    next_followup_at: Mapped[date | None] = mapped_column(Date)
    stage_after: Mapped[Stage | None] = mapped_column(enum_type(Stage, "followup_stage"))
    seed_key: Mapped[str | None] = mapped_column(String(80), unique=True)

    supplier: Mapped[Supplier] = relationship(back_populates="followups")
    operator: Mapped[User] = relationship()


class DemoSwitchToken(Base):
    __tablename__ = "demo_switch_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    target_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    issued_by: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(String(300))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint("target_type IN ('supplier', 'supplier_item', 'followup', 'demo_switch_token')",
                        name="ck_audit_target_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    client_source: Mapped[ClientSource] = mapped_column(enum_type(ClientSource, "audit_client_source"))
    action: Mapped[str] = mapped_column(String(60), index=True)
    target_type: Mapped[str] = mapped_column(String(30))
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    department_id: Mapped[str] = mapped_column(String(50), index=True)
    changes_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    switch_token_id: Mapped[int | None] = mapped_column(ForeignKey("demo_switch_tokens.id"), index=True)

    user: Mapped[User | None] = relationship()
