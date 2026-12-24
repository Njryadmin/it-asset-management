"""Optional LLM enhancement layer.

The semantic layer works fully without any model. When ``AI_BASE_URL`` and
``AI_MODEL`` are configured (environment, optionally overridden through
``PUT /api/v1/ai/config``), an OpenAI-compatible ``/v1/chat/completions`` or
Ollama ``/api/chat`` endpoint may be used for two narrow jobs:

1. mapping an unrecognised question onto one of the known intents (JSON);
2. turning already-computed aggregate numbers into a short Chinese conclusion.

Privacy rule enforced here: prompts are built only from the question text,
intent labels, column *labels* and aggregate numbers. Row-level data (asset
names, serial numbers, users, prices per row) is never placed in a prompt.
Every failure (timeout, HTTP error, malformed JSON, unknown intent) degrades
silently to the rule engine.

Non-sensitive runtime overrides are kept in Redis under ``ai:config`` (the
``system_settings`` singleton has no JSON column; the API key is never stored
here and is read from the ``AI_API_KEY`` environment variable only).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from typing import Any

import httpx

from app.core.config import settings
from app.core.redis import get_redis, init_redis

logger = logging.getLogger(__name__)

AI_CONFIG_KEY = "ai:config"

_ALLOWED_INT_PARAMS = {"days": (1, 3650), "idleDays": (1, 3650), "limit": (1, 50)}
_ALLOWED_STR_PARAMS = {"departmentName", "categoryName", "status", "keyword", "window"}
_ALLOWED_BOOL_PARAMS = {"expiredOnly"}
_ALLOWED_PARAM_KEYS = set(_ALLOWED_INT_PARAMS) | _ALLOWED_STR_PARAMS | _ALLOWED_BOOL_PARAMS | {
    "startDate",
    "endDate",
    "valueMode",
}


class AIConfigError(RuntimeError):
    """Raised when the runtime configuration cannot be persisted."""


@dataclass(frozen=True)
class AIConfig:
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    enabled: bool = True
    timeout_seconds: int = 30
    max_rows: int = 200

    @property
    def provider(self) -> str:
        return resolve_provider(self.base_url)

    @property
    def llm_ready(self) -> bool:
        """True only when a toggle is on *and* both base URL and model are set."""
        return bool(self.enabled and self.base_url and self.model)


# --------------------------------------------------------------------------- #
# Endpoint resolution
# --------------------------------------------------------------------------- #
def resolve_provider(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return "none"
    if url.endswith("/chat/completions") or url.endswith("/v1"):
        return "openai"
    lowered = url.lower()
    if "ollama" in lowered or ":11434" in lowered or url.endswith("/api") or url.endswith("/api/chat"):
        return "ollama"
    return "openai"


def resolve_endpoint(base_url: str) -> tuple[str, str]:
    """Return ``(provider, endpoint_url)`` for a user-supplied base URL."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return "none", ""
    if url.endswith("/chat/completions"):
        return "openai", url
    if url.endswith("/api/chat"):
        return "ollama", url
    if url.endswith("/v1"):
        return "openai", url + "/chat/completions"
    if url.endswith("/api"):
        return "ollama", url + "/chat"
    lowered = url.lower()
    if "ollama" in lowered or ":11434" in lowered:
        return "ollama", url + "/api/chat"
    return "openai", url + "/v1/chat/completions"


# --------------------------------------------------------------------------- #
# Runtime configuration (env defaults + Redis overrides, never the API key)
# --------------------------------------------------------------------------- #
def env_config() -> AIConfig:
    """Configuration derived from environment variables only (pure)."""
    return AIConfig(
        base_url=(settings.AI_BASE_URL or "").strip(),
        model=(settings.AI_MODEL or "").strip(),
        api_key=settings.AI_API_KEY or "",
        enabled=True,
        timeout_seconds=max(1, int(settings.AI_TIMEOUT_SECONDS or 30)),
        max_rows=max(1, int(settings.AI_MAX_ROWS or 200)),
    )


