"""AI assistant endpoints (v3.1).

* ``POST /ai/ask``             semantic Q&A (rule engine first, LLM optional)
* ``GET  /ai/suggestions``     advisory cards from the rule/statistics engine
* ``GET  /ai/examples``        example Chinese questions
* ``POST /ai/import/analyze``  parse + map + normalise an uploaded CSV/XLSX
* ``POST /ai/import/commit``   persist an analysis through the existing asset import
* ``POST /ai/export/plan``     natural-language export instruction -> plan only
* ``GET/PUT /ai/config``       non-sensitive AI configuration (never the API key)

Permissions are enforced by the router-level table (``route_permissions``):
``ai:use`` for ask/suggestions/examples, ``assets:import`` for import,
``assets:export`` for the export plan, ``settings:read``/``settings:write`` for
the configuration. Row-level data never leaves the process: the LLM only ever
receives the question text, header texts and aggregate numbers.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import assets as assets_endpoint
from app.core.auth import get_current_active_user, get_permission_context
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PermissionContext
from app.core.redis import get_redis, init_redis
from app.models import Category, Department, User
from app.schemas.ai import (
    AIConfigResponse,
    AIConfigUpdate,
    AiExample,
    AiSuggestion,
    AskRequest,
    AskResponse,
    ExportPlanRequest,
    ExportPlanResponse,
    ImportAnalyzeResponse,
    ImportCommitRequest,
    ImportCommitResponse,
    ImportRemapRequest,
)
from app.services.ai import advisor, export_plan, intent, llm, semantic, shaping
from app.services.audit_service import log_action

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["智能助手"])

_IMPORT_CACHE_PREFIX = "ai:import:"
_IMPORT_TTL_SECONDS = 30 * 60  # 30 minutes
_MAX_QUESTION_SUMMARY = 80

# Lightweight follow-up hints included in the ask response (no extra queries).
_ASK_SUGGESTIONS: dict[str, dict[str, str]] = {
    "warranty_expiring": {
        "key": "warranty_follow_up",
        "title": "安排续保或更换",
        "detail": "可在提醒中心按到期日跟踪即将过保的资产，提前联系供应商续保或安排更换。",
        "severity": "warning",
    },
    "maintenance_due": {
        "key": "maintenance_follow_up",
        "title": "确认维保计划",
        "detail": "按维保记录里的约定日期安排维保，避免设备脱保。",
        "severity": "info",
    },
    "idle_assets": {
        "key": "idle_follow_up",
        "title": "核实闲置原因",
        "detail": "长期闲置的资产可考虑调拨给其他部门，或进入报废处置流程。",
        "severity": "warning",
    },
    "overdue_returns": {
        "key": "overdue_returns_follow_up",
        "title": "催还或登记归还",
        "detail": "设备已归还时请在资产转移记录中登记实际归还时间，避免长期挂账。",
        "severity": "warning",
    },
    "stocktake_diff": {
        "key": "stocktake_diff_follow_up",
        "title": "处理盘点差异",
        "detail": "对盘亏与位置变动的资产复核后在盘点单中确认，必要时同步调整台账。",
        "severity": "warning",
    },
    "disposal_pending": {
        "key": "disposal_pending_follow_up",
        "title": "推进报废审批",
        "detail": "待审批的报废申请可在审批中心集中处理，避免处置流程停滞。",
        "severity": "warning",
    },
}
_DEFAULT_FOLLOW_UP = {
    "key": "ask_follow_up",
    "title": "继续追问",
    "detail": "可以继续问：「有哪些待审批的报废申请？」或「最近谁改过资产？」",
    "severity": "info",
}


class _InMemoryUploadFile:
    """Minimal ``UploadFile`` stand-in so the existing import endpoint can be reused."""

    def __init__(self, filename: str, content: bytes) -> None:
        self.filename = filename
        self.content_type = "text/csv"
        self._content = content
        self._pos = 0

    async def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            data = self._content[self._pos :]
            self._pos = len(self._content)
            return data
        data = self._content[self._pos : self._pos + size]
        self._pos += len(data)
        return data

    async def seek(self, offset: int) -> None:
        self._pos = offset

    async def close(self) -> None:
        return None


async def _redis_client():
    client = get_redis()
    if client is None:
        try:
            client = await init_redis()
        except Exception:  # pragma: no cover - depends on environment
            client = None
    return client


# --------------------------------------------------------------------------- #
# Semantic Q&A
# --------------------------------------------------------------------------- #
@router.post("/ask", response_model=AskResponse)
async def ask_ai(
    payload: AskRequest,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> AskResponse:
    question = (payload.question or "").strip()
    if not question:
        raise HTTPException(status_code=422, detail="问题不能为空")

    config = await llm.read_ai_config()
    vocabulary = await semantic.load_vocabulary(db)
    parsed = intent.parse_question(question, vocabulary=vocabulary)
    source = "rule"

    # Optional LLM intent mapping — only when the rule engine did not understand.
    if parsed.intent == intent.UNKNOWN_INTENT and config.llm_ready:
        llm_client = llm.HttpLLMClient(
            config.base_url, config.model, config.api_key, float(config.timeout_seconds)
        )
        mapped = await llm.map_intent(
            question, intents=intent.INTENT_DESCRIPTIONS, client=llm_client
        )
        if mapped and mapped["intent"] in semantic.QUERIES:
            parsed = intent.IntentResult(
                mapped["intent"], dict(mapped.get("params") or {}), mapped["confidence"]
            )
            source = "llm"

    if parsed.intent == intent.UNKNOWN_INTENT or parsed.intent not in semantic.QUERIES:
        examples = "；".join(item["question"] for item in intent.EXAMPLES[:4])
        result: dict[str, Any] = {
            "columns": [],
            "rows": [],
            "rowCount": 0,
            "truncated": False,
            "metrics": [],
            "explanation": "未识别到已支持的统计口径，未执行任何查询（不会编造数据）。",
            "answer": f"暂时无法把这个问题映射到已支持的统计口径。可以试试这样问：{examples}。",
        }
        parsed = intent.IntentResult(intent.UNKNOWN_INTENT, {}, 0.0)
        suggestions: list[dict[str, str]] = []
    else:
        result = await semantic.run_query(
            db, ctx, parsed.intent, parsed.params, max_rows=config.max_rows
        )
        suggestions = [dict(_ASK_SUGGESTIONS.get(parsed.intent, _DEFAULT_FOLLOW_UP))]

        # Optional LLM wording — aggregates only, never row data.
        if config.llm_ready and result["metrics"]:
            llm_client = llm.HttpLLMClient(
                config.base_url, config.model, config.api_key, float(config.timeout_seconds)
            )
            phrased = await llm.phrase_answer(
                question,
                intent_label=intent.INTENT_DESCRIPTIONS.get(parsed.intent, parsed.intent),
                metrics=result["metrics"],
                row_count=result["rowCount"],
                column_labels=[item["label"] for item in result["columns"]],
                truncated=result["truncated"],
                client=llm_client,
            )
            if phrased:
                result = dict(result)
                result["answer"] = phrased
                source = "llm"

    row_count = int(result["rowCount"])
    await log_action(
        db,
        biz_type="ai",
        biz_id=None,
        action="ASK",
        actor=actor,
        after={
            "question": question[:200],
            "intent": parsed.intent,
            "confidence": parsed.confidence,
            "source": source,
            "rowCount": row_count,
            "truncated": bool(result["truncated"]),
        },
        summary=(
            f"智能问答：{question[:_MAX_QUESTION_SUMMARY]}｜意图={parsed.intent}｜返回行数={row_count}"
        ),
    )
    await db.commit()

    return AskResponse(
        question=question,
        intent=parsed.intent,
        confidence=float(parsed.confidence or 0.0),
        source=source,
        answer=result["answer"],
        columns=result["columns"],
        rows=result["rows"],
        row_count=row_count,
        truncated=bool(result["truncated"]),
        metrics=result["metrics"],
        suggestions=suggestions,
        explanation=result["explanation"],
    )


@router.get("/suggestions", response_model=list[AiSuggestion])
async def list_ai_suggestions(
    limit: int = Query(default=8, ge=1, le=20, description="最多返回的建议卡片数"),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> list[dict[str, Any]]:
    """Advisory cards from the rule/statistics engine (no audit entry)."""
    return await advisor.build_suggestions(db, ctx, limit=limit)


@router.get("/examples", response_model=list[AiExample])
async def get_ai_examples() -> list[dict[str, str]]:
    """Ready-to-use example questions for the assistant input box."""
    return [dict(item) for item in intent.EXAMPLES]


# --------------------------------------------------------------------------- #
# AI shaping import
# --------------------------------------------------------------------------- #
@router.post("/import/analyze", response_model=ImportAnalyzeResponse)
async def analyze_import_file(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, Any]:
    filename = file.filename or ""
    lowered = filename.lower()
    if not (lowered.endswith(".csv") or lowered.endswith(".xlsx")):
        raise HTTPException(status_code=400, detail="仅支持 CSV 或 XLSX 文件")

    try:
        content = await file.read(settings.AI_UPLOAD_MAX_BYTES + 1)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="读取上传文件失败") from exc
    if not content:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(content) > settings.AI_UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件过大，最大 {settings.AI_UPLOAD_MAX_BYTES // (1024 * 1024)} MB",
        )

    try:
        sheet = shaping.parse_tabular_file(filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if len(sheet.rows) > shaping.MAX_IMPORT_ROWS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"数据行数过多（{len(sheet.rows)} 行），单次最多处理 "
                f"{shaping.MAX_IMPORT_ROWS} 行，请拆分后分批上传"
            ),
        )

    mapping, unmapped = shaping.map_headers(sheet.headers)

    # Optional LLM header mapping — only header texts are sent.
    if unmapped:
        llm_client = await llm.get_llm_client()
        if llm_client is not None:
            available = [key for key in shaping.FIELD_KEYS if key not in mapping.values()]
            extra = await shaping.refine_mapping_with_llm(
                unmapped, available_fields=available, client=llm_client
            )
            for header, key in extra.items():
                if header not in mapping and key not in mapping.values():
                    mapping[header] = key
            unmapped = [header for header in unmapped if header not in mapping]

    # 值域校验：表头相似但列里的值不是该类型（"Purchase/Lease" → 购入日期）时取消自动映射
    mapping, dropped = shaping.drop_invalid_mappings(sheet.rows, mapping)
    unmapped = [header for header in sheet.headers if header not in mapping]

    master = await shaping.load_master_data(db, ctx)
    existing_codes, existing_serials = await shaping.load_existing_keys(db)
    analysis = shaping.analyze_sheet(
        sheet.rows, mapping, master, existing_codes, existing_serials
    )

    analysis_id = uuid.uuid4().hex
    cache_payload = {
        "analysisId": analysis_id,
        "userId": ctx.user_id,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "fileName": filename,
        "sheet": sheet.sheet,
        "headers": sheet.headers,
        "mapping": mapping,
        "unmapped": unmapped,
        "dropped": dropped,
        "defaults": {},
        # 源数据也缓存下来：用户调整映射/默认值时无需重新上传文件
        "sourceRows": [[row_number, values] for row_number, values in sheet.rows],
        "rows": analysis["rows"],
        "stats": analysis["stats"],
    }
    client = await _redis_client()
    if client is None:
        raise HTTPException(
            status_code=503, detail="分析结果暂存服务（Redis）不可用，请稍后重试"
        )
    try:
        await client.setex(
            f"{_IMPORT_CACHE_PREFIX}{analysis_id}",
            _IMPORT_TTL_SECONDS,
            json.dumps(cache_payload, ensure_ascii=False),
        )
    except Exception as exc:
        logger.warning("写入导入分析缓存失败：%s", exc)
        raise HTTPException(status_code=503, detail="分析结果暂存失败，请稍后重试") from exc

    return {
        "analysisId": analysis_id,
        "sheet": sheet.sheet,
        "headers": sheet.headers,
        "mapping": mapping,
        "fields": [dict(item) for item in shaping.FIELD_DEFINITIONS],
        "rows": analysis["rows"],
        "stats": analysis["stats"],
        "unmapped": unmapped,
        "defaults": {},
        "dropped": dropped,
    }


@router.post("/import/remap", response_model=ImportAnalyzeResponse)
async def remap_import_analysis(
    payload: ImportRemapRequest,
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, Any]:
    """按用户调整后的映射与默认值重新分析（复用缓存里的源数据，不重新上传）。"""
    client = await _redis_client()
    if client is None:
        raise HTTPException(
            status_code=503, detail="分析结果暂存服务（Redis）不可用，请稍后重试"
        )
    cache_key = f"{_IMPORT_CACHE_PREFIX}{payload.analysis_id}"
    try:
        raw = await client.get(cache_key)
    except Exception as exc:
        logger.warning("读取导入分析缓存失败：%s", exc)
        raise HTTPException(status_code=503, detail="读取分析结果失败，请稍后重试") from exc
    if not raw:
        raise HTTPException(
            status_code=404, detail="分析结果不存在或已过期（有效期 30 分钟），请重新上传分析"
        )
    try:
        cached = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=404, detail="分析结果不存在或已过期（有效期 30 分钟），请重新上传分析"
        ) from exc
    if (
        not isinstance(cached, dict)
        or cached.get("userId") != ctx.user_id
        or not isinstance(cached.get("sourceRows"), list)
    ):
        raise HTTPException(
            status_code=404, detail="分析结果不存在或已过期（有效期 30 分钟），请重新上传分析"
        )

    headers: list[str] = [str(item) for item in (cached.get("headers") or [])]
    header_set = set(headers)

    mapping: dict[str, str] = {}
    used: set[str] = set()
    for header, field_key in payload.mapping.items():
        if header not in header_set:
            raise HTTPException(status_code=400, detail=f"未知的源表头：{header}")
        key = (field_key or "").strip()
        if not key:
            continue  # 显式「不导入」
        if key not in shaping.FIELD_BY_KEY:
            raise HTTPException(status_code=400, detail=f"未知的系统字段：{key}")
        if key in used:
            raise HTTPException(
                status_code=400,
                detail=f"系统字段「{shaping.FIELD_BY_KEY[key]['label']}」被映射了多次",
            )
        used.add(key)
        mapping[header] = key

    defaults: dict[str, str] = {}
    for field_key, value in payload.defaults.items():
        if field_key not in shaping.FIELD_BY_KEY:
            raise HTTPException(status_code=400, detail=f"未知的系统字段：{field_key}")
        text = str(value or "").strip()
        if text:
            defaults[field_key] = text[:200]

    source_rows: list[tuple[int, dict[str, Any]]] = [
        (int(item[0]), dict(item[1] or {}))
        for item in cached["sourceRows"]
        if isinstance(item, (list, tuple)) and len(item) == 2
    ]

    master = await shaping.load_master_data(db, ctx)
    existing_codes, existing_serials = await shaping.load_existing_keys(db)
    analysis = shaping.analyze_sheet(
        source_rows, mapping, master, existing_codes, existing_serials, defaults=defaults
    )
    unmapped = [header for header in headers if header not in mapping]

    cached["mapping"] = mapping
    cached["unmapped"] = unmapped
    cached["defaults"] = defaults
    cached["dropped"] = {}
    cached["rows"] = analysis["rows"]
    cached["stats"] = analysis["stats"]
    try:
        await client.setex(
            cache_key,
            _IMPORT_TTL_SECONDS,
            json.dumps(cached, ensure_ascii=False),
        )
    except Exception as exc:
        logger.warning("更新导入分析缓存失败：%s", exc)
        raise HTTPException(status_code=503, detail="分析结果暂存失败，请稍后重试") from exc

    return {
        "analysisId": payload.analysis_id,
        "sheet": cached.get("sheet") or "",
        "headers": headers,
        "mapping": mapping,
        "fields": [dict(item) for item in shaping.FIELD_DEFINITIONS],
        "rows": analysis["rows"],
        "stats": analysis["stats"],
        "unmapped": unmapped,
        "defaults": defaults,
        "dropped": {},
    }


async def _audit_import(
    db: AsyncSession,
    actor: User,
    *,
    created: int,
    skipped: int,
    errors: list[str],
    note: str,
) -> None:
    await log_action(
        db,
        biz_type="assets",
        biz_id=None,
        action="IMPORT",
        actor=actor,
        after={
            "created": created,
            "skipped": skipped,
            "source": "ai_shaping",
            "errorCount": len(errors),
        },
        summary=f"AI 整形导入资产：成功 {created} 条，跳过 {skipped} 条（{note}）",
    )
    await db.commit()


@router.post("/import/commit", response_model=ImportCommitResponse)
async def commit_import_analysis(
    payload: ImportCommitRequest,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, Any]:
    client = await _redis_client()
    if client is None:
        raise HTTPException(
            status_code=503, detail="分析结果暂存服务（Redis）不可用，请稍后重试"
        )
    cache_key = f"{_IMPORT_CACHE_PREFIX}{payload.analysis_id}"
    try:
        raw = await client.get(cache_key)
    except Exception as exc:
        logger.warning("读取导入分析缓存失败：%s", exc)
        raise HTTPException(status_code=503, detail="读取分析结果失败，请稍后重试") from exc
    if not raw:
        raise HTTPException(
            status_code=404, detail="分析结果不存在或已过期（有效期 30 分钟），请重新上传分析"
        )
    try:
        cached = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=404, detail="分析结果不存在或已过期（有效期 30 分钟），请重新上传分析"
        ) from exc
    if (
        not isinstance(cached, dict)
        or cached.get("userId") != ctx.user_id
        or not isinstance(cached.get("rows"), list)
    ):
        raise HTTPException(
            status_code=404, detail="分析结果不存在或已过期（有效期 30 分钟），请重新上传分析"
        )

    all_rows: list[dict[str, Any]] = cached["rows"]
    if payload.only_valid:
        selected = [row for row in all_rows if shaping.is_row_ready(row)]
    else:
        selected = [row for row in all_rows if not shaping.row_has_error(row)]

    if not selected:
        await _audit_import(
            db, actor, created=0, skipped=len(all_rows), errors=[], note="无可导入的有效行"
        )
        return {
            "created": 0,
            "skipped": len(all_rows),
            "errors": ["没有可导入的有效行（请先修正错误行，或检查是否为重复资产）"],
        }

    csv_text = shaping.build_import_csv([row.get("normalized") or {} for row in selected])
    encoded = ("\ufeff" + csv_text).encode("utf-8")
    if len(encoded) > settings.UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail="有效数据过大，超出单次导入上限，请拆分后分批提交",
        )

    upload = _InMemoryUploadFile("ai_import.csv", encoded)
    try:
        # Reuse the existing import endpoint: same validation, same
        # "partial success + error list" semantics, same audit entry.
        result = await assets_endpoint.import_assets(
            file=upload, db=db, actor=actor, ctx=ctx
        )
    except HTTPException as exc:
        if exc.status_code == 413:
            raise HTTPException(
                status_code=413,
                detail="有效数据过大，超出单次导入上限，请拆分后分批提交",
            ) from exc
        raise

    created = int(result.get("imported") or 0)
    raw_errors = list(result.get("errors") or [])
    index_to_row = {
        index: int(row.get("rowNumber") or (index + 2))
        for index, row in enumerate(selected)
    }
    errors = shaping.remap_import_errors(raw_errors, index_to_row)
    skipped = max(len(all_rows) - created, 0)

    if created == 0:
        # The existing importer only writes its audit entry when rows were created.
        await _audit_import(
            db, actor, created=0, skipped=skipped, errors=errors, note="AI 整形导入未创建资产"
        )

    try:
        await client.delete(cache_key)
    except Exception as exc:  # pragma: no cover - cleanup must not fail the request
        logger.warning("清理导入分析缓存失败：%s", exc)

    return {"created": created, "skipped": skipped, "errors": errors}


# --------------------------------------------------------------------------- #
# Export plan
# --------------------------------------------------------------------------- #
@router.post("/export/plan", response_model=ExportPlanResponse)
async def plan_asset_export(
    payload: ExportPlanRequest,
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, Any]:
    instruction = (payload.instruction or "").strip()
    if not instruction:
        raise HTTPException(status_code=422, detail="导出指令不能为空")

    department_rows = (await db.execute(select(Department.id, Department.name))).all()
    category_rows = (await db.execute(select(Category.id, Category.name))).all()
    vocabulary = {
        "departments": {row[1]: int(row[0]) for row in department_rows if row[1]},
        "categories": {row[1]: int(row[0]) for row in category_rows if row[1]},
    }
    client = await llm.get_llm_client()
    return await export_plan.plan_export(
        instruction, vocabulary=vocabulary, client=client
    )


# --------------------------------------------------------------------------- #
# Configuration (the API key itself is never returned or accepted)
# --------------------------------------------------------------------------- #
def _config_payload(config: llm.AIConfig) -> dict[str, Any]:
    return {
        "baseUrl": config.base_url,
        "model": config.model,
        # enabled 是「用户存的开关」；ready 是「开关已开且 baseUrl + model 都齐备」。
        # 分开返回，避免用户勾选启用但还没填模型时回读成 false，再保存就把开关写回 false。
        "enabled": bool(config.enabled),
        "ready": config.llm_ready,
        "timeoutSeconds": config.timeout_seconds,
        "maxRows": config.max_rows,
        "hasApiKey": bool(settings.AI_API_KEY),
        "provider": config.provider,
    }


@router.get("/config", response_model=AIConfigResponse)
async def get_ai_configuration(
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, Any]:
    return _config_payload(await llm.read_ai_config())


@router.put("/config", response_model=AIConfigResponse)
async def update_ai_configuration(
    payload: AIConfigUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, Any]:
    if payload.api_key is not None:
        raise HTTPException(
            status_code=422,
            detail="API Key 不接受通过接口写入，请通过环境变量 AI_API_KEY 配置后重启服务",
        )

    provided = payload.model_dump(exclude_unset=True, exclude={"api_key"})
    updates: dict[str, Any] = {}
    if "base_url" in provided:
        value = (provided["base_url"] or "").strip()
        if value and not value.lower().startswith(("http://", "https://")):
            raise HTTPException(
                status_code=422, detail="baseUrl 必须以 http:// 或 https:// 开头"
            )
        updates["baseUrl"] = value
    if "model" in provided:
        updates["model"] = (provided["model"] or "").strip()
    if "enabled" in provided and provided["enabled"] is not None:
        updates["enabled"] = bool(provided["enabled"])
    if "timeout_seconds" in provided and provided["timeout_seconds"] is not None:
        updates["timeoutSeconds"] = int(provided["timeout_seconds"])
    if "max_rows" in provided and provided["max_rows"] is not None:
        updates["maxRows"] = int(provided["max_rows"])
    if not updates:
        raise HTTPException(status_code=422, detail="没有需要更新的配置项")

    before = await llm.read_ai_config()
    try:
        config = await llm.write_ai_config(updates)
    except llm.AIConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    after_payload = _config_payload(config)
    await log_action(
        db,
        biz_type="settings",
        biz_id=None,
        action="AI_CONFIG_UPDATE",
        actor=actor,
        before={
            "baseUrl": before.base_url,
            "model": before.model,
            "enabled": bool(before.enabled),
            "ready": before.llm_ready,
            "timeoutSeconds": before.timeout_seconds,
            "maxRows": before.max_rows,
        },
        after=after_payload,
        summary="更新 AI 配置（不包含密钥）",
    )
    await db.commit()
    return after_payload
