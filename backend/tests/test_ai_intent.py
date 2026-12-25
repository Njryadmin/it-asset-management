"""Rule-based question parser + optional LLM layer (fake clients / mock transport)."""
from __future__ import annotations

import asyncio
import json
from datetime import date

import httpx
import pytest

from app.services.ai import intent, llm

TODAY = date(2026, 3, 15)


@pytest.mark.parametrize(
    "question,expected",
    [
        ("有哪些资产快过保了？", "warranty_expiring"),
        ("未来30天内需要维保的设备有哪些？", "maintenance_due"),
        ("闲置超过90天的资产有哪些？", "idle_assets"),
        ("各部门的资产数量和人均情况", "assets_by_department"),
        ("目前资产总值是多少？", "asset_value"),
        ("今年采购申请的金额汇总", "purchase_summary"),
        ("最近谁改过资产？", "recent_changes"),
        ("有哪些逾期未归还的资产？", "overdue_returns"),
        ("盘点差异有哪些？", "stocktake_diff"),
        ("有哪些待审批的报废申请？", "disposal_pending"),
        ("供应商采购额排名", "top_suppliers"),
        ("各状态资产数量分布", "count_by_status"),
        ("找一下资产编号为 ASSET-2026-000001 的设备", "search_assets"),
    ],
)
def test_rule_engine_maps_core_questions(question, expected):
    result = intent.parse_question(question, today=TODAY)
    assert result.intent == expected
    assert result.confidence > 0


def test_every_example_matches_its_declared_intent():
    assert 8 <= len(intent.EXAMPLES) <= 12
    for item in intent.EXAMPLES:
        parsed = intent.parse_question(item["question"], today=TODAY)
        assert parsed.intent == item["intent"], item


def test_unknown_question_has_no_params_and_low_confidence():
    parsed = intent.parse_question("你好，今天天气怎么样", today=TODAY)
    assert parsed.intent == intent.UNKNOWN_INTENT
    assert parsed.params == {}
    assert parsed.confidence == 0.0


def test_empty_question_is_unknown():
    assert intent.parse_question("   ", today=TODAY).intent == intent.UNKNOWN_INTENT


@pytest.mark.parametrize(
    "question,expected",
    [
        ("今天的采购金额", {"window": "today", "startDate": "2026-03-15", "endDate": "2026-03-15"}),
        ("本月的采购金额", {"window": "this_month", "startDate": "2026-03-01", "endDate": "2026-03-15"}),
        ("今年的采购申请金额", {"window": "this_year", "startDate": "2026-01-01", "endDate": "2026-03-15"}),
        ("本周采购金额", {"window": "this_week", "startDate": "2026-03-09", "endDate": "2026-03-15"}),
        ("近7天的操作记录", {"window": "last_7_days", "days": 7}),
        ("最近30天的采购金额", {"window": "last_30_days", "days": 30}),
        ("30天内过保的资产", {"window": "in_days", "days": 30}),
        ("近三个月的采购申请金额", {"window": "last_90_days", "days": 90}),
        ("近半年的采购金额", {"window": "last_180_days", "days": 180}),
    ],
)
def test_time_windows_are_parsed(question, expected):
    parsed = intent.parse_question(question, today=TODAY)
    assert parsed.intent != intent.UNKNOWN_INTENT
    for key, value in expected.items():
        assert parsed.params.get(key) == value, (question, parsed.params)


def test_department_and_category_from_vocabulary():
    vocabulary = {"departments": ["技术部", "财务部"], "categories": ["笔记本电脑", "服务器"]}
    parsed = intent.parse_question(
        "技术部闲置的笔记本电脑有哪些", today=TODAY, vocabulary=vocabulary
    )
    assert parsed.intent == "idle_assets"
    assert parsed.params["departmentName"] == "技术部"
    assert parsed.params["categoryName"] == "笔记本电脑"
    assert parsed.confidence >= 0.9