def _clamp_int(value: Any, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return max(low, min(high, value))


def apply_overrides(base: AIConfig, overrides: dict[str, Any] | None) -> AIConfig:
    """Merge non-sensitive overrides onto ``base`` (pure, never touches the key)."""
    if not isinstance(overrides, dict):
        return base
    changes: dict[str, Any] = {}
    base_url = overrides.get("baseUrl")
    if isinstance(base_url, str) and base_url.strip():
        cleaned = base_url.strip()
        if cleaned.lower().startswith(("http://", "https://")):
            changes["base_url"] = cleaned
    model = overrides.get("model")
    if isinstance(model, str) and model.strip():
        changes["model"] = model.strip()[:200]
    if isinstance(overrides.get("enabled"), bool):
        changes["enabled"] = overrides["enabled"]
    timeout = _clamp_int(overrides.get("timeoutSeconds"), 1, 120)
    if timeout is not None:
        changes["timeout_seconds"] = timeout
    max_rows = _clamp_int(overrides.get("maxRows"), 1, 5000)
    if max_rows is not None:
        changes["max_rows"] = max_rows
    return replace(base, **changes)


async def _redis_client() -> Any:
    client = get_redis()
    if client is None:
        try:
            client = await init_redis()
        except Exception:  # pragma: no cover - depends on environment
            client = None
    return client


async def read_ai_config() -> AIConfig:
    """Effective configuration: environment defaults + stored overrides."""
    base = env_config()
    client = await _redis_client()
    if client is None:
        return base
    try:
        raw = await client.get(AI_CONFIG_KEY)
    except Exception as exc:  # pragma: no cover - depends on environment
        logger.warning("读取 AI 配置失败，回退到环境变量：%s", exc)
        return base
    if not raw:
        return base
    try:
        overrides = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("AI 配置内容不是合法 JSON，回退到环境变量")
        return base
    return apply_overrides(base, overrides)


async def write_ai_config(updates: dict[str, Any]) -> AIConfig:
    """Persist non-sensitive overrides (``baseUrl``/``model``/``enabled``/...)."""
    client = await _redis_client()
    if client is None:
        raise AIConfigError("配置暂存服务不可用，请稍后重试或使用环境变量配置")

    existing: dict[str, Any] = {}
    try:
        raw = await client.get(AI_CONFIG_KEY)
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                existing = parsed
    except Exception:  # pragma: no cover - depends on environment
        existing = {}

    merged: dict[str, Any] = dict(existing)
    for key in ("baseUrl", "model", "enabled", "timeoutSeconds", "maxRows"):
        if key in updates:
            merged[key] = updates[key]

    cleaned: dict[str, Any] = {}
    if isinstance(merged.get("baseUrl"), str) and merged["baseUrl"].strip():
        cleaned["baseUrl"] = merged["baseUrl"].strip()
    if isinstance(merged.get("model"), str) and merged["model"].strip():
        cleaned["model"] = merged["model"].strip()
    if isinstance(merged.get("enabled"), bool):
        cleaned["enabled"] = merged["enabled"]
    timeout = _clamp_int(merged.get("timeoutSeconds"), 1, 120)
    if timeout is not None:
        cleaned["timeoutSeconds"] = timeout
    max_rows = _clamp_int(merged.get("maxRows"), 1, 5000)
    if max_rows is not None:
        cleaned["maxRows"] = max_rows

    try:
        await client.set(AI_CONFIG_KEY, json.dumps(cleaned, ensure_ascii=False))
    except Exception as exc:
        raise AIConfigError("保存 AI 配置失败，请稍后重试") from exc
    return apply_overrides(env_config(), cleaned)


# --------------------------------------------------------------------------- #
# HTTP client
# --------------------------------------------------------------------------- #
def _extract_content(provider: str, data: Any) -> str | None:
    try:
        if provider == "ollama":
            content = data["message"]["content"]
        else:
            content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(content, str) or not content.strip():
        return None
    return content


class HttpLLMClient:
    """Minimal chat client for OpenAI-compatible and Ollama endpoints."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider, self.endpoint = resolve_endpoint(base_url)
        self.model = model
        self.api_key = api_key
        self.timeout = float(timeout)
        self._transport = transport

    async def chat(self, system: str, user: str) -> str | None:
        if self.provider == "none":
            return None
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as client:
                if self.provider == "ollama":
                    payload: dict[str, Any] = {
                        "model": self.model,
                        "messages": messages,
                        "stream": False,
                    }
                    response = await client.post(self.endpoint, json=payload)
                else:
                    headers = {"Content-Type": "application/json"}
                    if self.api_key:
                        headers["Authorization"] = f"Bearer {self.api_key}"
                    payload = {
                        "model": self.model,
                        "messages": messages,
                        "temperature": 0,
                        "stream": False,
                    }
                    response = await client.post(self.endpoint, json=payload, headers=headers)
        except Exception as exc:  # timeout, connection error, ...
            logger.warning("LLM 调用异常，降级为规则引擎：%s", exc)
            return None
        if response.status_code >= 400:
            logger.warning("LLM 返回错误状态 %s，降级为规则引擎", response.status_code)
            return None
        try:
            data = response.json()
        except ValueError:
            logger.warning("LLM 响应不是合法 JSON，降级为规则引擎")
            return None
        return _extract_content(self.provider, data)


async def get_llm_client() -> HttpLLMClient | None:
    """A configured client, or ``None`` when the LLM enhancement is off."""
    config = await read_ai_config()
    if not config.llm_ready:
        return None
    return HttpLLMClient(
        base_url=config.base_url,
        model=config.model,
        api_key=config.api_key,
        timeout=float(config.timeout_seconds),
    )


# --------------------------------------------------------------------------- #
# JSON helpers and the two narrow LLM jobs
# --------------------------------------------------------------------------- #
_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def parse_json_payload(text: str | None) -> dict[str, Any] | None:
    """Extract the first JSON object from a model reply (tolerates fences)."""
    if not text:
        return None
    candidate = text.strip()
    fenced = _FENCE_RE.search(candidate)
    if fenced:
        candidate = fenced.group(1).strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        data = json.loads(candidate[start : end + 1])
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


async def ask_json(
    system: str, user: str, *, client: Any | None = None
) -> dict[str, Any] | None:
    """One JSON-object chat round trip; ``None`` on any failure."""
    active = client
    if active is None:
        active = await get_llm_client()
    if active is None:
        return None
    try:
        text = await active.chat(system, user)
    except Exception as exc:
        logger.warning("LLM 调用异常，降级为规则引擎：%s", exc)
        return None
    data = parse_json_payload(text)
    if data is None:
        logger.warning("LLM 未返回可解析的 JSON，降级为规则引擎")
    return data


def _sanitize_params(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    params: dict[str, Any] = {}
    for key, value in raw.items():
        if key not in _ALLOWED_PARAM_KEYS:
            continue
        if key in _ALLOWED_INT_PARAMS:
            low, high = _ALLOWED_INT_PARAMS[key]
            if isinstance(value, str) and value.strip().isdigit():
                value = int(value.strip())
            coerced = _clamp_int(value, low, high)
            if coerced is not None:
                params[key] = coerced
        elif key in _ALLOWED_BOOL_PARAMS:
            if isinstance(value, bool):
                params[key] = value
        elif key in _ALLOWED_STR_PARAMS or key in {"startDate", "endDate", "valueMode"}:
            if isinstance(value, (str, int, float)) and str(value).strip():
                params[key] = str(value).strip()[:100]
    if params.get("valueMode") not in (None, "gross", "net"):
        params.pop("valueMode", None)
    if params.get("status") not in (
        None, "in_use", "idle", "maintenance", "retired", "scrapped",
    ):
        params.pop("status", None)
    return params


async def map_intent(
    question: str,
    *,
    intents: dict[str, str],
    client: Any | None = None,
) -> dict[str, Any] | None:
    """Ask the model to pick one known intent. Only the question text is sent.

    Returns ``{"intent", "params", "confidence"}`` or ``None``. The result is
    validated against ``intents``; an unknown code is rejected, never obeyed.
    """
    if not intents:
        return None
    catalog = "\n".join(f"- {code}: {desc}" for code, desc in intents.items())
    system = (
        "你是 IT 资产管理系统的意图分类器。只能从给定意图代码中选择一个，"
        "并输出 JSON：{\"intent\": \"<意图代码>\", \"params\": {时间天数/部门名/分类名/状态/关键词等}, "
        "\"confidence\": 0 到 1}。不允许输出 SQL，不允许编造数据。若都不匹配，intent 用 unknown。"
    )
    user = f"可选意图：\n{catalog}\n\n用户问题：{question}\n\n只输出 JSON。"
    data = await ask_json(system, user, client=client)
    if data is None:
        return None
    code = data.get("intent")
    if not isinstance(code, str) or code not in intents:
        logger.info("LLM 返回了未登记的意图 %r，忽略", code)
        return None
    try:
        confidence = float(data.get("confidence", 0.6))
    except (TypeError, ValueError):
        confidence = 0.6
    confidence = max(0.3, min(0.8, confidence))
    return {
        "intent": code,
        "params": _sanitize_params(data.get("params")),
        "confidence": round(confidence, 2),
    }


def _clean_answer(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = _FENCE_RE.sub(lambda m: m.group(1), cleaned).strip()
    cleaned = cleaned.strip().strip('"').strip()
    if not cleaned:
        return None
    return cleaned[:400]


async def phrase_answer(
    question: str,
    *,
    intent_label: str,
    metrics: list[dict[str, Any]],
    row_count: int,
    column_labels: list[str],
    truncated: bool = False,
    client: Any | None = None,
) -> str | None:
    """Rewrite aggregate numbers as a short Chinese conclusion.

    Only labels and aggregate values are sent; no row data is included.
    """
    metric_lines = "\n".join(
        f"- {item.get('label')}: {item.get('value')}" for item in metrics
    ) or "- （无聚合指标）"
    columns_text = "、".join(column_labels) or "（无）"
    system = (
        "你是 IT 资产管理系统的数据分析助手。只根据给定的统计数字撰写一段不超过 120 字的中文结论，"
        "不得编造数字或明细，不得提及 SQL、模型或数据库表。"
    )
    user = (
        f"用户问题：{question}\n"
        f"识别意图：{intent_label}\n"
        f"返回行数：{row_count}{'（结果已截断）' if truncated else ''}\n"
        f"表格列名：{columns_text}\n"
        f"聚合指标：\n{metric_lines}\n\n"
        "请直接输出结论正文。"
    )
    data_text = await _chat_text(system, user, client=client)
    return _clean_answer(data_text)


async def _chat_text(system: str, user: str, *, client: Any | None = None) -> str | None:
    active = client
    if active is None:
        active = await get_llm_client()
    if active is None:
        return None
    try:
        return await active.chat(system, user)
    except Exception as exc:
        logger.warning("LLM 调用异常，降级为规则引擎：%s", exc)
        return None
