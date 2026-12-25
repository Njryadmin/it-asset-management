"""Request schemas for the notification endpoints.

The wire format is camelCase. The frontend response interceptor rewrites
snake_case *keys* to camelCase, so nothing that identifies data may sit in a
dictionary key: events are a list of ``{"key", "label", "enabled", "channels"}``
objects. ``PUT`` accepts both that list and the legacy ``{"event_key": bool}``
map so an older client keeps working.
"""
from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

_ADDRESS_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
    )


class NotificationEventToggle(CamelModel):
    """One event row: the event code lives in a *value* (`key`), never a key."""

    key: str = Field(..., min_length=1, max_length=60)
    enabled: bool = True
    channels: list[str] | None = None


class NotificationSettingsUpdate(CamelModel):
    enabled: bool | None = None
    smtp_host: str | None = Field(default=None, max_length=200)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_user: str | None = Field(default=None, max_length=200)
    smtp_from: str | None = Field(default=None, max_length=200)
    smtp_from_name: str | None = Field(default=None, max_length=100)
    use_tls: bool | None = None
    events: list[NotificationEventToggle] | dict[str, bool] | None = None

    @field_validator("smtp_host", "smtp_user", "smtp_from_name")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("smtp_from")
    @classmethod
    def _validate_smtp_from(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if len(value) > 200 or not _ADDRESS_RE.match(value):
            raise ValueError("发件人邮箱格式不正确")
        return value

    @field_validator("events")
    @classmethod
    def _normalize_events(
        cls, value: list[NotificationEventToggle] | dict[str, bool] | None
    ) -> dict[str, bool] | None:
        """Collapse both accepted shapes into ``{event_key: enabled}``."""
        if value is None:
            return None
        if isinstance(value, dict):
            return {str(key): bool(flag) for key, flag in value.items()}
        normalized: dict[str, bool] = {}
        for item in value:
            enabled = bool(item.enabled)
            if item.channels is not None:
                # e-mail is the only implemented channel; an event that does not
                # list it cannot be delivered, so it counts as disabled.
                enabled = enabled and "email" in {c.strip().lower() for c in item.channels}
            normalized[item.key] = enabled
        return normalized


class EmailTestRequest(CamelModel):
    to: str = Field(..., min_length=3, max_length=200)

    @field_validator("to")
    @classmethod
    def _validate_to(cls, value: str) -> str:
        value = value.strip()
        if not _ADDRESS_RE.match(value):
            raise ValueError("收件邮箱格式不正确")
        return value


class DigestRequest(CamelModel):
    type: str = Field(..., min_length=1, max_length=20)