def test_department_question_without_generic_word():
    vocabulary = {"departments": ["技术部"], "categories": []}
    parsed = intent.parse_question("技术部有哪些资产", today=TODAY, vocabulary=vocabulary)
    assert parsed.intent == "assets_by_department"
    assert parsed.params["departmentName"] == "技术部"


def test_idle_threshold_and_default():
    parsed = intent.parse_question("闲置超过90天的资产有哪些", today=TODAY)
    assert parsed.intent == "idle_assets"
    assert parsed.params["idleDays"] == 90
    assert "status" not in parsed.params

    plain = intent.parse_question("现在有多少闲置资产", today=TODAY)
    assert plain.intent == "idle_assets"
    assert "idleDays" not in plain.params


def test_expired_only_flag_and_value_mode():
    expired = intent.parse_question("哪些资产已经过保了", today=TODAY)
    assert expired.intent == "warranty_expiring"
    assert expired.params.get("expiredOnly") is True

    net = intent.parse_question("资产的账面净值是多少", today=TODAY)
    assert net.intent == "asset_value"
    assert net.params.get("valueMode") == "net"

    gross = intent.parse_question("资产总值是多少", today=TODAY)
    assert gross.params.get("valueMode") == "gross"


def test_keyword_questions_prefer_search_assets():
    parsed = intent.parse_question("有多少台 ThinkPad 的资产", today=TODAY)
    assert parsed.intent == "search_assets"
    assert parsed.params["keyword"] == "ThinkPad"

    quoted = intent.parse_question("找一下「研发部测试机」这台设备", today=TODAY)
    assert quoted.intent == "search_assets"
    assert quoted.params["keyword"] == "研发部测试机"


def test_status_param_is_attached_and_validated():
    parsed = intent.parse_question("在用状态的资产数量分布", today=TODAY)
    assert parsed.intent == "count_by_status"
    assert parsed.params["status"] == "in_use"

    english = intent.parse_question("状态 idle 的资产有多少", today=TODAY)
    assert english.intent == "count_by_status"
    assert english.params["status"] == "idle"


def test_limit_is_parsed_for_supplier_ranking():
    parsed = intent.parse_question("供应商采购额排名前5", today=TODAY)
    assert parsed.intent == "top_suppliers"
    assert parsed.params["limit"] == 5


def test_every_intent_has_a_description():
    assert set(intent.INTENT_DESCRIPTIONS) == {
        "warranty_expiring", "maintenance_due", "idle_assets", "assets_by_department",
        "asset_value", "purchase_summary", "recent_changes", "overdue_returns",
        "stocktake_diff", "disposal_pending", "top_suppliers", "count_by_status",
        "search_assets",
    }


# --------------------------------------------------------------------------- #
# LLM endpoint resolution / config overrides
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "base_url,expected",
    [
        ("https://api.example.com", ("openai", "https://api.example.com/v1/chat/completions")),
        ("https://api.example.com/v1", ("openai", "https://api.example.com/v1/chat/completions")),
        (
            "https://api.example.com/v1/chat/completions",
            ("openai", "https://api.example.com/v1/chat/completions"),
        ),
        ("http://10.0.0.5:11434", ("ollama", "http://10.0.0.5:11434/api/chat")),
        ("http://10.0.0.5:11434/api", ("ollama", "http://10.0.0.5:11434/api/chat")),
        ("http://10.0.0.5:11434/api/chat", ("ollama", "http://10.0.0.5:11434/api/chat")),
        ("http://10.0.0.5:11434/v1", ("openai", "http://10.0.0.5:11434/v1/chat/completions")),
        ("", ("none", "")),
    ],
)
def test_resolve_endpoint(base_url, expected):
    assert llm.resolve_endpoint(base_url) == expected


def test_llm_ready_requires_base_url_and_model():
    assert llm.AIConfig(base_url="https://x", model="m").llm_ready is True
    assert llm.AIConfig(base_url="", model="m").llm_ready is False
    assert llm.AIConfig(base_url="https://x", model="").llm_ready is False
    assert llm.AIConfig(base_url="https://x", model="m", enabled=False).llm_ready is False


