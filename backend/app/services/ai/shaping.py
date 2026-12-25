"""AI shaping for asset import: parse, map, normalise, de-duplicate.

The system field keys are **camelCase** and identical everywhere: in
``fields[].key``, as values of the ``mapping`` (源表头 -> 字段键), and as keys of
each row's ``values`` / ``normalized`` objects. Their Chinese labels are exactly
the 21 columns of ``GET /assets/template`` (see ``assets._CSV_HEADER``), so a
normalised row can be written back to that CSV and handed to the existing
``POST /assets/import`` implementation unchanged (partial success + error list).

Nothing here writes to the database: the caller supplies master data
(``MasterData``) and the existing-code/serial sets, and ``POST /ai/import/commit``
reuses the regular import endpoint for validation and persistence.
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import PermissionContext, department_scope_ids
from app.models import Asset, Category, Department, Supplier, User
from app.services.ai import llm

logger = logging.getLogger(__name__)

MAX_IMPORT_ROWS = 5000

# --------------------------------------------------------------------------- #
# System field registry — mirrors assets._CSV_HEADER (21 columns, same order)
# --------------------------------------------------------------------------- #
FIELD_DEFINITIONS: list[dict[str, Any]] = [
    {"key": "assetCode", "label": "资产编号", "required": True},
    {"key": "name", "label": "名称", "required": True},
    {"key": "serialNumber", "label": "序列号", "required": False},
    {"key": "categoryName", "label": "分类名称", "required": True},
    {"key": "supplierName", "label": "供应商名称", "required": False},
    {"key": "departmentName", "label": "部门名称", "required": False},
    {"key": "assignedToName", "label": "使用人", "required": False},
    {"key": "status", "label": "状态", "required": False},
    {"key": "purchaseDate", "label": "购入日期", "required": False},
    {"key": "purchasePrice", "label": "购入价格", "required": False},
    {"key": "warrantyExpireDate", "label": "保修期至", "required": False},
    {"key": "description", "label": "描述", "required": False},
    {"key": "specs", "label": "规格参数", "required": False},
    {"key": "region", "label": "地区", "required": False},
    {"key": "brand", "label": "品牌", "required": False},
    {"key": "model", "label": "型号", "required": False},
    {"key": "location", "label": "存放地点", "required": False},
    {"key": "importanceLevel", "label": "重要程度", "required": False},
    {"key": "depreciationYears", "label": "折旧年限", "required": False},
    {"key": "depreciationMethod", "label": "折旧方法", "required": False},
    {"key": "salvageRate", "label": "残值率", "required": False},
]
FIELD_BY_KEY: dict[str, dict[str, Any]] = {item["key"]: item for item in FIELD_DEFINITIONS}
FIELD_BY_LABEL: dict[str, dict[str, Any]] = {item["label"]: item for item in FIELD_DEFINITIONS}
FIELD_KEYS: list[str] = [item["key"] for item in FIELD_DEFINITIONS]
REQUIRED_FIELD_KEYS: list[str] = [item["key"] for item in FIELD_DEFINITIONS if item["required"]]

# Source header synonyms per system field key (Chinese labels + common English).
HEADER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "assetCode": (
        "资产编号", "资产编码", "资产号", "资产代码", "编号", "编码", "assetCode", "asset_code",
        "assetcode", "code", "asset id",
    ),
    "name": (
        "名称", "资产名称", "设备名称", "物品名称", "品名", "name", "assetName", "asset_name",
        "computer name", "device name", "equipment name",
    ),
    "serialNumber": (
        "序列号", "序列编号", "sn", "sn号", "sn码", "serialNumber", "serial_number", "serialnumber",
        "serial",
    ),
    "categoryName": (
        "分类名称", "分类", "资产分类", "分类名", "类别", "类型", "category", "categoryName",
        "category_name",
    ),
    "supplierName": (
        "供应商名称", "供应商", "供应商名", "供货商", "供货单位", "厂商", "supplier", "supplierName",
        "supplier_name", "vendor", "vendor name",
    ),
    "departmentName": (
        "部门名称", "部门", "部门名", "所属部门", "使用部门", "department", "departmentName",
        "department_name", "user department", "department name",
    ),
    "assignedToName": (
        "使用人", "使用人姓名", "领用人", "责任人", "负责人", "持有人", "用户", "assignedTo",
        "assigned_to", "assignedto", "user", "owner", "latest user", "assigned user", "user name",
    ),
    "status": ("状态", "资产状态", "status", "asset status", "current status", "in store"),
    "purchaseDate": (
        "购入日期", "购买日期", "采购日期", "购置日期", "入账日期", "purchaseDate", "purchase_date",
        "purchasedate", "buyDate", "purchase date", "date acquired", "acquired date",
        "acquisition date", "date of acquisition",
    ),
    "purchasePrice": (
        "购入价格", "购买价格", "采购价格", "购入金额", "采购金额", "金额", "价格", "原值",
        "purchasePrice", "purchase_price", "purchaseprice", "price",
    ),
    "warrantyExpireDate": (
        "保修期至", "保修到期日", "保修截止日期", "保修到期", "质保期至", "质保到期日", "保修期",
        "warrantyExpireDate", "warranty_expire_date", "warranty", "warranty expiry",
        "warranty end date", "warranty expiration date",
    ),
    "description": (
        "描述", "资产描述", "备注", "说明", "description", "remark", "remarks", "notes",
    ),
    "specs": ("规格参数", "规格", "配置", "参数", "specs", "specification"),
    "region": ("地区", "区域", "所在地", "城市", "region"),
    "brand": ("品牌", "厂商品牌", "brand"),
    "model": ("型号", "规格型号", "设备型号", "model"),
    "location": ("存放地点", "存放位置", "位置", "地点", "保管地点", "location"),
    "importanceLevel": (
        "重要程度", "重要级别", "重要等级", "重要度", "importanceLevel", "importance_level",
        "importance",
    ),
    "depreciationYears": (
        "折旧年限", "使用年限", "年限", "depreciationYears", "depreciation_years",
    ),
    "depreciationMethod": (
        "折旧方法", "折旧方式", "depreciationMethod", "depreciation_method",
    ),
    "salvageRate": ("残值率", "残值比例", "残值", "salvageRate", "salvage_rate"),
}

_HEADER_STRIP_RE = re.compile(r"[\s_\-*()（）:：/\\、,，.。\[\]【】]+")
_HEADER_NOISE = ("必填", "选填", "required", "optional")


def _norm_header(text: Any) -> str:
    """Normalise a header/synonym for comparison (NFKC, lower, no punctuation)."""
    raw = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    raw = _HEADER_STRIP_RE.sub("", raw)
    for noise in _HEADER_NOISE:
        raw = raw.replace(noise, "")
    return raw


_SYNONYM_INDEX: dict[str, str] = {}
for _key, _synonyms in HEADER_SYNONYMS.items():
    for _alias in (_key, FIELD_BY_KEY[_key]["label"], *_synonyms):
        _norm = _norm_header(_alias)
        if _norm and _norm not in _SYNONYM_INDEX:
            _SYNONYM_INDEX[_norm] = _key


# --------------------------------------------------------------------------- #
# Header mapping (synonyms + containment + difflib)
# --------------------------------------------------------------------------- #
def map_headers(headers: list[str]) -> tuple[dict[str, str], list[str]]:
    """Map source headers onto system field keys.

    Returns ``(mapping, unmapped)`` where ``mapping`` is ``{源表头: 字段键}``.
    A field key is assigned at most once (first matching header wins).
    """
    mapping: dict[str, str] = {}
    taken: set[str] = set()
    pending: list[str] = []

    for header in headers:
        norm = _norm_header(header)
        if not norm:
            pending.append(header)
            continue
        key = _SYNONYM_INDEX.get(norm)
        if key is not None and key not in taken:
            mapping[header] = key
            taken.add(key)
        else:
            pending.append(header)

    still_unmapped: list[str] = []
    for header in pending:
        if not _norm_header(header):
            still_unmapped.append(header)
            continue
        norm = _norm_header(header)
        best_key: str | None = None
        best_len = 0
        for alias, key in _SYNONYM_INDEX.items():
            if key in taken or len(alias) < 2:
                continue
            # Only "alias contained in header" is a safe containment signal
            # (e.g. 购入价格(元) -> 购入价格); the reverse direction misfires on
            # short generic headers such as 编号.
            if alias in norm and len(alias) > best_len:
                best_key, best_len = key, len(alias)
        if best_key is not None:
            mapping[header] = best_key
            taken.add(best_key)
            continue
        candidates = [alias for alias, key in _SYNONYM_INDEX.items() if key not in taken and len(alias) >= 2]
        match = difflib.get_close_matches(norm, candidates, n=1, cutoff=0.75)
        if match:
            key = _SYNONYM_INDEX[match[0]]
            if key not in taken:
                mapping[header] = key
                taken.add(key)
                continue
        still_unmapped.append(header)

    return mapping, still_unmapped


async def refine_mapping_with_llm(
    headers: list[str],
    *,
    available_fields: list[str],
    client: Any | None = None,
) -> dict[str, str]:
    """Ask the model to map leftover headers. Only header texts are sent."""
    wanted = [key for key in available_fields if key in FIELD_BY_KEY]
    if not headers or not wanted:
        return {}
    catalog = "\n".join(f"- {key}: {FIELD_BY_KEY[key]['label']}" for key in wanted)
    system = (
        "你是数据导入助手，负责把用户表格的表头映射到系统字段键。只输出 JSON："
        "{\"mapping\": {\"<表头原文>\": \"<字段键>\"}}。无法确定的表头不要出现在结果里，不要编造字段键。"
    )
    user = (
        f"可选系统字段：\n{catalog}\n\n"
        f"表头列表：{json.dumps(headers, ensure_ascii=False)}\n\n只输出 JSON。"
    )
    data = await llm.ask_json(system, user, client=client)
    if not isinstance(data, dict):
        return {}
    raw = data.get("mapping")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, str] = {}
    used: set[str] = set()
    for header, key in raw.items():
        if header in headers and isinstance(key, str) and key in wanted and key not in used:
            result[header] = key
            used.add(key)
    return result


# --------------------------------------------------------------------------- #
# Value normalisation
# --------------------------------------------------------------------------- #
_FULLWIDTH_MAP = str.maketrans("０１２３４５６７８９．，－＋", "0123456789.,-+")
_CURRENCY_RE = re.compile(r"(人民币|rmb|cny|元|圆)", re.IGNORECASE)


def clean_text(raw: Any) -> str:
    """NFKC, trim and collapse inner whitespace."""
    if raw is None:
        return ""
    text = unicodedata.normalize("NFKC", str(raw)).strip()
    return re.sub(r"\s+", " ", text)


def normalize_token(raw: Any) -> str:
    """Case/space-insensitive key used for master-data and enum matching."""
    return re.sub(r"\s+", "", clean_text(raw)).lower()


def parse_date(raw: Any) -> date:
    """Parse a date cell in common Chinese/Excel formats. Raises ``ValueError``."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if 20000 <= float(raw) <= 80000:  # Excel serial date
            return date(1899, 12, 30) + timedelta(days=int(float(raw)))
        raise ValueError("无效日期")
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not text:
        raise ValueError("空日期")
    text = re.split(r"[ T]", text)[0]
    text = (
        text.replace("年", "-")
        .replace("月", "-")
        .replace("日", "")
        .replace("/", "-")
        .replace(".", "-")
        .strip("-")
    )
    parts = [part for part in text.split("-") if part != ""]
    if len(parts) == 1 and len(parts[0]) == 8 and parts[0].isdigit():
        parts = [parts[0][:4], parts[0][4:6], parts[0][6:8]]
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError("无效日期")
    year, month, day = (int(part) for part in parts)
    if year < 100:
        year += 2000
    return date(year, month, day)


