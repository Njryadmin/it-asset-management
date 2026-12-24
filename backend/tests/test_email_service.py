"""E-mail service + notification endpoints, exercised with fakes only.

No database and no real SMTP server: `FakeSession` stands in for the async
session and `FakeSMTP` replaces ``smtplib.SMTP`` so the real delivery code path
is exercised without touching the network.
"""
from __future__ import annotations

import asyncio
import re
import smtplib
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.api.v1.endpoints import notifications
from app.core.config import settings
from app.models.models import Asset, AssetStatus, User
from app.models.notification import EmailOutbox, NotificationSetting
from app.schemas.notifications import (
    DigestRequest,
    NotificationSettingsUpdate,
    EmailTestRequest,
)
from app.services import background, email_service as es

NOW = datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc)
ALL_EVENTS = {key: True for key in es.EVENT_TEMPLATE_KEYS}


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #
class _Scalars:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


class _Result:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return _Scalars(self._rows)

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _Nested:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeSession:
    """Scripted stand-in for AsyncSession (results pop in call order)."""

    def __init__(self, *, setting=None, scalar_results=None, execute_results=None):
        self.setting = setting
        self.scalar_results = list(scalar_results or [])
        self.execute_results = list(execute_results or [])
        self.added = []
        self.flushed = 0
        self.commits = 0
        self.scalar_calls = []
        self.execute_calls = []
        self.get_calls = []

    async def get(self, model, ident):
        self.get_calls.append((model, ident))
        if model is NotificationSetting and ident == 1:
            return self.setting
        return None

    async def scalar(self, stmt, params=None):
        self.scalar_calls.append(stmt)
        return self.scalar_results.pop(0) if self.scalar_results else None

    async def execute(self, stmt, *args, **kwargs):
        self.execute_calls.append(stmt)
        return _Result(self.execute_results.pop(0) if self.execute_results else [])

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        self.flushed += 1

    async def commit(self):
        self.commits += 1

    def begin_nested(self):
        return _Nested(self)


class ConflictSession(FakeSession):
    """Flush inside the savepoint raises, like a unique-index race."""

    async def flush(self):
        self.flushed += 1
        raise IntegrityError("INSERT INTO email_outbox", {}, Exception("duplicate key"))


class FakeSMTP:
    instances: list["FakeSMTP"] = []
    fail_with: Exception | None = None

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.started_tls = False
        self.login_args = None
        self.messages = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, user, password):
        self.login_args = (user, password)

    def send_message(self, message):
        if FakeSMTP.fail_with is not None:
            raise FakeSMTP.fail_with
        self.messages.append(message)


@pytest.fixture(autouse=True)
def _reset_fakes():
    FakeSMTP.instances.clear()
    FakeSMTP.fail_with = None
    yield
    FakeSMTP.instances.clear()
    FakeSMTP.fail_with = None


def make_setting(**overrides) -> NotificationSetting:
    setting = NotificationSetting(
        id=1,
        enabled=True,
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="mailer@example.com",
        smtp_from="no-reply@example.com",
        smtp_from_name="IT 资产",
        use_tls=True,
        events=dict(ALL_EVENTS),
    )
    for key, value in overrides.items():
        setattr(setting, key, value)
    return setting


def make_outbox(**overrides) -> EmailOutbox:
    row = EmailOutbox(
        template_key=overrides.get("template_key", "test"),
        to_addr=overrides.get("to_addr", "owner@example.com"),
        subject=overrides.get("subject", "测试主题"),
        body_text=overrides.get("body_text", "测试正文"),
        status=overrides.get("status", "queued"),
        attempts=overrides.get("attempts", 0),
    )
    row.id = overrides.get("id", 1)
    return row


# --------------------------------------------------------------------------- #
# Templates
# --------------------------------------------------------------------------- #
def test_event_template_keys_match_the_seeded_events():
    from app.services.init_db import DEFAULT_NOTIFICATION_EVENTS

    assert set(es.EVENT_TEMPLATE_KEYS) == set(DEFAULT_NOTIFICATION_EVENTS)
    assert set(es.TEMPLATE_KEYS) == set(DEFAULT_NOTIFICATION_EVENTS) | {"test"}
    assert list(es.EVENT_TEMPLATE_KEYS) == list(DEFAULT_NOTIFICATION_EVENTS)
    assert "test" not in es.EVENT_TEMPLATE_KEYS