def test_apply_overrides_never_touches_the_api_key():
    base = llm.env_config()
    secret = base.api_key
    overridden = llm.apply_overrides(
        base,
        {
            "baseUrl": "https://llm.example.com/v1",
            "model": "qwen2.5",
            "enabled": False,
            "timeoutSeconds": 999,
            "maxRows": 0,
            "apiKey": "injected-secret",
            "unknown": "ignored",
        },
    )
    assert overridden.api_key == secret
    assert overridden.base_url == "https://llm.example.com/v1"
    assert overridden.model == "qwen2.5"
    assert overridden.enabled is False
    assert overridden.timeout_seconds == 120  # clamped
    assert overridden.max_rows == 1  # clamped
    assert overridden.llm_ready is False


def test_apply_overrides_ignores_non_http_base_urls():
    base = llm.env_config()
    result = llm.apply_overrides(base, {"baseUrl": "javascript:alert(1)"})
    assert result.base_url == base.base_url


def test_apply_overrides_tolerates_garbage():
    base = llm.env_config()
    assert llm.apply_overrides(base, None) == base
    assert llm.apply_overrides(base, {"timeoutSeconds": True, "maxRows": "abc"}) == base


def test_config_payload_never_echoes_the_api_key():
    from app.api.v1.endpoints.ai import _config_payload

    config = llm.AIConfig(
        base_url="https://llm.example.com", model="qwen", api_key="super-secret-value"
    )
    payload = _config_payload(config)
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "super-secret-value" not in serialized
    assert set(payload) == {
        "baseUrl", "model", "enabled", "ready", "timeoutSeconds", "maxRows",
        "hasApiKey", "provider",
    }
    assert isinstance(payload["hasApiKey"], bool)
    assert payload["provider"] == "openai"
    # enabled 是存储的开关值，ready 才表示「开关已开且 baseUrl + model 齐备」
    assert payload["enabled"] is True
    assert payload["ready"] is True


def test_config_payload_separates_stored_switch_from_readiness():
    from app.api.v1.endpoints.ai import _config_payload

    payload = _config_payload(llm.AIConfig(base_url="", model="", enabled=True))
    assert payload["enabled"] is True
    assert payload["ready"] is False
    assert payload["provider"] == "none"


# --------------------------------------------------------------------------- #
# LLM helpers with a fake client / mock transport (no real network)
# --------------------------------------------------------------------------- #
class _FakeLLM:
    def __init__(self, reply: str | None = None, exc: Exception | None = None) -> None:
        self.reply = reply
        self.exc = exc
        self.calls: list[tuple[str, str]] = []

    async def chat(self, system: str, user: str) -> str | None:
        self.calls.append((system, user))
        if self.exc is not None:
            raise self.exc
        return self.reply


def test_parse_json_payload_handles_fences_and_garbage():
    assert llm.parse_json_payload('```json\n{"intent": "idle_assets"}\n```') == {
        "intent": "idle_assets"
    }
    assert llm.parse_json_payload('前缀 {"a": 1} 后缀') == {"a": 1}
    assert llm.parse_json_payload("not json at all") is None
    assert llm.parse_json_payload("[1, 2, 3]") is None
    assert llm.parse_json_payload(None) is None


def test_map_intent_accepts_known_intent_and_caps_confidence():
    fake = _FakeLLM(
        reply='{"intent": "idle_assets", "params": {"idleDays": 90, "evil": "drop table"}, "confidence": 0.99}'
    )
    mapped = asyncio.run(
        llm.map_intent("哪些设备一直没人用", intents=intent.INTENT_DESCRIPTIONS, client=fake)
    )
    assert mapped == {"intent": "idle_assets", "params": {"idleDays": 90}, "confidence": 0.8}
    system, user = fake.calls[0]
    # Only the question text and the intent catalogue leave the process.
    assert "哪些设备一直没人用" in user
    assert "warranty_expiring" in user
    assert "SQL" in system