def parse_money(raw: Any) -> Decimal:
    """Parse a money/percentage cell (handles ￥, 元, thousands separators)."""
    if isinstance(raw, bool):
        raise ValueError("无效金额")
    if isinstance(raw, (int, float, Decimal)):
        value = Decimal(str(raw))
    else:
        text = unicodedata.normalize("NFKC", str(raw or "")).strip().translate(_FULLWIDTH_MAP)
        if not text:
            raise ValueError("空金额")
        text = text.replace("¥", "").replace("￥", "").replace("$", "").replace("€", "")
        text = _CURRENCY_RE.sub("", text)
        text = re.sub(r"[,\s，]", "", text)
        if not text:
            raise ValueError("空金额")
        try:
            value = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError("无效金额") from exc
    if not value.is_finite() or value < 0:
        raise ValueError("无效金额")
    try:
        value = value.quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError("金额过大") from exc
    if value >= Decimal("1000000000000"):
        raise ValueError("金额过大")
    return value


_STATUS_MAP: dict[str, str] = {
    "in_use": "in_use", "inuse": "in_use", "在用": "in_use", "使用中": "in_use",
    "已分配": "in_use", "已领用": "in_use", "领用中": "in_use",
    "active": "in_use", "assigned": "in_use", "inservice": "in_use",
    "idle": "idle", "闲置": "idle", "空闲": "idle", "未使用": "idle", "库存": "idle",
    "instock": "idle", "instore": "idle", "spare": "idle", "available": "idle",
    "unassigned": "idle",
    "maintenance": "maintenance", "维修": "maintenance", "维修中": "maintenance",
    "报修": "maintenance", "送修": "maintenance", "维护中": "maintenance",
    "broken": "maintenance", "repair": "maintenance", "underrepair": "maintenance",
    "faulty": "maintenance", "damaged": "maintenance",
    "retired": "retired", "已退役": "retired", "退役": "retired", "停用": "retired",
    "已停用": "retired", "decommissioned": "retired", "outofservice": "retired",
    "scrapped": "scrapped", "已报废": "scrapped", "报废": "scrapped", "已处置": "scrapped",
    "disposed": "scrapped", "disposal": "scrapped", "writtenoff": "scrapped",
}
_IMPORTANCE_MAP: dict[str, str] = {
    "critical": "critical", "关键": "critical", "非常重要": "critical",
    "important": "important", "重要": "important",
    "normal": "normal", "普通": "normal", "一般": "normal", "正常": "normal",
    "low": "low", "低": "low", "不重要": "low",
}
_DEPRECIATION_METHOD_MAP: dict[str, str] = {
    "straight-line": "straight-line", "straightline": "straight-line", "直线法": "straight-line",
    "年限平均法": "straight-line", "平均年限法": "straight-line",
    "declining-balance": "declining-balance", "decliningbalance": "declining-balance",
    "双倍余额递减法": "declining-balance", "余额递减法": "declining-balance",
    "加速折旧法": "declining-balance",
}


