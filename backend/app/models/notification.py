"""E-mail notification configuration and outbox.

Secrets (SMTP password) never live here: they come from the environment, so a
database dump cannot leak them and the settings API has nothing to redact.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func, text

from app.core.database import Base


class NotificationSetting(Base):
    """Singleton row (id = 1) holding non-secret SMTP configuration."""

    __tablename__ = "notification_settings"

    id = Column(Integer, primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    smtp_host = Column(String(200), nullable=True)
    smtp_port = Column(Integer, nullable=True, default=587, server_default=text("587"))
    smtp_user = Column(String(200), nullable=True)
    smtp_from = Column(String(200), nullable=True)
    smtp_from_name = Column(String(100), nullable=True)
    use_tls = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # event key -> bool, e.g. {"approval_pending": true, "weekly_digest": false}
    events = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=func.now())


class EmailOutbox(Base):
    """Queue and delivery log. `dedup_key` makes repeated scans idempotent."""

    __tablename__ = "email_outbox"
    # Declared as an explicit unique *index* so the model matches migration 0003
    # (a plain `unique=True` column would be a unique constraint and make
    # `alembic check` report a spurious difference).
    __table_args__ = (Index("ix_email_outbox_dedup_key", "dedup_key", unique=True),)

    id = Column(BigInteger, primary_key=True)
    dedup_key = Column(String(200), nullable=True)
    template_key = Column(String(60), nullable=False, index=True)
    to_addr = Column(String(200), nullable=False, index=True)
    subject = Column(String(300), nullable=False)
    body_text = Column(Text, nullable=False)
    body_html = Column(Text, nullable=True)
    biz_type = Column(String(50), nullable=True)
    biz_id = Column(Integer, nullable=True)
    status = Column(
        String(20), nullable=False, default="queued", server_default=text("'queued'"), index=True
    )  # queued | sent | failed | skipped
    attempts = Column(Integer, nullable=False, default=0, server_default=text("0"))
    last_error = Column(Text, nullable=True)
    scheduled_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    sent_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