def test_map_intent_rejects_unknown_intent_and_bad_json():
    unknown = _FakeLLM(reply='{"intent": "drop_table", "params": {}}')
    assert (
        asyncio.run(
            llm.map_intent("随便问问", intents=intent.INTENT_DESCRIPTIONS, client=unknown)
        )
        is None
    )
    garbage = _FakeLLM(reply="抱歉我不太明白")
    assert (
        asyncio.run(
            llm.map_intent("随便问问", intents=intent.INTENT_DESCRIPTIONS, client=garbage)
        )
        is None
    )


def test_map_intent_degrades_silently_on_client_error():
    failing = _FakeLLM(exc=TimeoutError("timed out"))
    assert (
        asyncio.run(
            llm.map_intent("哪些设备没人用", intents=intent.INTENT_DESCRIPTIONS, client=failing)
        )
        is None
    )


def test_map_intent_sanitizes_params():
    fake = _FakeLLM(
        reply='{"intent": "count_by_status", "params": {"status": "whatever", "days": "abc", "keyword": "机房"}}'
    )
    mapped = asyncio.run(
        llm.map_intent("……", intents=intent.INTENT_DESCRIPTIONS, client=fake)
    )
    assert mapped["params"] == {"keyword": "机房"}


def test_phrase_answer_only_sends_aggregate_numbers():
    fake = _FakeLLM(reply='  "共有 5 台资产将在 30 天内过保。"  ')
    answer = asyncio.run(
        llm.phrase_answer(
            "哪些资产快过保了",
            intent_label="保修即将到期",
            metrics=[{"label": "资产数", "value": 5}, {"label": "原值合计（元）", "value": 50000.0}],
            row_count=5,
            column_labels=["资产编号", "名称"],
            truncated=False,
            client=fake,
        )
    )
    assert answer == "共有 5 台资产将在 30 天内过保。"
    _, user = fake.calls[0]
    assert "资产数" in user and "50000.0" in user
    assert "ASSET-" not in user  # no row identifiers are ever placed in the prompt


def test_phrase_answer_degrades_on_failure():
    failing = _FakeLLM(exc=RuntimeError("boom"))
    assert (
        asyncio.run(
            llm.phrase_answer(
                "q",
                intent_label="x",
                metrics=[{"label": "资产数", "value": 1}],
                row_count=1,
                column_labels=[],
                client=failing,
            )
        )
        is None
    )
    assert (
        asyncio.run(
            llm.phrase_answer(
                "q",
                intent_label="x",
                metrics=[{"label": "资产数", "value": 1}],
                row_count=1,
                column_labels=[],
                client=_FakeLLM(reply="   "),
            )
        )
        is None
    )


def _mock_transport(record: list, response: httpx.Response) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        record.append(request)
        return response

    return httpx.MockTransport(handler)


def test_openai_compatible_client_builds_request_without_network():
    record: list[httpx.Request] = []
    transport = _mock_transport(
        record,
        httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
    )
    client = llm.HttpLLMClient(
        "https://api.example.com", "gpt-4o-mini", api_key="k-123", timeout=5, transport=transport
    )
    text = asyncio.run(client.chat("系统提示", "用户问题"))
    assert text == "ok"
    request = record[0]
    assert str(request.url) == "https://api.example.com/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer k-123"
    payload = json.loads(request.content)
    assert payload["model"] == "gpt-4o-mini"
    assert payload["messages"][0] == {"role": "system", "content": "系统提示"}
    assert payload["stream"] is False


def test_ollama_client_builds_request_without_network():
    record: list[httpx.Request] = []
    transport = _mock_transport(
        record,
        httpx.Response(200, json={"message": {"role": "assistant", "content": "来自 ollama"}}),
    )
    client = llm.HttpLLMClient("http://10.0.0.5:11434", "qwen2.5", timeout=5, transport=transport)
    text = asyncio.run(client.chat("sys", "user"))
    assert text == "来自 ollama"
    request = record[0]
    assert str(request.url) == "http://10.0.0.5:11434/api/chat"
    payload = json.loads(request.content)
    assert payload["model"] == "qwen2.5"
    assert payload["stream"] is False