def normalize_status(raw: Any) -> str | None:
    return _STATUS_MAP.get(normalize_token(raw))


def normalize_importance(raw: Any) -> str | None:
    return _IMPORTANCE_MAP.get(normalize_token(raw))


def normalize_depreciation_method(raw: Any) -> str | None:
    return _DEPRECIATION_METHOD_MAP.get(normalize_token(raw))


# --------------------------------------------------------------------------- #
# Value-domain guard for automatic mapping
# --------------------------------------------------------------------------- #
_VALUE_GUARD_SAMPLE = 200
_VALUE_GUARD_MIN_RATIO = 0.6


def _valid_date(raw: Any) -> bool:
    try:
        parse_date(raw)
    except ValueError:
        return False
    return True


def _valid_money(raw: Any) -> bool:
    try:
        parse_money(raw)
    except ValueError:
        return False
    return True


def _valid_years(raw: Any) -> bool:
    text = clean_text(raw)
    return text.isdigit() and 1 <= int(text) <= 50


# 强格式字段：自动映射后必须用列里的实际值验证，否则表头相似就会误配
# （例如 "Purchase/Lease" 会被相似度匹配成「购入日期」，值却是 Purchase / Lease）。
_TYPED_FIELD_VALIDATORS: dict[str, tuple[Callable[[Any], bool], str]] = {
    "purchaseDate": (_valid_date, "日期"),
    "warrantyExpireDate": (_valid_date, "日期"),
    "purchasePrice": (_valid_money, "金额"),
    "salvageRate": (_valid_money, "数字"),
    "depreciationYears": (_valid_years, "年限"),
    "status": (lambda raw: normalize_status(raw) is not None, "状态"),
    "importanceLevel": (lambda raw: normalize_importance(raw) is not None, "重要程度"),
    "depreciationMethod": (
        lambda raw: normalize_depreciation_method(raw) is not None,
        "折旧方法",
    ),
}


