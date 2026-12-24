"""Natural-language export instruction -> export plan (plan only, never exports).

The existing ``GET /assets/export`` endpoint accepts exactly these filters:
``keyword``, ``category_id``, ``status``, ``department_id``, ``region``; it always
writes the 21 template columns in CSV, ordered by asset id, with no date filter
and no custom sort. The plan therefore reports honestly:

* ``filters``  camelCase keys that map 1:1 to that endpoint's query params
  (``categoryId`` -> ``category_id``, ``departmentId`` -> ``department_id``,
  plus ``keyword`` / ``status`` / ``region``);
* ``fields``   the 21-field set, or the subset the user asked for;
* ``sort``     requested sort (the endpoint cannot honour it -> unsupported);
* ``format``   ``csv`` or ``xlsx`` (the endpoint only streams CSV);
* ``supported`` false plus a ``reason`` whenever a requested aspect cannot be
  expressed with the existing endpoint — nothing is silently dropped.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import date
from typing import Any

from app.services.ai import intent, llm
from app.services.ai.intent import STATUS_LABELS
from app.services.ai.shaping import (
    FIELD_BY_KEY,
    FIELD_DEFINITIONS,
    FIELD_KEYS,
    HEADER_SYNONYMS,
)

logger = logging.getLogger(__name__)

ALL_FIELDS: list[dict[str, str]] = [
    {"key": item["key"], "label": item["label"]} for item in FIELD_DEFINITIONS
]

_FIELD_WORDS: list[tuple[str, str]] = []  # (alias, field_key), longest alias first
for _key in FIELD_KEYS:
    _aliases = {FIELD_BY_KEY[_key]["label"], _key, *HEADER_SYNONYMS.get(_key, ())}
    for _alias in _aliases:
        if _alias and len(_alias) >= 2:
            _FIELD_WORDS.append((_alias, _key))
_FIELD_WORDS.sort(key=lambda item: len(item[0]), reverse=True)

_FIELD_SUBSET_CUES = (
    "字段", "列", "只要", "只需要", "仅导出", "只导出", "仅包含", "只包含",
    "仅输出", "只输出", "仅要", "只保留", "仅保留",
)
_FIELD_LIST_SEPARATORS = re.compile(r"^[\s、,，/和及与]+$")
_NON_DEPARTMENT_WORDS = {
    "内部", "外部", "全部", "局部", "大部", "小部", "北部", "南部", "东部", "西部",
    "中部", "分部", "各部", "本部", "部门", "干部", "俱乐部", "部",
}
_DEPARTMENT_MENTION_RE = re.compile(r"[\u4e00-\u9fa5A-Za-z0-9]{1,10}(?:部门|中心|科室|部|处|科)")
_SORT_CUE_RE = re.compile(r"(?:按|根据|以)\s*([^\s，,。]{1,16}?)(?:排序|排列|从大到小|从小到大|由大到小|由小到大|从高到低|从低到高|升序|降序)")
_DESC_WORDS = ("降序", "从大到小", "由大到小", "从高到低", "由高到低", "倒序", "从多到少", "由多到少")
_ASC_WORDS = ("升序", "从小到大", "由小到大", "从低到高", "由低到高", "从少到多", "正序")
_REGION_PATTERNS = (
    re.compile(r"(?:地区|区域|所在地|城市)\s*(?:为|是|:)?\s*([\u4e00-\u9fa5A-Za-z0-9]{2,10})"),
    re.compile(r"([\u4e00-\u9fa5]{2,6})(?:地区|区域)"),
)
_CONTAINS_KEYWORD_RE = re.compile(r"(?:包含|含有|含)\s*([^\s，,。的]{1,30})")
_QUOTED_RE = re.compile(r"[\"“”'‘’「」『』《》]([^\"“”'‘’「」『』《》]{1,60})[\"“”'‘’「」『』《》]")
_FIELD_WORD_SET = {word for word, _ in _FIELD_WORDS}
_KEYWORD_NOISE = {"全部", "所有", "资产", "设备", "数据", "信息", "记录", "列表", "清单", "内容"}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip()


def _vocab_dicts(vocabulary: dict[str, Any] | None) -> tuple[dict[str, int], dict[str, int]]:
    """Accept ``{"departments": {name: id}}`` or plain name lists."""
    vocabulary = vocabulary or {}

    def _as_map(raw: Any) -> dict[str, int]:
        if isinstance(raw, dict):
            return {str(k): int(v) for k, v in raw.items() if k and isinstance(v, int)}
        if isinstance(raw, (list, tuple, set)):
            return {str(name): index + 1 for index, name in enumerate(raw) if name}
        return {}

    return _as_map(vocabulary.get("departments")), _as_map(vocabulary.get("categories"))


def _find_field_mentions(q: str) -> list[tuple[int, str]]:
    """Positions of field-name mentions (longest alias first, no overlaps)."""
    mentions: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for alias, key in _FIELD_WORDS:
        start = 0
        while True:
            index = q.find(alias, start)
            if index == -1:
                break
            end = index + len(alias)
            if not any(a < end and index < b for a, b in taken):
                mentions.append((index, key))
                taken.append((index, end))
            start = end
    mentions.sort()
    return mentions


def _detect_requested_fields(q: str, mentions: list[tuple[int, str]]) -> list[str] | None:
    """Return the requested subset of field keys, or ``None`` for the full set."""
    if not mentions:
        return None
    ordered: list[str] = []
    for _, key in mentions:
        if key not in ordered:
            ordered.append(key)

    has_cue = any(cue in q for cue in _FIELD_SUBSET_CUES)
    if has_cue:
        if set(ordered) == set(FIELD_KEYS):
            return None
        return ordered

    # A bare list like "导出资产编号、名称、购入价格的资产" (adjacent mentions + separators).
    if len(mentions) >= 2:
        for (start_a, key_a), (start_b, key_b) in zip(mentions, mentions[1:]):
            gap = q[start_a + len(_alias_for(key_a, q, start_a)) : start_b]
            if gap and _FIELD_LIST_SEPARATORS.match(gap) and key_a != key_b:
                if set(ordered) != set(FIELD_KEYS):
                    return ordered
    return None


def _alias_for(key: str, q: str, start: int) -> str:
    """Length of the mention at ``start`` (used to compute the separator gap)."""
    best = ""
    for alias, alias_key in _FIELD_WORDS:
        if alias_key == key and q.startswith(alias, start) and len(alias) > len(best):
            best = alias
    return best or key


def _detect_sort(q: str, mentions: list[tuple[int, str]]) -> tuple[list[dict[str, str]], bool]:
    """Return ``(sort, sort_requested)``."""
    match = _SORT_CUE_RE.search(q)
    requested = bool(match) or bool(re.search(r"排序|排列顺序|升序|降序", q))
    if not requested:
        return [], False
    if any(word in q for word in _DESC_WORDS):
        order = "desc"
    elif any(word in q for word in _ASC_WORDS):
        order = "asc"
    else:
        order = "asc"

    field_key: str | None = None
    if match:
        phrase = match.group(1)
        for _, key in _find_field_mentions(phrase):
            field_key = key
            break
    if field_key is None and mentions:
        field_key = mentions[0][1]
    if field_key is None:
        return [], True
    return [{"field": field_key, "order": order}], True


def _detect_format(q: str) -> tuple[str, bool]:
    if re.search(r"xlsx|xls|excel", q, re.IGNORECASE):
        return "xlsx", True
    if re.search(r"csv", q, re.IGNORECASE):
        return "csv", True
    return "csv", False


def _extract_keyword(q: str, parsed_params: dict[str, Any], mentions: list[tuple[int, str]]) -> str | None:
    quoted = _QUOTED_RE.search(q)
    if quoted and quoted.group(1).strip():
        return quoted.group(1).strip()[:60]
    keyword = parsed_params.get("keyword")
    if isinstance(keyword, str) and keyword.strip():
        return keyword.strip()[:60]
    match = _CONTAINS_KEYWORD_RE.search(q)
    if match:
        token = match.group(1).strip()
        if (
            token
            and token not in _KEYWORD_NOISE
            and token not in _FIELD_WORD_SET
            and not any(word in token for word in (parsed_params.get("departmentName") or "",))
        ):
            return token[:60]
    return None


def _detect_region(q: str) -> str | None:
    for pattern in _REGION_PATTERNS:
        match = pattern.search(q)
        if not match:
            continue
        token = _strip_token_noise(match.group(1))
        if token and token not in {"地区", "区域", "所在", "所在地区", "哪个", "哪些"}:
            return token[:50]
    return None


_LEADING_NOISE = (
    "请", "帮我", "导出", "导出所有", "查询", "筛选", "查看", "列出", "下载", "生成",
    "把", "所有", "全部", "要", "只", "仅", "按", "将", "的", "这些", "那些", "目前", "当前",
)


def _strip_token_noise(token: str) -> str:
    cleaned = token.strip()
    changed = True
    while changed and cleaned:
        changed = False
        for prefix in _LEADING_NOISE:
            if cleaned.startswith(prefix) and len(cleaned) > len(prefix):
                cleaned = cleaned[len(prefix) :]
                changed = True
                break
    return cleaned.rstrip("的")


def _detect_unknown_department(q: str, departments: dict[str, int]) -> str | None:
    """A department-looking token that is not in master data (honest refusal)."""
    if any(name in q for name in departments):
        # A known department is present; department-looking tokens are wording.
        return None
    for match in _DEPARTMENT_MENTION_RE.finditer(q):
        token = match.group(0)
        if q[match.end() : match.end() + 1] == "门":
            continue
        token = _strip_token_noise(token)
        if not token or token in _NON_DEPARTMENT_WORDS or token in {"部", "处", "科", "中心", "科室"}:
            continue
        if token in departments or any(name in token for name in departments):
            continue
        return token
    return None


def _explain(plan: dict[str, Any], reasons: list[str]) -> str:
    parts: list[str] = []
    field_count = len(plan["fields"])
    if field_count == len(ALL_FIELDS):
        parts.append("将导出全部 21 个字段的资产")
    else:
        labels = "、".join(item["label"] for item in plan["fields"])
        parts.append(f"期望只导出 {field_count} 个字段（{labels}）")

    filters = plan["filters"]
    filter_texts: list[str] = []
    if filters.get("departmentId") is not None:
        filter_texts.append(f"部门={plan.get('_departmentName') or filters['departmentId']}")
    if filters.get("categoryId") is not None:
        filter_texts.append(f"分类={plan.get('_categoryName') or filters['categoryId']}")
    if filters.get("status"):
        filter_texts.append(f"状态={STATUS_LABELS.get(filters['status'], filters['status'])}")
    if filters.get("region"):
        filter_texts.append(f"地区={filters['region']}")
    if filters.get("keyword"):
        filter_texts.append(f"关键词={filters['keyword']}")
    if filter_texts:
        parts.append("筛选条件：" + "、".join(filter_texts))
    else:
        parts.append("不做筛选")

    if plan["sort"]:
        order_text = "降序" if plan["sort"][0]["order"] == "desc" else "升序"
        field_label = FIELD_BY_KEY.get(plan["sort"][0]["field"], {}).get("label", plan["sort"][0]["field"])
        parts.append(f"期望按 {field_label} {order_text}排序")
    parts.append(f"输出格式期望为 {plan['format'].upper()}")
    text = "，".join(parts) + "。"
    if reasons:
        text += "无法用现有导出接口完全表达：" + "；".join(reasons) + "。"
    else:
        text += "现有导出接口（GET /assets/export）可直接执行该计划。"
    return text


def _finalize(plan: dict[str, Any], reasons: list[str]) -> dict[str, Any]:
    plan["supported"] = not reasons
    plan["reason"] = "；".join(reasons) if reasons else None
    plan["explanation"] = _explain(plan, reasons)
    plan.pop("_departmentName", None)
    plan.pop("_categoryName", None)
    return plan


def build_export_plan(
    instruction: str,
    *,
    vocabulary: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Rule-only export plan. See module docstring for the output contract."""
    q = _norm(instruction)
    departments, categories = _vocab_dicts(vocabulary)
    parsed = intent.parse_question(
        q,
        today=today,
        vocabulary={"departments": list(departments), "categories": list(categories)},
    )
    params = parsed.params
    reasons: list[str] = []
    filters: dict[str, Any] = {}

    # --- filters the existing export endpoint supports --------------------
    department_name = params.get("departmentName")
    if isinstance(department_name, str) and department_name in departments:
        filters["departmentId"] = departments[department_name]
    elif department_name is None:
        unknown = _detect_unknown_department(q, departments)
        if unknown:
            reasons.append(f"未找到部门「{unknown}」，无法按部门筛选")

    category_name = params.get("categoryName")
    if isinstance(category_name, str) and category_name in categories:
        filters["categoryId"] = categories[category_name]

    mentions = _find_field_mentions(q)
    keyword = _extract_keyword(q, params, mentions)
    if keyword:
        filters["keyword"] = keyword

    if "待报废" in q or "待处置" in q or "待审批" in q:
        reasons.append("「待报废/待审批」等流程状态无法用现有导出筛选表达")
    else:
        status = intent.detect_status(q)
        if status:
            filters["status"] = status

    region = _detect_region(q)
    if region:
        filters["region"] = region

    # --- fields -----------------------------------------------------------
    requested_fields = _detect_requested_fields(q, mentions)
    if requested_fields is not None:
        fields = [{"key": key, "label": FIELD_BY_KEY[key]["label"]} for key in requested_fields]
        reasons.append("现有导出接口（GET /assets/export）固定输出 21 列，不支持自定义列子集")
    else:
        fields = [dict(item) for item in ALL_FIELDS]

    # --- sort -------------------------------------------------------------
    sort, sort_requested = _detect_sort(q, mentions)
    if sort_requested:
        reasons.append("现有导出接口不支持指定排序（固定按资产 ID 升序输出）")

    # --- format -----------------------------------------------------------
    output_format, format_explicit = _detect_format(q)
    if output_format == "xlsx":
        reasons.append("现有导出接口仅支持 CSV 格式，不支持 XLSX")

    # --- time window ------------------------------------------------------
    window = intent.detect_window(q, today)
    if window.get("days") or window.get("startDate") or window.get("endDate") or window.get("window"):
        reasons.append("现有导出接口不支持按时间（如购入日期/创建时间）筛选")

    plan: dict[str, Any] = {
        "fields": fields,
        "filters": filters,
        "sort": sort,
        "format": output_format,
        "explanation": "",
        "matchedIntent": parsed.intent if parsed.intent != intent.UNKNOWN_INTENT else "export_assets",
        "supported": True,
        "reason": None,
    }
    if "departmentId" in filters:
        plan["_departmentName"] = department_name
    if "categoryId" in filters:
        plan["_categoryName"] = category_name
    return _finalize(plan, reasons)


