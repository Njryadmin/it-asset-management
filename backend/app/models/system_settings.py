from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Column, Integer, String, Text

from app.core.database import Base


class SystemSettings(Base):
    """Singleton row (id = 1). The constraint makes duplicate rows impossible."""

    __tablename__ = "system_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_system_settings_singleton"),)

    id = Column(Integer, primary_key=True)
    system_name = Column(String(200), default="IT资产管理系统")
    site_title = Column(String(200), default="IT资产管理系统")
    site_description = Column(Text, default="高效的IT资产管理系统")
    company_name = Column(String(200), default="")
    contact_email = Column(String(100), default="")
    contact_phone = Column(String(50), default="")
    asset_code_prefix = Column(String(50), default="ASSET")
    auto_backup = Column(Boolean, default=True)
    backup_retention_days = Column(Integer, default=30)
    logo_url = Column(Text, default="")
    favicon_url = Column(Text, default="")
    announcement = Column(Text, default="")
    announcement_enabled = Column(Boolean, default=False)
    version = Column(String(20), default="v3.0.0")