def drop_invalid_mappings(
    source_rows: list[tuple[int, dict[str, Any]]],
    mapping: dict[str, str],
) -> tuple[dict[str, str], dict[str, str]]:
    """Drop auto mappings whose column values cannot be the mapped type.

    Returns ``(kept_mapping, dropped)`` where ``dropped`` maps the source header
    to a human-readable reason. Only non-empty cells are judged; an entirely
    empty column is kept (it cannot produce errors and the user may remap it).
    """
    kept: dict[str, str] = {}
    dropped: dict[str, str] = {}
    for header, field_key in mapping.items():
        validator_entry = _TYPED_FIELD_VALIDATORS.get(field_key)
        if validator_entry is None:
            kept[header] = field_key
            continue
        validator, type_label = validator_entry
        values = [
            clean_text(raw.get(header, ""))
            for _row_number, raw in source_rows[:_VALUE_GUARD_SAMPLE]
        ]
        values = [text for text in values if text]
        if not values:
            kept[header] = field_key
            continue
        invalid = sum(1 for text in values if not validator(text))
        if invalid / len(values) >= _VALUE_GUARD_MIN_RATIO:
            dropped[header] = (
                f"该列 {invalid}/{len(values)} 个值不是有效的{type_label}，已取消自动映射（可手工指定）"
            )
        else:
            kept[header] = field_key
    return kept, dropped


