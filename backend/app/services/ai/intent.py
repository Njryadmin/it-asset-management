"""Chinese rule-based question parser for the semantic layer.

Pure functions only (no database, no network) so the parser is deterministic
and easy to unit test. The result is an :class:`IntentResult`:

* ``intent``      one of :data:`INTENT_DESCRIPTIONS` or ``"unknown"``
* ``params``      camelCase query parameters (time window, departmentName,
                  categoryName, status, keyword, days, idleDays, limit, ...)
* ``confidence``  0..1 (how specific the matched rule was)

``vocabulary`` (``{"departments": [...], "categories": [...]}``) is loaded from
the database by the caller; when it is omitted only generic patterns match.
An unrecognised question yields ``intent="unknown"`` with no params — the
caller answers with example questions and never invents data.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

# --------------------------------------------------------------------------- #
# Intent catalogue (also used as the LLM classification prompt)
# --------------------------------------------------------------------------- #
INTENT_DESCRIPTIONS: dict[str, str] = {
    "warranty_expiring": "保修/质保即将到期或已过保的资产",
    "maintenance_due": "维保计划到期、需要维保的资产",
    "idle_assets": "闲置或长期未使用的资产",
    "assets_by_department": "按部门统计资产数量、金额或人均",
    "asset_value": "资产总金额、原值或账面净值",
    "purchase_summary": "采购申请数量与金额汇总",
    "recent_changes": "最近的变更记录（谁改过什么）",
    "overdue_returns": "领用或调拨逾期未归还的资产",
    "stocktake_diff": "盘点差异（盘亏、位置变动）",
    "disposal_pending": "待审批的报废处置申请",
    "top_suppliers": "供应商采购金额排行",
    "count_by_status": "按状态分布统计资产数量",
    "search_assets": "查找某台或某些设备",
}

UNKNOWN_INTENT = "unknown"

STATUS_LABELS: dict[str, str] = {
    "in_use": "在用",
    "idle": "闲置",
    "maintenance": "维修中",
    "retired": "已退役",
    "scrapped": "已报废",
}

# 12 ready-to-use example questions returned by GET /ai/examples.
EXAMPLES: list[dict[str, str]] = [
    {"question": "有哪些资产快过保了？", "intent": "warranty_expiring"},
    {"question": "未来 30 天内需要维保的设备有哪些？", "intent": "maintenance_due"},
    {"question": "闲置超过 90 天的资产有哪些？", "intent": "idle_assets"},
    {"question": "各部门的资产数量和人均情况", "intent": "assets_by_department"},
    {"question": "目前资产总值是多少？", "intent": "asset_value"},
    {"question": "最近谁改过资产？", "intent": "recent_changes"},
    {"question": "有哪些逾期未归还的资产？", "intent": "overdue_returns"},
    {"question": "盘点差异有哪些？", "intent": "stocktake_diff"},
    {"question": "有哪些待审批的报废申请？", "intent": "disposal_pending"},
    {"question": "供应商采购额排名", "intent": "top_suppliers"},
    {"question": "各状态资产数量分布", "intent": "count_by_status"},
    {"question": "找一下资产编号为 ASSET-2026-000001 的设备", "intent": "search_assets"},
]


@dataclass(frozen=True)
class IntentResult:
    intent: str
    params: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0


# --------------------------------------------------------------------------- #
# Normalisation helpers
# --------------------------------------------------------------------------- #
def _norm(text: str) -> str:
    """NFKC (full-width -> half-width) and trim; case is preserved."""
    return unicodedata.normalize("NFKC", text or "").strip()


def _has(text: str, *words: str) -> bool:
    return any(word in text for word in words)


_CN_DIGITS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _to_int(token: str) -> int | None:
    token = token.strip()
    if token.isdigit():
        return int(token)
    if token == "半":
        return None
    if token in _CN_DIGITS:
        return _CN_DIGITS[token]
    if len(token) == 2 and token[0] == "十" and token[1] in _CN_DIGITS:
        return 10 + _CN_DIGITS[token[1]]
    return None


def _unit_to_days(value: int, unit: str) -> int | None:
    if unit in ("天", "日"):
        days = value
    elif unit in ("周", "星期"):
        days = value * 7
    elif unit in ("月", "个月"):
        days = value * 30
    elif unit == "年":
        days = value * 365
    else:
        return None
    if days <= 0:
        return None
    return min(days, 3650)


# --------------------------------------------------------------------------- #
# Parameter extraction
# --------------------------------------------------------------------------- #
_NUM_TOKEN = r"[0-9一二两三四五六七八九十]+"


def _parse_window(q: str, today: date) -> dict[str, Any]:
    """Extract a time window as ``window`` + ``days`` and/or ISO dates."""
    if _has(q, "今天", "今日"):
        return {"window": "today", "startDate": today.isoformat(), "endDate": today.isoformat()}
    if "昨天" in q:
        day = today - timedelta(days=1)
        return {"window": "yesterday", "startDate": day.isoformat(), "endDate": day.isoformat()}
    if _has(q, "本周", "这周", "这个星期", "本星期"):
        start = today - timedelta(days=today.weekday())
        return {"window": "this_week", "startDate": start.isoformat(), "endDate": today.isoformat()}
    if _has(q, "上周", "上星期"):
        start = today - timedelta(days=today.weekday() + 7)
        end = start + timedelta(days=6)
        return {"window": "last_week", "startDate": start.isoformat(), "endDate": end.isoformat()}
    if _has(q, "本月", "这个月", "当月"):
        return {
            "window": "this_month",
            "startDate": today.replace(day=1).isoformat(),
            "endDate": today.isoformat(),
        }
    if _has(q, "上月", "上个月"):
        end = today.replace(day=1) - timedelta(days=1)
        return {"window": "last_month", "startDate": end.replace(day=1).isoformat(), "endDate": end.isoformat()}
    if _has(q, "今年", "本年", "本年度"):
        return {
            "window": "this_year",
            "startDate": date(today.year, 1, 1).isoformat(),
            "endDate": today.isoformat(),
        }
    if "去年" in q:
        return {
            "window": "last_year",
            "startDate": date(today.year - 1, 1, 1).isoformat(),
            "endDate": date(today.year - 1, 12, 31).isoformat(),
        }
    if _has(q, "近半年", "最近半年", "过去半年"):
        return {
            "window": "last_180_days",
            "days": 180,
            "startDate": (today - timedelta(days=179)).isoformat(),
            "endDate": today.isoformat(),
        }
    if _has(q, "近一年", "最近一年", "过去一年"):
        return {
            "window": "last_365_days",
            "days": 365,
            "startDate": (today - timedelta(days=364)).isoformat(),
            "endDate": today.isoformat(),
        }

    recent = re.search(rf"(?:近|最近|过去)\s*({_NUM_TOKEN})\s*(天|日|周|星期|个月|月|年)", q)
    if recent:
        value = _to_int(recent.group(1))
        days = _unit_to_days(value, recent.group(2)) if value else None
        if days:
            return {
                "window": f"last_{days}_days",
                "days": days,
                "startDate": (today - timedelta(days=days - 1)).isoformat(),
                "endDate": today.isoformat(),
            }

    upcoming = re.search(rf"({_NUM_TOKEN})\s*(天|日|周|星期|个月|月)\s*(?:内|以内)", q)
    if upcoming:
        value = _to_int(upcoming.group(1))
        days = _unit_to_days(value, upcoming.group(2)) if value else None
        if days:
            return {"window": "in_days", "days": days}

    return {}


def _parse_idle_days(q: str) -> int | None:
    """Threshold for "闲置超过 N 天" style phrases."""
    match = re.search(r"(?:超过|大于|多于|满|至少|闲置了?|已经闲置)\s*(\d{1,4})\s*(?:天|日)", q)
    if match:
        return max(1, min(int(match.group(1)), 3650))
    match = re.search(r"(\d{1,4})\s*(?:天|日)\s*(?:以上|未用|没用|未使用|闲置)", q)
    if match:
        return max(1, min(int(match.group(1)), 3650))
    if _has(q, "长期未用", "长期没用", "长期闲置", "长期不用", "很久没用", "长时间没用"):
        return 90
    return None


_STATUS_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("scrapped", ("已报废", "报废", "已处置")),
    ("retired", ("已退役", "退役", "停用", "已停用")),
    ("maintenance", ("维修中", "报修", "送修", "维修", "维护中")),
    ("in_use", ("在用", "使用中", "已分配", "已领用", "领用中")),
    ("idle", ("闲置", "空闲", "未使用", "库存")),
)
_STATUS_ENUM_RE = re.compile(r"\b(in_use|idle|maintenance|retired|scrapped)\b", re.IGNORECASE)


def _parse_status(q: str) -> str | None:
    enum_match = _STATUS_ENUM_RE.search(q)
    if enum_match:
        return enum_match.group(1).lower()
    for code, words in _STATUS_WORDS:
        if _has(q, *words):
            return code
    return None


def _parse_department(q: str, vocabulary: dict[str, list[str]] | None) -> str | None:
    names = sorted(
        (n for n in (vocabulary or {}).get("departments", []) if n),
        key=len,
        reverse=True,
    )
    for name in names:
        if name in q:
            return name
        if name.endswith("部") and (name + "门") in q:
            return name
    return None


def _parse_category(q: str, vocabulary: dict[str, list[str]] | None) -> str | None:
    names = sorted(
        (n for n in (vocabulary or {}).get("categories", []) if n),
        key=len,
        reverse=True,
    )
    for name in names:
        if len(name) >= 2 and name in q:
            return name
    return None


_QUOTED_RE = re.compile(r"[\"“”'‘’「」『』《》]([^\"“”'‘’「」『』《》]{1,60})[\"“”'‘’「」『』《》]")
_KEYWORD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:序列号|资产编号|编号|型号|品牌|名称|名字|\bsn\b)\s*(?:为|是|:|=)?\s*([A-Za-z0-9][A-Za-z0-9\-_./]{1,60})",
        re.IGNORECASE,
    ),
    re.compile(r"(?:叫|名为|叫做)\s*([A-Za-z0-9\u4e00-\u9fa5\-_.]{1,40})"),
    re.compile(r"(?:找|查找|搜索|查询|查一下|查下)\s*(?:一下)?\s*([A-Za-z][A-Za-z0-9\-_.]{1,40})"),
    re.compile(r"([A-Za-z][A-Za-z0-9\-_.]{1,40})"),
)
_KEYWORD_STOPWORDS = {
    "top", "ai", "csv", "xlsx", "excel", "sn", "no", "id",
    "in_use", "idle", "maintenance", "retired", "scrapped",
}


def _parse_keyword(q: str) -> str | None:
    quoted = _QUOTED_RE.search(q)
    if quoted and quoted.group(1).strip():
        return quoted.group(1).strip()[:60]
    for pattern in _KEYWORD_PATTERNS:
        for match in pattern.finditer(q):
            token = match.group(1).strip().rstrip(".,;")
            if len(token) < 2 or token.lower() in _KEYWORD_STOPWORDS:
                continue
            return token[:60]
    return None


def _parse_limit(q: str) -> int | None:
    match = re.search(r"(?:前|top|TOP|Top)\s*(\d{1,3})", q)
    if not match:
        match = re.search(r"(\d{1,3})\s*(?:名|强)", q)
    if not match:
        return None
    value = int(match.group(1))
    return max(1, min(value, 50))


# --------------------------------------------------------------------------- #
# Intent rules
# --------------------------------------------------------------------------- #
def _detect(
    q: str,
    *,
    department: str | None,
    keyword: str | None,
    idle_days: int | None,
) -> tuple[str, float, dict[str, Any]]:
    extra: dict[str, Any] = {}

    # 1) 逾期未归还
    if _has(q, "逾期未还", "逾期未归还", "超期未还", "超期未归还", "到期未还", "未归还", "未还", "逾期", "超期"):
        specific = _has(q, "逾期未还", "逾期未归还", "超期未还", "超期未归还", "到期未还", "未归还")
        return "overdue_returns", (0.95 if specific else 0.85), extra

    # 2) 保修 / 过保
    if _has(
        q, "过保", "保修到期", "保修过期", "保修期到期", "质保到期", "质保过期",
        "质保期到期", "保修快到期", "保修要到期", "快过保", "质保期快",
    ):
        if _has(q, "已过保", "已经过保", "已过期", "已到期", "过保了"):
            extra["expiredOnly"] = True
        return "warranty_expiring", 0.95, extra

    # 3) 维保到期
    if _has(
        q, "维保到期", "维保计划", "维保提醒", "待维保", "该维保", "需要维保",
        "需要维护", "待维护", "保养到期", "维护到期", "下次维保", "维保即将",
    ):
        return "maintenance_due", 0.95, extra
    if _has(q, "维保", "保养") and _has(q, "到期", "计划", "提醒", "需要", "该"):
        return "maintenance_due", 0.85, extra

    # 4) 待报废审批
    if _has(q, "待报废", "报废审批", "报废申请", "报废处置", "待审批报废", "处置审批", "待处置", "报废待审"):
        return "disposal_pending", 0.95, extra
    if "报废" in q and _has(q, "待", "审批", "申请"):
        return "disposal_pending", 0.85, extra

    # 5) 盘点差异
    if _has(q, "盘点差异", "盘点异常", "盘亏", "盘盈", "差异资产", "盘点结果", "盘点"):
        return "stocktake_diff", 0.9, extra

    # 6) 闲置资产
    if _has(q, "闲置", "长期未用", "长期没用", "长时间没用", "未使用", "空闲", "吃灰", "没人用", "无人使用", "没用过", "长期不用"):
        if idle_days is not None:
            extra["idleDays"] = idle_days
        return "idle_assets", 0.92, extra

    # 7) 供应商采购额
    if "供应商" in q and _has(q, "采购", "金额", "排行", "排名", "最多", "最高", "top", "前"):
        return "top_suppliers", 0.9, extra
    if _has(q, "供应商采购额", "供应商排行", "供应商排名", "供应商采购金额"):
        return "top_suppliers", 0.9, extra

    # 8) 采购汇总
    if _has(q, "采购申请", "采购金额", "采购汇总", "采购总额", "采购情况", "采购统计", "采购花费", "采购预算", "申请金额", "申请汇总"):
        return "purchase_summary", 0.92, extra
    if "采购" in q and _has(q, "金额", "汇总", "总额", "统计", "情况", "花费", "总价", "多少"):
        return "purchase_summary", 0.85, extra

    # 9) 最近变更
    if _has(
        q, "最近变更", "最近改动", "谁改过", "谁修改", "谁动过", "谁操作", "谁改的",
        "变更记录", "操作记录", "修改记录", "改动记录", "变更历史", "操作历史",
        "最近操作", "更新记录", "最近谁", "改过",
    ):
        return "recent_changes", 0.92, extra

    # 10) 部门资产
    if _has(q, "人均", "各部门", "每个部门", "按部门", "部门分布", "哪个部门", "哪些部门", "部门汇总") or (
        "部门" in q and _has(q, "资产", "设备", "分布", "多少", "数量", "汇总", "统计", "各")
    ):
        return "assets_by_department", 0.9, extra
    if (
        department is not None
        and _has(q, "资产", "设备", "多少", "数量", "分布", "统计")
        and not _has(q, "找", "搜索", "查询", "查一下")
    ):
        return "assets_by_department", 0.8, extra

    # 10b) 带具体设备关键词（如 “ThinkPad 有多少台”）先按查找设备处理
    if keyword is not None and not ("状态" in q and _has(q, "分布", "统计", "各")):
        return "search_assets", 0.8, extra

    # 11) 资产金额
    if _has(
        q, "资产金额", "资产总值", "总价值", "资产价值", "资产原值", "资产净值", "资产总额",
        "资产总金额", "值多少钱", "多少钱的资产", "总资产", "原值", "净值", "账面价值",
    ) or ("资产" in q and _has(q, "金额", "价值")):
        extra["valueMode"] = "net" if _has(q, "净值", "账面", "折旧") else "gross"
        return "asset_value", 0.9, extra

    # 12) 状态分布 / 总量
    if ("状态" in q and _has(q, "分布", "统计", "各", "数量", "多少")) or _has(
        q, "状态分布", "各状态", "状态统计", "多少台", "有多少", "数量", "分布", "总数", "总量"
    ):
        return "count_by_status", 0.88, extra

    # 13) 查找设备
    if _has(
        q, "找", "查找", "搜索", "查询", "查一下", "查下", "哪台", "谁在用", "谁用",
        "谁的", "序列号", "资产编号", "叫什么", "名称是", "型号是", "品牌是",
    ) or keyword:
        return "search_assets", 0.85, extra

    return UNKNOWN_INTENT, 0.0, extra


# --------------------------------------------------------------------------- #
# Public entry points
# --------------------------------------------------------------------------- #
def detect_status(text: str) -> str | None:
    """Asset status mentioned in free text (``in_use``/``idle``/... or ``None``)."""
    return _parse_status(_norm(text))


def detect_keyword(text: str) -> str | None:
    """Device keyword mentioned in free text (quoted text, code, latin token)."""
    return _parse_keyword(_norm(text))


def detect_window(text: str, today: date | None = None) -> dict[str, Any]:
    """Time window mentioned in free text (same shape as ``params`` window keys)."""
    return _parse_window(_norm(text), today or date.today())


def parse_question(
    question: str,
    *,
    today: date | None = None,
    vocabulary: dict[str, list[str]] | None = None,
) -> IntentResult:
    """Parse a Chinese question into ``intent`` + ``params`` (rule engine only)."""
    q = _norm(question)
    if not q:
        return IntentResult(UNKNOWN_INTENT, {}, 0.0)

    reference = today or date.today()
    window = _parse_window(q, reference)
    idle_days = _parse_idle_days(q)
    status = _parse_status(q)
    department = _parse_department(q, vocabulary)
    category = _parse_category(q, vocabulary)
    keyword = _parse_keyword(q)
    limit = _parse_limit(q)

    intent, confidence, extra = _detect(
        q, department=department, keyword=keyword, idle_days=idle_days
    )
    if intent == UNKNOWN_INTENT:
        return IntentResult(UNKNOWN_INTENT, {}, 0.0)

    # "30天内过保" (upcoming) is a window; "近30天" is a look-back window.
    params: dict[str, Any] = {}
    params.update(window)
    params.update(extra)
    if department is not None:
        params["departmentName"] = department
    if category is not None:
        params["categoryName"] = category
    if status is not None and intent != "idle_assets":
        params["status"] = status
    if keyword is not None:
        params["keyword"] = keyword
    if limit is not None:
        params["limit"] = limit

    # Drop keys that are meaningless for a specific intent to keep params honest.
    if intent == "idle_assets":
        params.pop("status", None)
    if not params.get("departmentName"):
        params.pop("departmentName", None)
    if not params.get("categoryName"):
        params.pop("categoryName", None)

    return IntentResult(intent, params, confidence)