def test_every_template_has_subject_body_label_and_variables():
    for key in es.TEMPLATE_KEYS:
        template = es.TEMPLATES[key]
        assert template["subject"].strip()
        assert template["body"].strip()
        listed = set(es.template_variables(key))
        used = set(re.findall(r"\{(\w+)\}", template["subject"] + template["body"]))
        assert listed == used
    for key in es.EVENT_TEMPLATE_KEYS:
        assert es.EVENT_LABELS[key].strip()


def test_render_substitutes_values_and_keeps_braces_in_values_literal():
    subject, body = es.render(
        "warranty_expiring",
        {
            "assetName": "MacBook {pro}",
            "assetCode": "IT-0001",
            "daysRemaining": 3,
            "expireDate": "2026-12-28",
            "ownerName": "张三",
            "departmentName": "技术部",
            "systemName": "IT 资产管理系统",
        },
    )
    assert subject == "【保修到期提醒】MacBook {pro}（IT-0001）剩余 3 天"
    assert "MacBook {pro}" in body
    assert "2026-12-28" in body
    assert "技术部" in body


def test_render_missing_variables_become_empty():
    subject, body = es.render("maintenance_due", {"assetName": "打印机"})
    assert "打印机" in subject
    assert "{daysRemaining}" not in body
    assert "剩余天数： 天" in body


def test_render_truncates_a_too_long_subject():
    subject, _ = es.render("test", {"systemName": "x" * 400})
    assert len(subject) <= 300


def test_render_unknown_template_raises():
    with pytest.raises(ValueError):
        es.render("does_not_exist", {})
    with pytest.raises(ValueError):
        es.template_variables("does_not_exist")


# --------------------------------------------------------------------------- #
# enqueue
# --------------------------------------------------------------------------- #
async def test_enqueue_adds_a_queued_row_without_committing():
    session = FakeSession(setting=make_setting())
    row = await es.enqueue(
        session,
        template_key="warranty_expiring",
        to_addr="  owner@example.com  ",
        context={"assetName": "ThinkPad X1", "assetCode": "IT-9", "daysRemaining": 5},
        biz_type="asset",
        biz_id=7,
        dedup_key="warranty_expiring:7:tag:2026-12-25",
    )
    assert row is not None and row in session.added
    assert row.status == "queued"
    assert row.attempts == 0
    assert row.to_addr == "owner@example.com"
    assert row.subject == "【保修到期提醒】ThinkPad X1（IT-9）剩余 5 天"
    assert row.biz_type == "asset" and row.biz_id == 7
    assert row.dedup_key == "warranty_expiring:7:tag:2026-12-25"
    assert session.flushed >= 1
    assert session.commits == 0


async def test_enqueue_skips_a_disabled_event():
    session = FakeSession(setting=make_setting(events={"warranty_expiring": False}))
    row = await es.enqueue(session, template_key="warranty_expiring", to_addr="a@example.com")
    assert row is None
    assert session.added == []


async def test_enqueue_force_bypasses_the_event_switch():
    session = FakeSession(setting=make_setting(events={"daily_digest": False}))
    row = await es.enqueue(
        session, template_key="daily_digest", to_addr="a@example.com", force=True
    )
    assert row is not None and row.template_key == "daily_digest"


async def test_enqueue_treats_a_missing_setting_row_as_enabled():
    session = FakeSession(setting=None)
    row = await es.enqueue(session, template_key="approval_result", to_addr="a@example.com")
    assert row is not None
    assert session.get_calls == [(NotificationSetting, 1)]


async def test_enqueue_rejects_an_invalid_address():
    session = FakeSession(setting=make_setting())
    assert await es.enqueue(session, template_key="test", to_addr="not-an-email") is None
    assert await es.enqueue(session, template_key="test", to_addr="") is None
    assert session.added == []


async def test_enqueue_dedup_precheck_returns_none():
    session = FakeSession(setting=make_setting(), scalar_results=[42])
    row = await es.enqueue(
        session, template_key="test", to_addr="a@example.com", dedup_key="dup"
    )
    assert row is None
    assert session.added == []
    assert session.scalar_calls  # the pre-check ran


async def test_enqueue_swallows_a_unique_conflict():
    session = ConflictSession(setting=make_setting())
    row = await es.enqueue(
        session, template_key="test", to_addr="a@example.com", dedup_key="dup"
    )
    assert row is None