# --------------------------------------------------------------------------- #
# Optional LLM enhancement (strictly validated, never trusted blindly)
# --------------------------------------------------------------------------- #
async def refine_plan_with_llm(
    instruction: str,
    plan: dict[str, Any],
    *,
    departments: dict[str, int],
    categories: dict[str, int],
    client: Any | None = None,
) -> dict[str, Any]:
    """Fill in filters the rules missed. Only the instruction + vocab names are sent."""
    if client is None or plan.get("filters"):
        return plan
    system = (
        "你是 IT 资产管理系统的导出条件解析器。只根据用户指令抽取筛选条件并输出 JSON："
        "{\"department\": 部门名或null, \"category\": 分类名或null, \"status\": in_use|idle|maintenance|retired|scrapped|null, "
        "\"region\": 地区或null, \"keyword\": 关键词或null, \"format\": \"csv\"|\"xlsx\"|null}。"
        "部门名与分类名必须从给定列表中选择，没有合适的就返回 null，不要编造。"
    )
    user = (
        f"可选部门：{list(departments) or '（无）'}\n"
        f"可选分类：{list(categories) or '（无）'}\n"
        f"用户指令：{instruction}\n\n只输出 JSON。"
    )
    data = await llm.ask_json(system, user, client=client)
    if not isinstance(data, dict):
        return plan

    reasons: list[str] = []
    if isinstance(plan.get("reason"), str) and plan["reason"]:
        reasons.extend(part for part in plan["reason"].split("；") if part)
    filters: dict[str, Any] = dict(plan.get("filters") or {})
    merged_any = False

    department = data.get("department")
    if isinstance(department, str) and department in departments and "departmentId" not in filters:
        filters["departmentId"] = departments[department]
        plan["_departmentName"] = department
        merged_any = True
    category = data.get("category")
    if isinstance(category, str) and category in categories and "categoryId" not in filters:
        filters["categoryId"] = categories[category]
        plan["_categoryName"] = category
        merged_any = True
    status = data.get("status")
    if isinstance(status, str) and status in STATUS_LABELS and "status" not in filters:
        filters["status"] = status
        merged_any = True
    region = data.get("region")
    if isinstance(region, str) and region.strip() and "region" not in filters:
        filters["region"] = region.strip()[:50]
        merged_any = True
    keyword = data.get("keyword")
    if isinstance(keyword, str) and keyword.strip() and "keyword" not in filters:
        filters["keyword"] = keyword.strip()[:60]
        merged_any = True
    output_format = data.get("format")
    if isinstance(output_format, str) and output_format.lower() in ("csv", "xlsx"):
        if output_format.lower() == "xlsx" and plan.get("format") != "xlsx":
            plan["format"] = "xlsx"
            message = "现有导出接口仅支持 CSV 格式，不支持 XLSX"
            if message not in reasons:
                reasons.append(message)
            merged_any = True

    if not merged_any:
        return plan
    plan["filters"] = filters
    return _finalize(plan, reasons)


async def plan_export(
    instruction: str,
    *,
    vocabulary: dict[str, Any] | None = None,
    client: Any | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Rule plan, optionally refined by an LLM when the rules found nothing."""
    plan = build_export_plan(instruction, vocabulary=vocabulary, today=today)
    if client is None or plan.get("filters"):
        return plan
    departments, categories = _vocab_dicts(vocabulary)
    try:
        return await refine_plan_with_llm(
            instruction, plan, departments=departments, categories=categories, client=client
        )
    except Exception as exc:  # pragma: no cover - LLM must never break the plan
        logger.warning("LLM 导出计划增强失败，回退到规则结果：%s", exc)
        return plan