def test_http_client_returns_none_on_error_status_and_bad_payload():
    record: list[httpx.Request] = []
    failing = llm.HttpLLMClient(
        "https://api.example.com",
        "m",
        timeout=1,
        transport=_mock_transport(record, httpx.Response(500, json={"error": "x"})),
    )
    assert asyncio.run(failing.chat("s", "u")) is None

    weird = llm.HttpLLMClient(
        "https://api.example.com",
        "m",
        timeout=1,
        transport=_mock_transport([], httpx.Response(200, json={"unexpected": True})),
    )
    assert asyncio.run(weird.chat("s", "u")) is None


def test_ai_routes_are_classified_in_route_permissions():
    """Every route of the AI router must already be registered (default-deny otherwise)."""
    from app.api.v1.endpoints import ai as ai_endpoint
    from app.core.route_permissions import is_declared

    missing = []
    for route in ai_endpoint.router.routes:
        path = "/api/v1" + route.path
        for method in route.methods or set():
            if method in {"HEAD", "OPTIONS"}:
                continue
            if not is_declared(method, path):
                missing.append(f"{method} {path}")
    assert missing == []

    expected = {
        ("POST", "/api/v1/ai/ask"): "ai:use",
        ("GET", "/api/v1/ai/suggestions"): "ai:use",
        ("GET", "/api/v1/ai/examples"): "ai:use",
        ("POST", "/api/v1/ai/import/analyze"): "assets:import",
        ("POST", "/api/v1/ai/import/commit"): "assets:import",
        ("POST", "/api/v1/ai/export/plan"): "assets:export",
        ("GET", "/api/v1/ai/config"): "settings:read",
        ("PUT", "/api/v1/ai/config"): "settings:write",
    }
    from app.core.route_permissions import match

    for (method, path), requirement in expected.items():
        assert match(method, path) == requirement, (method, path)


def test_ask_response_serialises_camel_case_aliases():
    from app.schemas.ai import AskResponse

    response = AskResponse(
        question="各状态资产数量分布",
        intent="count_by_status",
        confidence=0.88,
        source="rule",
        answer="共 4 台资产",
        columns=[{"key": "assetCode", "label": "资产编号"}],
        rows=[{"assetCode": "IT-0001", "statusLabel": "在用"}],
        row_count=1,
        truncated=False,
        metrics=[{"label": "资产总数", "value": 4}],
        suggestions=[{"key": "k", "title": "t", "detail": "d", "severity": "info"}],
        explanation="口径",
    )
    dumped = response.model_dump(by_alias=True)
    assert set(dumped) == {
        "question", "intent", "confidence", "source", "answer", "columns", "rows",
        "rowCount", "truncated", "metrics", "suggestions", "explanation",
    }
    assert dumped["rowCount"] == 1
    assert dumped["columns"][0]["key"] == "assetCode"
    assert list(dumped["rows"][0].keys()) == ["assetCode", "statusLabel"]


def test_config_update_rejects_unknown_keys_and_accepts_camel_case():
    from pydantic import ValidationError

    from app.schemas.ai import AIConfigUpdate

    parsed = AIConfigUpdate.model_validate(
        {"baseUrl": "https://llm.example.com/v1", "model": "qwen", "maxRows": 50}
    )
    assert parsed.base_url == "https://llm.example.com/v1"
    assert parsed.max_rows == 50
    assert parsed.api_key is None
    with pytest.raises(ValidationError):
        AIConfigUpdate.model_validate({"somethingElse": 1})


def test_http_client_returns_none_on_transport_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = llm.HttpLLMClient(
        "https://api.example.com", "m", timeout=1, transport=httpx.MockTransport(handler)
    )
    assert asyncio.run(client.chat("s", "u")) is None