async def test_enqueue_unknown_template_raises():
    with pytest.raises(ValueError):
        await es.enqueue(FakeSession(), template_key="nope", to_addr="a@example.com")


def test_evaluate_event_defaults_to_enabled_when_key_is_absent():
    setting = make_setting(events={})
    assert es.evaluate_event(setting, "warranty_expiring") is True
    assert es.evaluate_event(setting, "test") is True
    assert es.evaluate_event(make_setting(events={"warranty_expiring": False}), "warranty_expiring") is False
    assert es.evaluate_event(None, "warranty_expiring") is True


# --------------------------------------------------------------------------- #
# Delivery
# --------------------------------------------------------------------------- #
def test_retry_delay_doubles_and_caps():
    assert es.retry_delay_seconds(1) == 60
    assert es.retry_delay_seconds(2) == 120
    assert es.retry_delay_seconds(3) == 240
    assert es.retry_delay_seconds(10) == 3600


async def test_deliver_one_marks_skipped_when_smtp_is_not_configured():
    row = make_outbox()
    outcome = await es.deliver_one(FakeSession(), row, make_setting(enabled=False), now=NOW)
    assert outcome == "skipped"
    assert row.status == "skipped"
    assert row.last_error == "SMTP 未配置"
    assert row.attempts == 0

    row2 = make_outbox(id=2)
    outcome2 = await es.deliver_one(
        FakeSession(), row2, make_setting(smtp_host=""), now=NOW
    )
    assert outcome2 == "skipped" and row2.status == "skipped"


async def test_deliver_one_sends_through_smtp_and_marks_sent(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "s3cret")
    row = make_outbox()
    outcome = await es.deliver_one(FakeSession(), row, make_setting(), now=NOW)
    assert outcome == "sent"
    assert row.status == "sent"
    assert row.sent_at == NOW
    assert row.last_error is None

    server = FakeSMTP.instances[-1]
    assert (server.host, server.port) == ("smtp.example.com", 587)
    assert server.started_tls is True
    assert server.login_args == ("mailer@example.com", "s3cret")
    message = server.messages[0]
    assert message["To"] == "owner@example.com"
    assert message["Subject"] == "测试主题"
    assert "no-reply@example.com" in message["From"]
    assert "测试正文" in message.get_content()


