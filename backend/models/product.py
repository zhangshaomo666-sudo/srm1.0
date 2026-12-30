"""Persist the installed product template independently of business data."""

from sqlalchemy import JSON, Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


class AppSetting(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_code: Mapped[str] = mapped_column(String(60))
    template_name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(30))
    branding: Mapped[dict] = mapped_column(JSON)
    features: Mapped[dict] = mapped_column(JSON)
    rules: Mapped[dict] = mapped_column(JSON)
    custom_fields: Mapped[list] = mapped_column(JSON)
    ai_redlines: Mapped[dict] = mapped_column(JSON)


class SrmPool(Base):
    __tablename__ = "srm_pools"

    code: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(Integer)
    stage_codes: Mapped[list] = mapped_column(JSON)


class SrmStage(Base):
    __tablename__ = "srm_stages"

    code: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(Integer)
    is_default: Mapped[bool] = mapped_column(Boolean)
    is_qualified: Mapped[bool] = mapped_column(Boolean)
    is_risk: Mapped[bool] = mapped_column(Boolean)
    is_frozen: Mapped[bool] = mapped_column(Boolean)


class DictItem(Base):
    __tablename__ = "srm_dict_items"

    dict_type: Mapped[str] = mapped_column(String(40), primary_key=True)
    code: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    parent_code: Mapped[str | None] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean)
    attributes: Mapped[dict] = mapped_column(JSON)


class RolePolicy(Base):
    __tablename__ = "role_policies"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    row_scope: Mapped[str] = mapped_column(String(30))
    visible_from_stages: Mapped[list] = mapped_column(JSON)
    own_field_policy: Mapped[dict] = mapped_column(JSON)
    other_field_policy: Mapped[dict] = mapped_column(JSON)
    permissions: Mapped[list] = mapped_column(JSON)
    write_scope: Mapped[str] = mapped_column(String(20))
    directory_scope: Mapped[str] = mapped_column(String(20))
