"""Pydantic schemas for the AI assistant endpoints.

Every model serialises with camelCase aliases (the frontend response
interceptor rewrites snake_case keys, so column keys, row keys and field keys
must already be camelCase and identical). Data-bearing dictionaries
(``rows``, ``values``, ``normalized``, ``filters``) are passed through as-is;
the producers already use camelCase keys.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["info", "warning", "critical"]
AnswerSource = Literal["rule", "llm"]


def to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# ============ Semantic Q&A ============
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)


class AiColumn(_CamelModel):
    key: str
    label: str


class AiMetric(_CamelModel):
    label: str
    value: Any


class AiSuggestionBrief(_CamelModel):
    key: str
    title: str
    detail: str
    severity: Severity


class AskResponse(_CamelModel):
    question: str
    intent: str
    confidence: float
    source: AnswerSource
    answer: str
    columns: list[AiColumn] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    metrics: list[AiMetric] = Field(default_factory=list)
    suggestions: list[AiSuggestionBrief] = Field(default_factory=list)
    explanation: str = ""


# ============ Suggestions & examples ============
class AiSuggestionAction(_CamelModel):
    type: str = "navigate"
    params: dict[str, Any] = Field(default_factory=dict)


class AiSuggestion(_CamelModel):
    key: str
    severity: Severity
    title: str
    detail: str
    metric: int
    action: AiSuggestionAction


class AiExample(_CamelModel):
    question: str
    intent: str


# ============ AI shaping import ============
class AiField(_CamelModel):
    key: str
    label: str
    required: bool = False


class AiRowIssue(_CamelModel):
    field: str
    level: Literal["error", "warning"]
    message: str


class AiAnalyzedRow(_CamelModel):
    row_number: int
    values: dict[str, Any] = Field(default_factory=dict)
    normalized: dict[str, Any] = Field(default_factory=dict)
    issues: list[AiRowIssue] = Field(default_factory=list)
    duplicate: bool = False


class AiImportStats(_CamelModel):
    total: int = 0
    ready: int = 0
    duplicates: int = 0
    errors: int = 0


class ImportAnalyzeResponse(_CamelModel):
    analysis_id: str
    sheet: str
    headers: list[str] = Field(default_factory=list)
    mapping: dict[str, str] = Field(default_factory=dict)
    fields: list[AiField] = Field(default_factory=list)
    rows: list[AiAnalyzedRow] = Field(default_factory=list)
    stats: AiImportStats = Field(default_factory=AiImportStats)
    unmapped: list[str] = Field(default_factory=list)
    # 字段默认值（字段键 -> 文本），单元格为空时使用
    defaults: dict[str, str] = Field(default_factory=dict)
    # 自动映射被值域校验剔除的列：源表头 -> 原因
    dropped: dict[str, str] = Field(default_factory=dict)


class ImportRemapRequest(_CamelModel):
    """按用户调整后的映射/默认值重新分析（复用已缓存的源数据，无需重新上传）。"""

    analysis_id: str = Field(..., min_length=8, max_length=64)
    # 源表头 -> 系统字段键；null 或空串表示「不导入」
    mapping: dict[str, str | None] = Field(default_factory=dict)
    defaults: dict[str, str] = Field(default_factory=dict)


class ImportCommitRequest(_CamelModel):
    analysis_id: str = Field(..., min_length=8, max_length=64)
    only_valid: bool = True


class ImportCommitResponse(_CamelModel):
    created: int = 0
    skipped: int = 0
    errors: list[str] = Field(default_factory=list)


# ============ Export plan (plan only, never executes an export) ============
class ExportPlanRequest(BaseModel):
    instruction: str = Field(..., min_length=1, max_length=1000)


class ExportPlanSort(_CamelModel):
    field: str
    order: Literal["asc", "desc"] = "asc"


class ExportPlanResponse(_CamelModel):
    fields: list[AiField] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)
    sort: list[ExportPlanSort] = Field(default_factory=list)
    format: Literal["csv", "xlsx"] = "csv"
    explanation: str = ""
    matched_intent: str = "export_assets"
    supported: bool = True
    reason: str | None = None


# ============ AI configuration (never returns the API key) ============
class AIConfigResponse(_CamelModel):
    base_url: str = ""
    model: str = ""
    # 用户保存的开关值
    enabled: bool = False
    # 开关已开且 baseUrl + model 都已填写（真正会调用模型）
    ready: bool = False
    timeout_seconds: int = 30
    max_rows: int = 200
    has_api_key: bool = False
    provider: str = "none"


class AIConfigUpdate(_CamelModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="forbid"
    )

    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)
    max_rows: int | None = Field(default=None, ge=1, le=5000)
    # Accepted by the schema only so the endpoint can answer with a clear
    # Chinese hint instead of a generic validation error; never persisted.
    api_key: str | None = Field(default=None, max_length=500)