async def test_deliver_one_uses_smtp_ssl_on_port_465_and_skips_login_without_user(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP_SSL", FakeSMTP)
    setting = make_setting(smtp_port=465, smtp_user=None, use_tls=True)
    row = make_outbox()
    outcome = await es.deliver_one(FakeSession(), row, setting, now=NOW)
    assert outcome == "sent"
    server = FakeSMTP.instances[-1]
    assert server.port == 465
    assert server.started_tls is False
    assert server.login_args is None


async def test_deliver_one_retries_with_exponential_backoff(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(settings, "EMAIL_MAX_ATTEMPTS", 3)
    FakeSMTP.fail_with = smtplib.SMTPAuthenticationError(535, b"bad credentials")
    row = make_outbox()
    outcome = await es.deliver_one(FakeSession(), row, make_setting(), now=NOW)
    assert outcome == "retried"
    assert row.status == "queued"
    assert row.attempts == 1
    assert row.scheduled_at == NOW + timedelta(seconds=60)
    assert "SMTPAuthenticationError" in row.last_error


async def test_deliver_one_marks_failed_once_attempts_are_exhausted(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(settings, "EMAIL_MAX_ATTEMPTS", 3)
    FakeSMTP.fail_with = OSError("connection refused")
    row = make_outbox(attempts=2)
    outcome = await es.deliver_one(FakeSession(), row, make_setting(), now=NOW)
    assert outcome == "failed"
    assert row.status == "failed"
    assert row.attempts == 3
    assert "connection refused" in row.last_error


async def test_send_pending_sends_due_rows_and_commits(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    rows = [make_outbox(id=1, to_addr="a@example.com"), make_outbox(id=2, to_addr="b@example.com")]
    session = FakeSession(setting=make_setting(), execute_results=[rows])
    result = await es.send_pending(session, limit=10)
    assert result == {"sent": 2, "failed": 0, "skipped": 0, "retried": 0}
    assert [row.status for row in rows] == ["sent", "sent"]
    assert session.commits == 1
    assert len(FakeSMTP.instances) == 2


async def test_send_pending_counts_retries_on_smtp_failure(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(settings, "EMAIL_MAX_ATTEMPTS", 3)
    FakeSMTP.fail_with = OSError("smtp down")
    rows = [make_outbox(id=1), make_outbox(id=2)]
    session = FakeSession(setting=make_setting(), execute_results=[rows])
    result = await es.send_pending(session, limit=10)
    assert result == {"sent": 0, "failed": 0, "skipped": 0, "retried": 2}
    assert all(row.status == "queued" and row.attempts == 1 for row in rows)
    assert session.commits == 1


async def test_send_pending_marks_rows_skipped_when_smtp_is_disabled():
    monkeypatch_rows = [make_outbox(id=1), make_outbox(id=2)]
    session = FakeSession(
        setting=make_setting(enabled=False), execute_results=[monkeypatch_rows]
    )
    result = await es.send_pending(session, limit=5)
    assert result == {"sent": 0, "failed": 0, "skipped": 2, "retried": 0}
    assert all(row.status == "skipped" for row in monkeypatch_rows)
    assert all(row.last_error == "SMTP 未配置" for row in monkeypatch_rows)


async def test_send_pending_with_an_empty_queue_does_not_commit():
    session = FakeSession(setting=make_setting(), execute_results=[[]])
    result = await es.send_pending(session)
    assert result == {"sent": 0, "failed": 0, "skipped": 0, "retried": 0}
    assert session.commits == 0


# --------------------------------------------------------------------------- #
# Endpoints (called directly with fakes)
# --------------------------------------------------------------------------- #
def _actor() -> User:
    return User(id=5, username="admin", full_name="管理员")


async def test_get_settings_returns_events_as_an_array_and_hides_the_password():
    session = FakeSession(setting=make_setting(events={"daily_digest": False}))
    payload = await notifications.get_notification_settings(db=session, ctx=None)

    assert isinstance(payload["events"], list)
    by_key = {item["key"]: item for item in payload["events"]}
    assert list(by_key) == list(es.EVENT_TEMPLATE_KEYS)
    assert by_key["daily_digest"] == {
        "key": "daily_digest",
        "label": es.EVENT_LABELS["daily_digest"],
        "enabled": False,
        "channels": ["email"],
    }
    assert by_key["approval_pending"]["enabled"] is True
    assert payload["availableEvents"] == list(es.EVENT_TEMPLATE_KEYS)
    assert [item["key"] for item in payload["templates"]] == list(es.TEMPLATE_KEYS)
    assert "label" not in payload["templates"][0]

    # no secret ever leaves the API, only the boolean flag
    assert payload["passwordConfigured"] is False
    assert "password" not in {key.lower() for key in payload}
    assert payload["smtpHost"] == "smtp.example.com"
    assert payload["smtpPort"] == 587
    assert payload["smtpFrom"] == "no-reply@example.com"
    assert payload["useTls"] is True
    assert payload["enabled"] is True


async def test_get_settings_reports_password_configured_from_the_environment(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "from-env")
    session = FakeSession(setting=make_setting())
    payload = await notifications.get_notification_settings(db=session, ctx=None)
    assert payload["passwordConfigured"] is True
    assert "from-env" not in str(payload)


async def test_get_settings_without_a_setting_row_uses_safe_defaults():
    payload = await notifications.get_notification_settings(
        db=FakeSession(setting=None), ctx=None
    )
    assert payload["enabled"] is False
    assert payload["smtpPort"] == 587
    assert payload["useTls"] is True
    by_key = {item["key"]: item for item in payload["events"]}
    assert by_key["daily_digest"]["enabled"] is False
    assert by_key["approval_pending"]["enabled"] is True


async def test_update_settings_accepts_the_event_array_and_audits(monkeypatch):
    session = FakeSession(setting=make_setting(events={**ALL_EVENTS, "daily_digest": False}))
    data = NotificationSettingsUpdate.model_validate(
        {
            "enabled": True,
            "smtpHost": "  smtp.new.com  ",
            "smtpPort": 465,
            "useTls": False,
            "events": [
                {"key": "daily_digest", "enabled": True, "channels": ["email"]},
                {"key": "weekly_digest", "enabled": False},
            ],
        }
    )
    payload = await notifications.update_notification_settings(
        data, db=session, current_user=_actor(), ctx=None
    )
    by_key = {item["key"]: item for item in payload["events"]}
    assert by_key["daily_digest"]["enabled"] is True
    assert by_key["weekly_digest"]["enabled"] is False
    assert by_key["approval_pending"]["enabled"] is True  # untouched events survive
    assert payload["smtpHost"] == "smtp.new.com"
    assert payload["smtpPort"] == 465
    assert payload["useTls"] is False
    assert isinstance(payload["events"], list)

    entries = [obj for obj in session.added if type(obj).__name__ == "AuditLog"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.biz_type == "notification_settings"
    assert entry.biz_id == 1
    assert entry.action == "UPDATE"
    assert entry.actor_id == 5
    # events are stored as a list so the frontend interceptor cannot rewrite keys
    before_events = {item["key"]: item["enabled"] for item in entry.before_state["events"]}
    after_events = {item["key"]: item["enabled"] for item in entry.after_state["events"]}
    assert before_events["daily_digest"] is False
    assert after_events["daily_digest"] is True
    assert after_events["weekly_digest"] is False
    assert "password" not in str(entry.after_state).lower()
    assert session.commits == 1


async def test_update_settings_still_accepts_the_legacy_event_dict():
    session = FakeSession(setting=make_setting(events={**ALL_EVENTS, "daily_digest": False}))
    data = NotificationSettingsUpdate.model_validate({"events": {"daily_digest": True}})
    assert data.events == {"daily_digest": True}

    payload = await notifications.update_notification_settings(
        data, db=session, current_user=_actor(), ctx=None
    )
    by_key = {item["key"]: item for item in payload["events"]}
    assert by_key["daily_digest"]["enabled"] is True
    assert isinstance(payload["events"], list)


def test_event_without_the_email_channel_is_stored_as_disabled():
    data = NotificationSettingsUpdate.model_validate(
        {"events": [{"key": "daily_digest", "enabled": True, "channels": []}]}
    )
    assert data.events == {"daily_digest": False}


def test_settings_update_validates_the_sender_address():
    with pytest.raises(ValueError):
        NotificationSettingsUpdate.model_validate({"smtpFrom": "not-an-email"})


async def test_update_settings_rejects_unknown_events():
    session = FakeSession(setting=make_setting())
    data = NotificationSettingsUpdate.model_validate(
        {"events": [{"key": "not_a_real_event", "enabled": True}]}
    )
    with pytest.raises(HTTPException) as excinfo:
        await notifications.update_notification_settings(
            data, db=session, current_user=_actor(), ctx=None
        )
    assert excinfo.value.status_code == 422
    assert "未知的通知事件" in excinfo.value.detail
    assert session.commits == 0


async def test_send_test_email_reports_skipped_when_smtp_is_disabled():
    session = FakeSession(setting=make_setting(enabled=False))
    result = await notifications.send_test_email(
        EmailTestRequest.model_validate({"to": "me@example.com"}),
        db=session,
        current_user=_actor(),
        ctx=None,
    )
    assert result == {"queued": True, "sent": False, "error": "SMTP 未配置"}
    queued = session.added[0]
    assert isinstance(queued, EmailOutbox)
    assert queued.template_key == "test" and queued.status == "skipped"
    assert session.commits == 1


async def test_send_test_email_delivers_through_the_fake_smtp(monkeypatch):
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    session = FakeSession(setting=make_setting())
    result = await notifications.send_test_email(
        EmailTestRequest.model_validate({"to": "me@example.com"}),
        db=session,
        current_user=_actor(),
        ctx=None,
    )
    assert result == {"queued": True, "sent": True}
    queued = session.added[0]
    assert queued.status == "sent" and queued.sent_at is not None
    assert session.commits == 1
    assert FakeSMTP.instances[-1].messages[0]["To"] == "me@example.com"


async def test_list_outbox_rejects_an_unknown_status():
    with pytest.raises(HTTPException) as excinfo:
        await notifications.list_outbox(
            status_filter="bogus", page=1, page_size=20, db=FakeSession(), ctx=None
        )
    assert excinfo.value.status_code == 422
    assert "queued" in excinfo.value.detail


async def test_list_outbox_maps_rows_to_camel_case():
    row = make_outbox(subject="主题")
    row.status = "sent"
    row.last_error = None
    row.biz_type = "asset"
    row.biz_id = 3
    row.scheduled_at = NOW
    row.sent_at = NOW
    row.created_at = NOW
    session = FakeSession(scalar_results=[1], execute_results=[[row]])
    payload = await notifications.list_outbox(
        status_filter="sent", page=1, page_size=20, db=session, ctx=None
    )
    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["templateKey"] == "test"
    assert item["toAddr"] == "owner@example.com"
    assert item["status"] == "sent"
    assert item["attempts"] == 0
    assert item["bizType"] == "asset" and item["bizId"] == 3
    assert item["sentAt"] == NOW.isoformat()
    assert item["scheduledAt"] == NOW.isoformat()
    assert item["createdAt"] == NOW.isoformat()
    assert set(item) == {
        "id", "templateKey", "toAddr", "subject", "bizType", "bizId",
        "status", "attempts", "lastError", "scheduledAt", "sentAt", "createdAt",
    }


async def test_list_templates_exposes_variables():
    payload = await notifications.list_templates(ctx=None)
    by_key = {item["key"]: item for item in payload["items"]}
    assert list(by_key) == list(es.TEMPLATE_KEYS)
    warranty = by_key["warranty_expiring"]
    assert warranty["subject"] == es.TEMPLATES["warranty_expiring"]["subject"]
    assert "assetName" in warranty["variables"]
    assert "daysRemaining" in warranty["variables"]


async def test_generate_digest_rejects_an_unknown_type():
    with pytest.raises(HTTPException) as excinfo:
        await notifications.generate_digest(
            DigestRequest.model_validate({"type": "monthly"}),
            db=FakeSession(),
            current_user=_actor(),
            ctx=None,
        )
    assert excinfo.value.status_code == 422
    assert "daily" in excinfo.value.detail


async def test_generate_digest_forces_and_skips_dedup(monkeypatch):
    calls = {}

    async def fake_daily(db, today=None, *, force=False, dedup=True):
        calls["daily"] = (force, dedup)
        return 2

    async def fake_weekly(db, today=None, *, force=False, dedup=True):
        calls["weekly"] = (force, dedup)
        return 1

    monkeypatch.setattr(background, "send_daily_digest", fake_daily)
    monkeypatch.setattr(background, "send_weekly_digest", fake_weekly)

    session = FakeSession()
    daily = await notifications.generate_digest(
        DigestRequest.model_validate({"type": "daily"}),
        db=session,
        current_user=_actor(),
        ctx=None,
    )
    weekly = await notifications.generate_digest(
        DigestRequest.model_validate({"type": "weekly"}),
        db=session,
        current_user=_actor(),
        ctx=None,
    )
    assert daily == {"queued": 2}
    assert weekly == {"queued": 1}
    assert calls == {"daily": (True, False), "weekly": (True, False)}
    assert session.commits == 2


# --------------------------------------------------------------------------- #
# Background tasks: dedup keys, schedule claims, task lifecycle
# --------------------------------------------------------------------------- #
class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}
        self.expires: dict[str, int | None] = {}
        self.set_calls: list[tuple[str, bool, int | None]] = []

    async def exists(self, key):
        return 1 if key in self.store else 0

    async def set(self, key, value, nx=False, ex=None):
        self.set_calls.append((key, nx, ex))
        if nx and key in self.store:
            return None
        self.store[key] = value
        self.expires[key] = ex
        return True

    async def delete(self, key):
        self.store.pop(key, None)
        self.expires.pop(key, None)
        return 1


def test_recipient_tag_is_short_and_case_insensitive():
    tag = background._recipient_tag("Owner@Example.com")
    assert len(tag) == 10
    assert tag == background._recipient_tag("  owner@example.com  ")


def test_dedup_key_carries_event_biz_recipient_and_period():
    tag = background._recipient_tag("owner@example.com")
    assert (
        background._dedup_key("warranty_expiring", 7, "owner@example.com", "2026-12-25")
        == f"warranty_expiring:7:{tag}:2026-12-25"
    )
    assert (
        background._dedup_key("daily_digest", None, "owner@example.com", "2026-12-25")
        == f"daily_digest:{tag}:2026-12-25"
    )
    long_address = ("a" * 60) + "@" + ("b" * 60) + ".example.com"
    key = background._dedup_key("stocktake_diff", 123456, long_address, "2026-12-25")
    assert len(key) < 200


def test_recipients_merge_without_duplicates_and_ignore_invalid_addresses():
    assert background._recipients(
        ["a@example.com", "b@example.com"],
        ["b@example.com", "c@example.com"],
        extra="  c@example.com ",
    ) == ["a@example.com", "b@example.com", "c@example.com"]
    assert background._recipients(["a@example.com"], extra="not-an-email") == ["a@example.com"]
    assert background._recipients(None, [], extra=None) == []


async def test_scan_warranty_expiring_queues_for_owner_and_admins():
    today = date(2026, 12, 25)
    asset = Asset(
        id=7,
        name="ThinkPad X1",
        asset_code="IT-0007",
        status=AssetStatus.IN_USE,
        warranty_expire_date=date(2026, 12, 28),
        assigned_to=2,
    )
    rows = [(asset, "owner@example.com", "张三", "zhangsan", "技术部")]
    session = FakeSession(
        setting=make_setting(),
        execute_results=[rows, ["admin@example.com", "owner@example.com"]],
    )
    queued = await background.scan_warranty_expiring(session, today)

    assert queued == 2  # the owner is already an admin: no duplicate
    added = [obj for obj in session.added if isinstance(obj, EmailOutbox)]
    assert {row.to_addr for row in added} == {"admin@example.com", "owner@example.com"}
    assert all(row.template_key == "warranty_expiring" and row.status == "queued" for row in added)
    assert all(row.biz_type == "asset" and row.biz_id == 7 for row in added)
    keys = {row.dedup_key for row in added}
    assert len(keys) == 2
    assert all(key.startswith("warranty_expiring:7:") and key.endswith(":2026-12-25") for key in keys)
    assert any("ThinkPad X1" in row.subject for row in added)
    assert any("剩余 3 天" in row.subject for row in added)


async def test_scan_warranty_expiring_without_matches_queues_nothing():
    session = FakeSession(setting=make_setting(), execute_results=[[]])
    queued = await background.scan_warranty_expiring(session, date(2026, 12, 25))
    assert queued == 0
    assert session.added == []
    assert len(session.execute_calls) == 1  # no admin lookup when there is nothing to send


class _FakeDb:
    def __init__(self):
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True


async def test_run_step_commits_on_success_and_isolates_failures(monkeypatch):
    created: list[_FakeDb] = []

    def factory():
        db = _FakeDb()
        created.append(db)
        return db

    monkeypatch.setattr(background, "AsyncSessionLocal", factory)

    async def ok_step(db, today):
        return 3

    async def bad_step(db, today):
        raise RuntimeError("table missing")

    assert await background._run_step("ok", ok_step, date(2026, 12, 25)) == 3
    assert created[-1].committed is True and created[-1].rolled_back is False

    assert await background._run_step("bad", bad_step, date(2026, 12, 25)) == 0
    assert created[-1].committed is False and created[-1].rolled_back is True


async def test_daily_jobs_only_run_at_the_configured_hour(monkeypatch):
    redis = FakeRedis()

    async def fake_redis():
        return redis

    calls = {"daily": 0, "weekly": 0}

    async def fake_daily(now):
        calls["daily"] += 1
        return {"warrantyExpiring": 2}

    async def fake_step(name, step, today):
        calls["weekly"] += 1
        return 1

    monkeypatch.setattr(background, "_redis_client", fake_redis)
    monkeypatch.setattr(background, "run_daily_jobs", fake_daily)
    monkeypatch.setattr(background, "_run_step", fake_step)
    monkeypatch.setattr(settings, "DAILY_DIGEST_HOUR", 8)
    monkeypatch.setattr(settings, "WEEKLY_DIGEST_WEEKDAY", 0)  # Monday

    monday = datetime(2026, 12, 21, 8, 5)  # 2026-12-21 is a Monday
    assert monday.weekday() == 0
    result = await background.run_scheduled_jobs(monday)
    assert result == {"warrantyExpiring": 2, "weeklyDigest": 1}
    assert calls == {"daily": 1, "weekly": 1}

    # second worker, same day: Redis markers stop the duplicate run
    assert await background.run_scheduled_jobs(monday) == {}
    assert calls == {"daily": 1, "weekly": 1}

    # Tuesday: the daily job runs again, the weekly digest does not
    tuesday = datetime(2026, 12, 22, 8, 5)
    assert tuesday.weekday() == 1
    assert await background.run_scheduled_jobs(tuesday) == {"warrantyExpiring": 2}
    assert calls == {"daily": 2, "weekly": 1}

    # outside the digest hour nothing runs
    assert await background.run_scheduled_jobs(datetime(2026, 12, 23, 10, 0)) == {}
    assert calls == {"daily": 2, "weekly": 1}

    # the lock uses SET NX EX and the "already ran" marker has a TTL
    assert any(nx and ex for _key, nx, ex in redis.set_calls)
    assert any("scheduler:daily:done:2026-12-21" == key for key in redis.store)
    assert all(key.startswith(("scheduler:", "scheduler:")) for key in redis.expires)


async def test_claim_once_skips_when_another_worker_holds_the_lock():
    redis = FakeRedis()
    redis.store["scheduler:daily:lock:2026-12-21"] = "1"

    claimed = await background._claim_once(
        redis,
        done_key="scheduler:daily:done:2026-12-21",
        lock_key="scheduler:daily:lock:2026-12-21",
        done_ttl=90_000,
    )
    assert claimed is False

    # a done marker from today's earlier run also blocks the job
    redis.store["scheduler:daily:done:2026-12-21"] = "1"
    done = await background._claim_once(
        redis,
        done_key="scheduler:daily:done:2026-12-21",
        lock_key="scheduler:daily:lock:2026-12-22",
        done_ttl=90_000,
    )
    assert done is False


async def test_schedule_fails_open_without_redis(monkeypatch):
    async def no_redis():
        return None

    calls = {"daily": 0}

    async def fake_daily(now):
        calls["daily"] += 1
        return {"warrantyExpiring": 1}

    monkeypatch.setattr(background, "_redis_client", no_redis)
    monkeypatch.setattr(background, "run_daily_jobs", fake_daily)
    monkeypatch.setattr(settings, "DAILY_DIGEST_HOUR", 8)
    monkeypatch.setattr(settings, "WEEKLY_DIGEST_WEEKDAY", 0)

    tuesday = datetime(2026, 12, 22, 8, 0)
    assert await background.run_scheduled_jobs(tuesday) == {"warrantyExpiring": 1}
    assert await background.run_scheduled_jobs(tuesday) == {"warrantyExpiring": 1}
    assert calls["daily"] == 2  # no Redis -> runs again; dedup_key keeps it idempotent

    # _mark_done / _release tolerate a missing client
    await background._mark_done(None, "k", 10)
    await background._release(None, "k")


async def test_redis_errors_are_swallowed(monkeypatch):
    class BrokenRedis:
        async def exists(self, key):
            raise OSError("redis down")

    assert await background._claim_once(
        BrokenRedis(), done_key="a", lock_key="b", done_ttl=10
    ) is True
    await background._mark_done(BrokenRedis(), "a", 10)
    await background._release(BrokenRedis(), "b")


async def test_start_and_stop_background_tasks(monkeypatch):
    async def sleeper():
        await asyncio.sleep(3600)

    monkeypatch.setattr(settings, "EMAIL_WORKER_ENABLED", True)
    monkeypatch.setattr(settings, "SCHEDULER_ENABLED", True)
    monkeypatch.setattr(background, "email_worker_loop", sleeper)
    monkeypatch.setattr(background, "scheduler_loop", sleeper)

    try:
        await background.start_background_tasks()
        assert len(background._TASKS) == 2
        assert all(not task.done() for task in background._TASKS)

        await background.start_background_tasks()  # idempotent
        assert len(background._TASKS) == 2
    finally:
        tasks = list(background._TASKS)
        await background.stop_background_tasks()

    assert background._TASKS == []
    assert all(task.cancelled() for task in tasks)
    # stopping twice is harmless
    await background.stop_background_tasks()


async def test_start_background_tasks_respects_the_feature_flags(monkeypatch):
    async def sleeper():
        await asyncio.sleep(3600)

    monkeypatch.setattr(settings, "EMAIL_WORKER_ENABLED", False)
    monkeypatch.setattr(settings, "SCHEDULER_ENABLED", False)
    monkeypatch.setattr(background, "email_worker_loop", sleeper)
    monkeypatch.setattr(background, "scheduler_loop", sleeper)

    try:
        await background.start_background_tasks()
        assert background._TASKS == []
    finally:
        await background.stop_background_tasks()