def match_master_name(raw: Any, choices: dict[str, int]) -> tuple[str | None, int | None]:
    """Align a free-text name to existing master data: ``(canonical_name, id)``."""
    if not choices:
        return None, None
    token = normalize_token(raw)
    if not token:
        return None, None
    by_token = {normalize_token(name): name for name in choices}
    if token in by_token:
        canonical = by_token[token]
        return canonical, choices[canonical]
    matches = difflib.get_close_matches(token, list(by_token), n=1, cutoff=0.75)
    if matches:
        canonical = by_token[matches[0]]
        return canonical, choices[canonical]
    return None, None


# --------------------------------------------------------------------------- #
# File parsing (CSV / XLSX)
# --------------------------------------------------------------------------- #
@dataclass
class ParsedSheet:
    sheet: str
    headers: list[str]
    rows: list[tuple[int, dict[str, Any]]]  # (1-based row number, {header: cell text})


def _decode_csv(content: bytes) -> str:
    for encoding in ("utf-8-sig", "gbk"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 文件编码无法识别，请使用 UTF-8 或 GBK 编码")


def _unique_headers(raw_headers: list[str]) -> list[str]:
    headers: list[str] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(raw_headers):
        base = clean_text(raw) or f"列{index + 1}"
        if base in seen:
            seen[base] += 1
            headers.append(f"{base}({seen[base]})")
        else:
            seen[base] = 1
            headers.append(base)
    return headers


def _cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_csv(content: bytes) -> ParsedSheet:
    text = _decode_csv(content)
    reader = csv.reader(io.StringIO(text))
    header_row: list[str] | None = None
    header_number = 1
    data: list[tuple[int, list[str]]] = []
    for index, row in enumerate(reader, start=1):
        if header_row is None:
            if any((cell or "").strip() for cell in row):
                header_row = row
                header_number = index
            continue
        if any((cell or "").strip() for cell in row):
            data.append((index, row))
    if header_row is None:
        raise ValueError("CSV 文件为空或没有表头")
    headers = _unique_headers(header_row)
    rows: list[tuple[int, dict[str, Any]]] = []
    for row_number, cells in data:
        values = {
            header: (cells[i].strip() if i < len(cells) and cells[i] is not None else "")
            for i, header in enumerate(headers)
        }
        rows.append((row_number, values))
    return ParsedSheet(sheet="CSV", headers=headers, rows=rows)


def _parse_xlsx(content: bytes) -> ParsedSheet:
    try:
        from openpyxl import load_workbook
    except Exception as exc:  # pragma: no cover - openpyxl is a hard dependency
        raise ValueError("服务器未安装 openpyxl，无法解析 XLSX 文件") from exc
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("无法解析 XLSX 文件，请确认文件未损坏") from exc
    try:
        sheet_name = workbook.sheetnames[0] if workbook.sheetnames else "Sheet1"
        worksheet = workbook[sheet_name]
        headers: list[str] | None = None
        rows: list[tuple[int, dict[str, Any]]] = []
        for row_number, cells in enumerate(worksheet.iter_rows(values_only=True), start=1):
            texts = [_cell_to_text(cell) for cell in cells]
            if headers is None:
                if any(text for text in texts):
                    headers = _unique_headers(texts)
                continue
            if any(text for text in texts):
                values = {
                    header: (texts[i] if i < len(texts) else "")
                    for i, header in enumerate(headers)
                }
                rows.append((row_number, values))
        if headers is None:
            raise ValueError("XLSX 文件中没有找到表头")
        return ParsedSheet(sheet=sheet_name, headers=headers, rows=rows)
    finally:
        try:
            workbook.close()
        except Exception:  # pragma: no cover
            pass


def parse_tabular_file(filename: str, content: bytes) -> ParsedSheet:
    """Parse a CSV (UTF-8/GBK) or XLSX upload into headers + raw rows."""
    lowered = (filename or "").lower()
    if lowered.endswith(".csv"):
        return _parse_csv(content)
    if lowered.endswith(".xlsx"):
        return _parse_xlsx(content)
    raise ValueError("仅支持 CSV 或 XLSX 文件")


# --------------------------------------------------------------------------- #
# Master data + existing keys
# --------------------------------------------------------------------------- #
@dataclass
class MasterData:
    categories: dict[str, int] = field(default_factory=dict)
    suppliers: dict[str, int] = field(default_factory=dict)
    departments: dict[str, int] = field(default_factory=dict)
    users: dict[str, int] = field(default_factory=dict)
    allowed_departments: set[int] | None = None


async def load_master_data(db: AsyncSession, ctx: PermissionContext) -> MasterData:
    """Load master data (names -> ids) and the caller's allowed department ids."""
    categories = {c.name: c.id for c in (await db.execute(select(Category))).scalars().all()}
    suppliers = {s.name: s.id for s in (await db.execute(select(Supplier))).scalars().all()}
    departments = {d.name: d.id for d in (await db.execute(select(Department))).scalars().all()}
    users: dict[str, int] = {}
    for user in (
        await db.execute(select(User).where(User.deleted_at.is_(None)))
    ).scalars().all():
        users[user.username] = user.id
        if user.full_name:
            users.setdefault(user.full_name, user.id)
    allowed: set[int] | None = None
    if not ctx.unrestricted:
        allowed = set(await department_scope_ids(db, ctx.department_ids))
    return MasterData(
        categories=categories,
        suppliers=suppliers,
        departments=departments,
        users=users,
        allowed_departments=allowed,
    )


async def load_existing_keys(db: AsyncSession) -> tuple[set[str], set[str]]:
    """Existing asset codes and serial numbers (including soft-deleted rows,
    because both columns carry a database-wide UNIQUE constraint)."""
    try:
        code_rows = (
            await db.execute(
                select(Asset.asset_code), execution_options={"include_deleted": True}
            )
        ).all()
        serial_rows = (
            await db.execute(
                select(Asset.serial_number).where(Asset.serial_number.isnot(None)),
                execution_options={"include_deleted": True},
            )
        ).all()
    except TypeError:  # pragma: no cover - a fake session in tests may not take kwargs
        code_rows = (await db.execute(select(Asset.asset_code))).all()
        serial_rows = (
            await db.execute(select(Asset.serial_number).where(Asset.serial_number.isnot(None)))
        ).all()
    codes = {row[0] for row in code_rows if row[0]}
    serials = {row[0] for row in serial_rows if row[0]}
    return codes, serials


# --------------------------------------------------------------------------- #
# Row analysis
# --------------------------------------------------------------------------- #
_TEXT_FIELDS = ("description", "specs", "region", "brand", "model", "location")


def _issue(field_key: str, level: str, message: str) -> dict[str, str]:
    return {"field": field_key, "level": level, "message": message}


def analyze_sheet(
    source_rows: list[tuple[int, dict[str, Any]]],
    mapping: dict[str, str],
    master: MasterData,
    existing_codes: set[str],
    existing_serials: set[str],
    defaults: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Normalise every row and flag errors / warnings / duplicates.

    ``defaults`` supplies per-field fallback values (system field key -> text)
    used whenever the row has no value for that field — e.g. a default category
    for sheets that have no category column at all.

    Returns ``{"rows": [...], "stats": {...}}``. Row shape::

        {"rowNumber", "values", "normalized", "issues", "duplicate"}

    ``values`` holds the raw cell text keyed by system field key,
    ``normalized`` holds normalised values keyed by the same camelCase keys plus
    the resolved master-data ids (``categoryId``, ``supplierId``,
    ``departmentId``, ``assignedToId``).
    """
    analysed: list[dict[str, Any]] = []
    seen_codes: dict[str, int] = {}
    seen_serials: dict[str, int] = {}
    stats = {"total": 0, "ready": 0, "duplicates": 0, "errors": 0}

    for row_number, raw_values in source_rows:
        values: dict[str, Any] = {}
        normalized: dict[str, Any] = {}
        issues: list[dict[str, str]] = []
        duplicate = False

        for header, field_key in mapping.items():
            values[field_key] = raw_values.get(header, "")

        if defaults:
            for field_key, default_value in defaults.items():
                if field_key in FIELD_BY_KEY and not clean_text(values.get(field_key)):
                    values[field_key] = default_value

        def add(field_key: str, level: str, message: str) -> None:
            issues.append(_issue(field_key, level, message))

        # --- required text fields -----------------------------------------
        code = clean_text(values.get("assetCode"))
        if code:
            normalized["assetCode"] = code[:100]
        else:
            add("assetCode", "error", "资产编号为必填项")

        name = clean_text(values.get("name"))
        if name:
            normalized["name"] = name[:200]
        else:
            add("name", "error", "名称为必填项")

        serial = clean_text(values.get("serialNumber"))
        if serial:
            normalized["serialNumber"] = serial[:100]

        # --- category (required master data) ------------------------------
        category_text = clean_text(values.get("categoryName"))
        if category_text:
            normalized["categoryName"] = category_text[:100]
            canonical, category_id = match_master_name(category_text, master.categories)
            if category_id is None:
                normalized["categoryId"] = None
                add(
                    "categoryName",
                    "warning",
                    f"分类「{category_text}」未在系统中找到，提交时该行会被跳过，请先维护分类或修正名称",
                )
            else:
                normalized["categoryName"] = canonical
                normalized["categoryId"] = category_id
        else:
            add("categoryName", "error", "分类为必填项")

        # --- optional master data ----------------------------------------
        supplier_text = clean_text(values.get("supplierName"))
        if supplier_text:
            canonical, supplier_id = match_master_name(supplier_text, master.suppliers)
            normalized["supplierName"] = canonical or supplier_text[:200]
            normalized["supplierId"] = supplier_id
            if supplier_id is None:
                add("supplierName", "warning", f"供应商「{supplier_text}」未在系统中找到，已留空")
        else:
            normalized["supplierId"] = None

        department_text = clean_text(values.get("departmentName"))
        if department_text:
            canonical, department_id = match_master_name(department_text, master.departments)
            normalized["departmentName"] = canonical or department_text[:100]
            normalized["departmentId"] = department_id
            if department_id is None:
                add("departmentName", "warning", f"部门「{department_text}」未在系统中找到，已留空")
            elif (
                master.allowed_departments is not None
                and department_id not in master.allowed_departments
            ):
                add("departmentName", "error", f"无权导入到部门「{canonical}」")
        else:
            normalized["departmentId"] = None

        assignee_text = clean_text(values.get("assignedToName"))
        if assignee_text:
            canonical, user_id = match_master_name(assignee_text, master.users)
            normalized["assignedToName"] = canonical or assignee_text[:100]
            normalized["assignedToId"] = user_id
            if user_id is None:
                add("assignedToName", "warning", f"使用人「{assignee_text}」未在系统中找到，已留空")
        else:
            normalized["assignedToId"] = None

        # --- status --------------------------------------------------------
        status_text = clean_text(values.get("status"))
        if status_text:
            status_code = normalize_status(status_text)
            if status_code is None:
                add(
                    "status",
                    "error",
                    f"状态「{status_text}」无效（支持：在用/闲置/维修中/已退役/已报废，或 in_use/idle/maintenance/retired/scrapped）",
                )
            else:
                normalized["status"] = status_code
        else:
            normalized["status"] = "idle"

        # --- dates ---------------------------------------------------------
        for field_key in ("purchaseDate", "warrantyExpireDate"):
            raw_text = clean_text(values.get(field_key))
            if not raw_text:
                continue
            try:
                parsed = parse_date(values.get(field_key))
                normalized[field_key] = parsed.isoformat()
            except ValueError:
                add(field_key, "error", f"「{raw_text}」不是有效日期（支持 2026-01-01、2026/1/1、2026年1月1日）")

        # --- money ---------------------------------------------------------
        for field_key in ("purchasePrice", "salvageRate"):
            raw_text = clean_text(values.get(field_key))
            if not raw_text:
                continue
            try:
                amount = parse_money(values.get(field_key))
            except ValueError:
                add(field_key, "error", f"「{raw_text}」不是有效金额")
                continue
            if field_key == "salvageRate" and amount > 100:
                add(field_key, "error", f"残值率「{raw_text}」应在 0-100 之间（5 表示 5%）")
                continue
            normalized[field_key] = f"{amount:.2f}"

        # --- depreciation years -------------------------------------------
        years_text = clean_text(values.get("depreciationYears"))
        if years_text:
            if not years_text.isdigit() or not (1 <= int(years_text) <= 50):
                add("depreciationYears", "error", f"折旧年限「{years_text}」应为 1-50 的整数")
            else:
                normalized["depreciationYears"] = str(int(years_text))

        # --- enums ---------------------------------------------------------
        importance_text = clean_text(values.get("importanceLevel"))
        if importance_text:
            importance = normalize_importance(importance_text)
            if importance is None:
                add(
                    "importanceLevel",
                    "error",
                    f"重要程度「{importance_text}」无效（支持：关键/重要/普通/低，或 critical/important/normal/low）",
                )
            else:
                normalized["importanceLevel"] = importance

        method_text = clean_text(values.get("depreciationMethod"))
        if method_text:
            method = normalize_depreciation_method(method_text)
            if method is None:
                add(
                    "depreciationMethod",
                    "error",
                    f"折旧方法「{method_text}」无效（支持：直线法/双倍余额递减法，或 straight-line/declining-balance）",
                )
            else:
                normalized["depreciationMethod"] = method

        # --- free text -----------------------------------------------------
        for field_key in _TEXT_FIELDS:
            text = clean_text(values.get(field_key))
            if text:
                normalized[field_key] = text

        # --- duplicate detection -------------------------------------------
        normalized_code = normalized.get("assetCode")
        if normalized_code:
            if normalized_code in existing_codes:
                duplicate = True
                add("assetCode", "warning", f"资产编号 {normalized_code} 已存在，提交时会跳过该行")
            elif normalized_code in seen_codes:
                duplicate = True
                add("assetCode", "warning", f"资产编号 {normalized_code} 与第 {seen_codes[normalized_code]} 行重复")
            else:
                seen_codes[normalized_code] = row_number
        normalized_serial = normalized.get("serialNumber")
        if normalized_serial:
            if normalized_serial in existing_serials:
                duplicate = True
                add("serialNumber", "warning", f"序列号 {normalized_serial} 已存在，提交时会跳过该行")
            elif normalized_serial in seen_serials:
                duplicate = True
                add("serialNumber", "warning", f"序列号 {normalized_serial} 与第 {seen_serials[normalized_serial]} 行重复")
            else:
                seen_serials[normalized_serial] = row_number

        has_error = any(item["level"] == "error" for item in issues)
        stats["total"] += 1
        if has_error:
            stats["errors"] += 1
        elif duplicate:
            stats["duplicates"] += 1
        else:
            stats["ready"] += 1

        analysed.append(
            {
                "rowNumber": row_number,
                "values": values,
                "normalized": normalized,
                "issues": issues,
                "duplicate": duplicate,
            }
        )

    return {"rows": analysed, "stats": stats}


def row_has_error(row: dict[str, Any]) -> bool:
    return any(issue.get("level") == "error" for issue in row.get("issues", []))


def is_row_ready(row: dict[str, Any]) -> bool:
    return not row_has_error(row) and not row.get("duplicate")


# --------------------------------------------------------------------------- #
# Rebuilding the 21-column CSV for assets.import_assets
# --------------------------------------------------------------------------- #
def build_import_csv(normalized_rows: list[dict[str, Any]]) -> str:
    """Serialise normalised rows as the template CSV (21 columns, header first)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([item["label"] for item in FIELD_DEFINITIONS])
    for row in normalized_rows:
        writer.writerow(
            ["" if row.get(key) is None else str(row.get(key)) for key in FIELD_KEYS]
        )
    return buffer.getvalue()


_ROW_PREFIX_RE = re.compile(r"^第(\d+)行")


def remap_import_errors(errors: list[str], index_to_row: dict[int, int]) -> list[str]:
    """Rewrite CSV row numbers in importer messages back to source row numbers.

    ``index_to_row`` maps the 0-based index of the row in the submitted CSV to
    its original row number in the uploaded file (CSV row = index + 2).
    """
    remapped: list[str] = []
    for message in errors:
        text = str(message)
        match = _ROW_PREFIX_RE.match(text)
        if match:
            original = index_to_row.get(int(match.group(1)) - 2)
            if original is not None:
                text = _ROW_PREFIX_RE.sub(f"第{original}行", text, count=1)
        remapped.append(text)
    return remapped
