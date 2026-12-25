"""AI shaping (import analyse/CSV rebuild) and export plan — pure functions, no DB."""
from __future__ import annotations

import asyncio
import io
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest

from app.api.v1.endpoints import assets as assets_endpoint
from app.services.ai import export_plan, shaping


# --------------------------------------------------------------------------- #
# System field registry must mirror GET /assets/template (21 columns)
# --------------------------------------------------------------------------- #
def test_field_registry_matches_asset_template():
    labels = [item["label"] for item in shaping.FIELD_DEFINITIONS]
    assert len(labels) == 21
    assert labels == assets_endpoint._CSV_HEADER
    assert len(set(shaping.FIELD_KEYS)) == 21
    assert all("_" not in key for key in shaping.FIELD_KEYS), shaping.FIELD_KEYS
    assert all("_" not in item["key"] for item in export_plan.ALL_FIELDS)
    assert shaping.REQUIRED_FIELD_KEYS == ["assetCode", "name", "categoryName"]


# --------------------------------------------------------------------------- #
# Header mapping
# --------------------------------------------------------------------------- #
def test_map_headers_recognises_template_and_common_aliases():
    headers = [
        "资产编号", "名称", "序列号", "分类名称", "供应商", "部门", "使用人", "状态",
        "购买日期", "购入价格(元)", "保修到期日", "备注", "规格", "区域", "品牌", "型号",
        "存放位置", "重要程度", "折旧年限", "折旧方式", "残值率", "奇怪列",
    ]
    mapping, unmapped = shaping.map_headers(headers)
    for header, key in zip(headers, shaping.FIELD_KEYS):
        assert mapping.get(header) == key, (header, mapping.get(header), key)
    assert unmapped == ["奇怪列"]


def test_map_headers_handles_english_and_required_markers():
    headers = ["asset_code", "Name(必填)", "sn", "category", "purchase price", "location"]
    mapping, unmapped = shaping.map_headers(headers)
    assert mapping == {
        "asset_code": "assetCode",
        "Name(必填)": "name",
        "sn": "serialNumber",
        "category": "categoryName",
        "purchase price": "purchasePrice",
        "location": "location",
    }
    assert unmapped == []


def test_map_headers_assigns_a_field_only_once():
    mapping, unmapped = shaping.map_headers(["资产编号", "编号", "名称"])
    assert mapping == {"资产编号": "assetCode", "名称": "name"}
    assert unmapped == ["编号"]


def test_map_headers_blank_header_is_unmapped():
    mapping, unmapped = shaping.map_headers(["资产编号", "", "   "])
    assert mapping == {"资产编号": "assetCode"}
    assert unmapped == ["", "   "]


def test_refine_mapping_with_llm_validates_and_only_sends_headers():
    class _FakeLLM:
        def __init__(self, reply):
            self.reply = reply
            self.calls = []

        async def chat(self, system, user):
            self.calls.append((system, user))
            return self.reply

    fake = _FakeLLM('{"mapping": {"设备序列号": "serialNumber", "保管人": "assignedToName", "伪造": "hacked", "名称": "name"}}')
    result = asyncio.run(
        shaping.refine_mapping_with_llm(
            ["设备序列号", "保管人"],
            available_fields=["serialNumber", "assignedToName", "name"],
            client=fake,
        )
    )
    assert result == {"设备序列号": "serialNumber", "保管人": "assignedToName"}
    _, user = fake.calls[0]
    assert "设备序列号" in user and "保管人" in user
    assert "serialNumber" in user

    broken = _FakeLLM("不是 JSON")
    assert (
        asyncio.run(
            shaping.refine_mapping_with_llm(
                ["设备序列号"], available_fields=["serialNumber"], client=broken
            )
        )
        == {}
    )


# --------------------------------------------------------------------------- #
# Value normalisation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2026-01-05", date(2026, 1, 5)),
        ("2026/1/5", date(2026, 1, 5)),
        ("2026.01.05", date(2026, 1, 5)),
        ("2026年1月5日", date(2026, 1, 5)),
        ("20260105", date(2026, 1, 5)),
        ("2026-01-05 10:30:00", date(2026, 1, 5)),
        ("2026-01-05T00:00:00", date(2026, 1, 5)),
        (datetime(2026, 1, 5, 12, 0), date(2026, 1, 5)),
        (date(2026, 1, 5), date(2026, 1, 5)),
        (45658, date(2025, 1, 1)),  # Excel serial date
    ],
)
def test_parse_date_accepts_common_formats(raw, expected):
    assert shaping.parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ", "abc", "2026-13-40", "13/45/2026", "2026"])
def test_parse_date_rejects_invalid(raw):
    with pytest.raises(ValueError):
        shaping.parse_date(raw)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("5000", Decimal("5000.00")),
        ("￥12,345.60", Decimal("12345.60")),
        ("12,345.60 元", Decimal("12345.60")),
        ("人民币 1000", Decimal("1000.00")),
        ("５０００", Decimal("5000.00")),
        ("1.5", Decimal("1.50")),
        (5000, Decimal("5000.00")),
        (Decimal("5000.5"), Decimal("5000.50")),
    ],
)
def test_parse_money_accepts_common_formats(raw, expected):
    assert shaping.parse_money(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "-5", "-1,000", "￥", True])
def test_parse_money_rejects_invalid(raw):
    with pytest.raises(ValueError):
        shaping.parse_money(raw)


def test_enum_normalisation():
    assert shaping.normalize_status("在用") == "in_use"
    assert shaping.normalize_status(" IDLE ") == "idle"
    assert shaping.normalize_status("维修中") == "maintenance"
    assert shaping.normalize_status("已报废") == "scrapped"
    assert shaping.normalize_status("已退役") == "retired"
    assert shaping.normalize_status("未知状态") is None

    assert shaping.normalize_importance("重要") == "important"
    assert shaping.normalize_importance("critical") == "critical"
    assert shaping.normalize_importance("普通") == "normal"
    assert shaping.normalize_importance("随便") is None

    assert shaping.normalize_depreciation_method("直线法") == "straight-line"
    assert shaping.normalize_depreciation_method("双倍余额递减法") == "declining-balance"
    assert shaping.normalize_depreciation_method("straight-line") == "straight-line"
    assert shaping.normalize_depreciation_method("糊涂法") is None


def test_match_master_name_exact_case_insensitive_and_fuzzy():
    choices = {"技术部": 3, "IT部": 4}
    assert shaping.match_master_name("技术部", choices) == ("技术部", 3)
    assert shaping.match_master_name(" 技术部 ", choices) == ("技术部", 3)
    assert shaping.match_master_name("it部", choices) == ("IT部", 4)
    assert shaping.match_master_name("IT 部", choices) == ("IT部", 4)
    assert shaping.match_master_name("技术部门", choices) == ("技术部", 3)  # fuzzy
    assert shaping.match_master_name("市场部", choices) == (None, None)
    assert shaping.match_master_name("", choices) == (None, None)
    assert shaping.match_master_name("技术部", {}) == (None, None)


# --------------------------------------------------------------------------- #
# File parsing
# --------------------------------------------------------------------------- #
def test_parse_csv_utf8_with_bom_keeps_row_numbers():
    content = "\ufeff资产编号,名称,购入价格\r\nIT-0001,ThinkPad,5000\r\n\r\nIT-0002,打印机,1200\r\n".encode("utf-8")
    sheet = shaping.parse_tabular_file("assets.csv", content)
    assert sheet.sheet == "CSV"
    assert sheet.headers == ["资产编号", "名称", "购入价格"]
    assert [number for number, _ in sheet.rows] == [2, 4]
    assert sheet.rows[0][1] == {"资产编号": "IT-0001", "名称": "ThinkPad", "购入价格": "5000"}


def test_parse_csv_falls_back_to_gbk():
    content = "资产编号,名称\r\nIT-0001,台式机\r\n".encode("gbk")
    sheet = shaping.parse_tabular_file("assets.csv", content)
    assert sheet.headers == ["资产编号", "名称"]
    assert sheet.rows[0][1]["名称"] == "台式机"


def test_parse_csv_rejects_undecodable_and_empty_files():
    with pytest.raises(ValueError):
        shaping.parse_tabular_file("assets.csv", b"\x81")
    with pytest.raises(ValueError):
        shaping.parse_tabular_file("assets.csv", "".encode("utf-8"))
    with pytest.raises(ValueError):
        shaping.parse_tabular_file("assets.txt", b"abc")


def test_parse_csv_deduplicates_headers():
    sheet = shaping.parse_tabular_file("a.csv", "名称,名称,\nA,B,C\n".encode("utf-8"))
    assert sheet.headers == ["名称", "名称(2)", "列3"]
    assert sheet.rows[0][1] == {"名称": "A", "名称(2)": "B", "列3": "C"}


def test_parse_xlsx_reads_first_sheet_and_converts_cells():
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "设备清单"
    sheet.append(["资产编号", "名称", "购入日期", "购入价格"])
    sheet.append(["IT-0001", "ThinkPad", datetime(2026, 1, 5), 5000])
    buffer = io.BytesIO()
    workbook.save(buffer)

    parsed = shaping.parse_tabular_file("assets.xlsx", buffer.getvalue())
    assert parsed.sheet == "设备清单"
    assert parsed.headers == ["资产编号", "名称", "购入日期", "购入价格"]
    assert [number for number, _ in parsed.rows] == [2]
    values = parsed.rows[0][1]
    assert values["资产编号"] == "IT-0001"
    assert values["购入日期"].startswith("2026-01-05")
    assert values["购入价格"] == "5000"


def test_parse_xlsx_rejects_corrupted_file():
    with pytest.raises(ValueError):
        shaping.parse_tabular_file("assets.xlsx", b"not a zip file")


# --------------------------------------------------------------------------- #
# Row analysis
# --------------------------------------------------------------------------- #
def _mapping() -> dict[str, str]:
    return {
        "资产编号": "assetCode",
        "名称": "name",
        "序列号": "serialNumber",
        "分类": "categoryName",
        "供应商": "supplierName",
        "部门": "departmentName",
        "使用人": "assignedToName",
        "状态": "status",
        "购买日期": "purchaseDate",
        "购入价格": "purchasePrice",
        "保修到期日": "warrantyExpireDate",
        "重要程度": "importanceLevel",
        "折旧方法": "depreciationMethod",
        "折旧年限": "depreciationYears",
        "残值率": "salvageRate",
    }


def _master(**overrides) -> shaping.MasterData:
    values = dict(
        categories={"笔记本电脑": 1, "打印机": 2},
        suppliers={"联想": 5},
        departments={"技术部": 2, "财务部": 3},
        users={"张三": 7, "zhangsan": 7},
        allowed_departments={2, 3},
    )
    values.update(overrides)
    return shaping.MasterData(**values)


def _source_rows():
    return [
        (
            2,
            {
                "资产编号": "IT-0001",
                "名称": "ThinkPad X1",
                "序列号": "SN100",
                "分类": "笔记本电脑",
                "供应商": "联想",
                "部门": "技术部",
                "使用人": "张三",
                "状态": "在用",
                "购买日期": "2026/1/5",
                "购入价格": "￥8,000.00",
                "保修到期日": "2027年1月5日",
                "重要程度": "重要",
                "折旧方法": "直线法",
                "折旧年限": "5",
                "残值率": "5",
            },
        ),
        (
            3,
            {
                "资产编号": "IT-0002",
                "名称": "激光打印机",
                "分类": "未知分类",
                "供应商": "不存在供应商",
                "部门": "技术部",
            },
        ),
        (
            4,
            {
                "资产编号": "IT-0001",
                "名称": "重复录入的 ThinkPad",
                "分类": "笔记本电脑",
            },
        ),
        (
            5,
            {
                "资产编号": "IT-0003",
                "名称": "",
                "分类": "笔记本电脑",
                "状态": "乱写的状态",
                "购买日期": "13/45/2026",
                "购入价格": "abc",
            },
        ),
        (
            6,
            {
                "资产编号": "EXIST-1",
                "名称": "库里已有的设备",
                "序列号": "SN001",
                "分类": "笔记本电脑",
            },
        ),
    ]


def test_analyze_sheet_normalises_rows_and_classifies_stats():
    analysis = shaping.analyze_sheet(
        _source_rows(),
        _mapping(),
        _master(),
        existing_codes={"EXIST-1"},
        existing_serials={"SN001"},
    )
    rows = analysis["rows"]
    assert analysis["stats"] == {"total": 5, "ready": 2, "duplicates": 2, "errors": 1}
    assert [row["rowNumber"] for row in rows] == [2, 3, 4, 5, 6]

    good = rows[0]
    assert good["issues"] == [] and good["duplicate"] is False
    assert all("_" not in key for key in good["values"]), list(good["values"])
    assert all("_" not in key for key in good["normalized"]), list(good["normalized"])
    assert good["values"]["assetCode"] == "IT-0001"  # raw values keyed by camelCase field key
    assert good["values"]["purchasePrice"] == "￥8,000.00"
    normalized = good["normalized"]
    assert normalized["assetCode"] == "IT-0001"
    assert normalized["status"] == "in_use"
    assert normalized["purchaseDate"] == "2026-01-05"
    assert normalized["warrantyExpireDate"] == "2027-01-05"
    assert normalized["purchasePrice"] == "8000.00"
    assert normalized["salvageRate"] == "5.00"
    assert normalized["depreciationYears"] == "5"
    assert normalized["importanceLevel"] == "important"
    assert normalized["depreciationMethod"] == "straight-line"
    assert normalized["categoryId"] == 1
    assert normalized["supplierId"] == 5
    assert normalized["departmentId"] == 2
    assert normalized["assignedToId"] == 7
    assert all("_" not in key for key in normalized), list(normalized)

    unmatched = rows[1]
    assert unmatched["duplicate"] is False
    assert unmatched["normalized"]["status"] == "idle"  # blank status defaults to idle
    assert unmatched["normalized"]["categoryId"] is None
    assert unmatched["normalized"]["supplierId"] is None
    fields_with_warnings = {(item["field"], item["level"]) for item in unmatched["issues"]}
    assert ("categoryName", "warning") in fields_with_warnings
    assert ("supplierName", "warning") in fields_with_warnings
    assert not any(item["level"] == "error" for item in unmatched["issues"])

    duplicate = rows[2]
    assert duplicate["duplicate"] is True
    assert duplicate["issues"][0]["level"] == "warning"
    assert "第 2 行重复" in duplicate["issues"][0]["message"]

    bad = rows[3]
    error_fields = {item["field"] for item in bad["issues"] if item["level"] == "error"}
    assert error_fields == {"name", "status", "purchaseDate", "purchasePrice"}

    existing = rows[4]
    assert existing["duplicate"] is True
    duplicate_fields = {item["field"] for item in existing["issues"]}
    assert duplicate_fields == {"assetCode", "serialNumber"}


def test_analyze_sheet_enforces_department_scope():
    analysis = shaping.analyze_sheet(
        [(2, {"资产编号": "IT-9", "名称": "越权设备", "分类": "笔记本电脑", "部门": "财务部"})],
        _mapping(),
        _master(allowed_departments={2}),
        existing_codes=set(),
        existing_serials=set(),
    )
    row = analysis["rows"][0]
    assert shaping.row_has_error(row) is True
    assert shaping.is_row_ready(row) is False
    assert any("无权导入到部门" in item["message"] for item in row["issues"])
    assert analysis["stats"]["errors"] == 1


def test_row_helpers():
    ready = {"issues": [], "duplicate": False}
    warned = {"issues": [{"field": "categoryName", "level": "warning", "message": "x"}], "duplicate": False}
    errored = {"issues": [{"field": "name", "level": "error", "message": "x"}], "duplicate": False}
    dup = {"issues": [], "duplicate": True}
    assert shaping.is_row_ready(ready) is True
    assert shaping.is_row_ready(warned) is True
    assert shaping.is_row_ready(errored) is False
    assert shaping.is_row_ready(dup) is False
    assert shaping.row_has_error(warned) is False
    assert shaping.row_has_error(errored) is True


# --------------------------------------------------------------------------- #
# Rebuilding the template CSV (handed to the existing import endpoint)
# --------------------------------------------------------------------------- #
def test_build_import_csv_uses_template_header_and_field_order():
    analysis = shaping.analyze_sheet(
        _source_rows()[:1],
        _mapping(),
        _master(),
        existing_codes=set(),
        existing_serials=set(),
    )
    csv_text = shaping.build_import_csv([analysis["rows"][0]["normalized"]])
    lines = csv_text.splitlines()
    assert lines[0] == ",".join(assets_endpoint._CSV_HEADER)
    cells = next(__import__("csv").reader([lines[1]]))
    assert len(cells) == 21
    assert cells[0] == "IT-0001"
    assert cells[1] == "ThinkPad X1"
    assert cells[2] == "SN100"
    assert cells[3] == "笔记本电脑"
    assert cells[4] == "联想"
    assert cells[5] == "技术部"
    assert cells[6] == "张三"
    assert cells[7] == "in_use"
    assert cells[8] == "2026-01-05"
    assert cells[9] == "8000.00"
    assert cells[10] == "2027-01-05"
    assert cells[16] == ""
    assert cells[17] == "important"
    assert cells[18] == "5"
    assert cells[19] == "straight-line"
    assert cells[20] == "5.00"


def test_analyze_response_survives_camel_case_alias_round_trip():
    """The endpoint returns dicts; response_model must serialise them as camelCase."""
    from app.schemas.ai import ImportAnalyzeResponse, ImportCommitResponse

    analysis = shaping.analyze_sheet(
        _source_rows()[:1],
        _mapping(),
        _master(),
        existing_codes=set(),
        existing_serials=set(),
    )
    endpoint_payload = {
        "analysisId": "abc123def456",
        "sheet": "CSV",
        "headers": ["资产编号", "名称"],
        "mapping": {"资产编号": "assetCode", "名称": "name"},
        "fields": [dict(item) for item in shaping.FIELD_DEFINITIONS],
        "rows": analysis["rows"],
        "stats": analysis["stats"],
        "unmapped": ["奇怪列"],
        "defaults": {"categoryName": "笔记本电脑"},
        "dropped": {"Purchase/Lease": "该列 193/193 个值不是有效的日期，已取消自动映射（可手工指定）"},
    }
    model = ImportAnalyzeResponse.model_validate(endpoint_payload)
    dumped = model.model_dump(by_alias=True)
    assert set(dumped) == {
        "analysisId", "sheet", "headers", "mapping", "fields", "rows", "stats", "unmapped",
        "defaults", "dropped",
    }
    assert dumped["defaults"] == {"categoryName": "笔记本电脑"}
    assert "Purchase/Lease" in dumped["dropped"]
    assert dumped["mapping"] == {"资产编号": "assetCode", "名称": "name"}
    assert dumped["fields"][0] == {"key": "assetCode", "label": "资产编号", "required": True}
    row = dumped["rows"][0]
    assert set(row) == {"rowNumber", "values", "normalized", "issues", "duplicate"}
    assert row["rowNumber"] == 2
    assert all("_" not in key for key in list(row["values"]) + list(row["normalized"]))
    assert row["normalized"]["assetCode"] == "IT-0001"

    committed = ImportCommitResponse(created=1, skipped=0, errors=[]).model_dump(by_alias=True)
    assert committed == {"created": 1, "skipped": 0, "errors": []}


def test_import_commit_request_and_response_use_camel_case_keys():
    from app.schemas.ai import ImportCommitRequest, ImportCommitResponse

    request = ImportCommitRequest.model_validate({"analysisId": "abc123def456", "onlyValid": True})
    assert request.analysis_id == "abc123def456"
    assert request.only_valid is True
    # omitted onlyValid defaults to True (only ready rows are submitted)
    assert ImportCommitRequest.model_validate({"analysisId": "abc123def456"}).only_valid is True

    response = ImportCommitResponse(created=2, skipped=1, errors=["第5行：分类不存在"]).model_dump(
        by_alias=True
    )
    assert set(response) == {"created", "skipped", "errors"}


def test_remap_import_errors_maps_csv_rows_back_to_source_rows():
    remapped = shaping.remap_import_errors(
        [
            "第2行：资产编号 IT-0001 已存在",
            "第3行：分类「未知分类」不存在",
            "没有行号的错误",
        ],
        {0: 2, 1: 6},
    )
    assert remapped == [
        "第2行：资产编号 IT-0001 已存在",
        "第6行：分类「未知分类」不存在",
        "没有行号的错误",
    ]


# --------------------------------------------------------------------------- #
# Export plan (plan only — must be honest about what GET /assets/export supports)
# --------------------------------------------------------------------------- #
VOCAB = {
    "departments": {"技术部": 7, "财务部": 8},
    "categories": {"笔记本电脑": 2, "服务器": 3},
}


def test_export_plan_supported_plan_maps_filters_to_camel_case_keys():
    plan = export_plan.build_export_plan("导出技术部在用状态的资产", vocabulary=VOCAB)
    assert plan["supported"] is True
    assert plan["reason"] is None
    assert plan["filters"] == {"departmentId": 7, "status": "in_use"}
    assert plan["sort"] == []
    assert plan["format"] == "csv"
    assert len(plan["fields"]) == 21
    assert all("_" not in field["key"] for field in plan["fields"])
    assert plan["matchedIntent"] == "assets_by_department"
    assert "技术部" in plan["explanation"]
    assert "GET /assets/export" in plan["explanation"]


def test_export_plan_region_and_keyword_filters():
    plan = export_plan.build_export_plan("导出上海地区的 ThinkPad 资产", vocabulary=VOCAB)
    assert plan["supported"] is True
    assert plan["filters"] == {"keyword": "ThinkPad", "region": "上海"}
    assert plan["matchedIntent"] == "search_assets"


def test_export_plan_reports_unsupported_time_sort_and_format():
    plan = export_plan.build_export_plan(
        "导出今年购入的资产，按购入价格降序，输出 Excel 文件", vocabulary=VOCAB
    )
    assert plan["supported"] is False
    assert plan["format"] == "xlsx"
    assert plan["sort"] == [{"field": "purchasePrice", "order": "desc"}]
    reason = plan["reason"]
    assert "时间" in reason
    assert "排序" in reason
    assert "XLSX" in reason
    assert plan["fields"] and len(plan["fields"]) == 21
    assert "无法用现有导出接口完全表达" in plan["explanation"]


def test_export_plan_reports_unsupported_field_subset():
    plan = export_plan.build_export_plan("只导出资产编号、名称、购入价格三个字段", vocabulary=VOCAB)
    assert plan["supported"] is False
    assert [field["key"] for field in plan["fields"]] == ["assetCode", "name", "purchasePrice"]
    assert [field["label"] for field in plan["fields"]] == ["资产编号", "名称", "购入价格"]
    assert "21 列" in plan["reason"]
    assert plan["filters"] == {}


def test_export_plan_detects_bare_field_list_as_subset():
    plan = export_plan.build_export_plan("导出资产编号、名称的资产清单", vocabulary=VOCAB)
    assert plan["supported"] is False
    assert [field["key"] for field in plan["fields"]] == ["assetCode", "name"]


def test_export_plan_full_export_is_supported_and_unfiltered():
    plan = export_plan.build_export_plan("导出全部资产", vocabulary=VOCAB)
    assert plan["supported"] is True
    assert plan["reason"] is None
    assert plan["filters"] == {}
    assert plan["sort"] == []
    assert len(plan["fields"]) == 21
    assert plan["format"] == "csv"


def test_export_plan_refuses_unknown_department_instead_of_dropping_it():
    plan = export_plan.build_export_plan("导出市场部的资产", vocabulary=VOCAB)
    assert plan["supported"] is False
    assert "市场部" in plan["reason"]
    assert plan["filters"] == {}


def test_export_plan_category_filter_and_csv_format():
    plan = export_plan.build_export_plan(
        "把服务器分类的闲置资产导出为 CSV", vocabulary=VOCAB
    )
    assert plan["supported"] is True
    assert plan["filters"] == {"categoryId": 3, "status": "idle"}
    assert plan["format"] == "csv"


def test_export_plan_rejects_workflow_statuses_it_cannot_express():
    plan = export_plan.build_export_plan("导出待报废的资产", vocabulary=VOCAB)
    assert plan["supported"] is False
    assert "待报废" in plan["reason"]
    assert "status" not in plan["filters"]


def test_export_plan_llm_refinement_is_validated():
    class _FakeLLM:
        def __init__(self, reply):
            self.reply = reply
            self.calls = []

        async def chat(self, system, user):
            self.calls.append((system, user))
            return self.reply

    fake = _FakeLLM(
        '{"department": "技术部", "category": "不存在的分类", "status": "idle", '
        '"region": "上海", "keyword": "ThinkPad", "format": null}'
    )
    plan = asyncio.run(
        export_plan.plan_export("帮我挑一些设备导出", vocabulary=VOCAB, client=fake)
    )
    assert plan["filters"] == {
        "departmentId": 7,
        "status": "idle",
        "region": "上海",
        "keyword": "ThinkPad",
    }
    assert plan["supported"] is True
    _, user = fake.calls[0]
    assert "技术部" in user  # vocabulary names are shared, never row data


def test_export_plan_llm_xlsx_request_is_marked_unsupported():
    class _FakeLLM:
        async def chat(self, system, user):
            return '{"department": "技术部", "format": "xlsx"}'

    plan = asyncio.run(
        export_plan.plan_export("把资产打包发我", vocabulary=VOCAB, client=_FakeLLM())
    )
    assert plan["format"] == "xlsx"
    assert plan["filters"] == {"departmentId": 7}
    assert plan["supported"] is False
    assert "XLSX" in plan["reason"]


def test_export_plan_does_not_call_llm_when_rules_found_filters():
    class _ExplodingLLM:
        async def chat(self, system, user):
            raise AssertionError("LLM 不应被调用")

    plan = asyncio.run(
        export_plan.plan_export("导出技术部的资产", vocabulary=VOCAB, client=_ExplodingLLM())
    )
    assert plan["supported"] is True
    assert plan["filters"] == {"departmentId": 7}


# --------------------------------------------------------------------------- #
# English headers, value-domain guard and defaults
# --------------------------------------------------------------------------- #
def test_map_headers_recognises_english_it_asset_columns():
    headers = ["Computer Name", "Serial Number", "In Store", "Date Acquired", "User Department"]
    mapping, unmapped = shaping.map_headers(headers)
    assert mapping == {
        "Computer Name": "name",
        "Serial Number": "serialNumber",
        "In Store": "status",
        "Date Acquired": "purchaseDate",
        "User Department": "departmentName",
    }
    assert unmapped == []


def test_drop_invalid_mappings_removes_wrong_type_column():
    rows = [
        (2, {"Purchase/Lease": "Purchase", "Date Acquired": "2024/8/5"}),
        (3, {"Purchase/Lease": "Lease", "Date Acquired": "2024/9/1"}),
    ]
    kept, dropped = shaping.drop_invalid_mappings(
        rows, {"Purchase/Lease": "purchaseDate", "Date Acquired": "purchaseDate"}
    )
    assert kept == {"Date Acquired": "purchaseDate"}
    assert "Purchase/Lease" in dropped
    assert "日期" in dropped["Purchase/Lease"]


def test_drop_invalid_mappings_keeps_valid_and_empty_columns():
    rows = [
        (2, {"购买日期": "2026-01-05", "状态": "在用", "购入价格": ""}),
        (3, {"购买日期": "2026/2/1", "状态": "闲置", "购入价格": ""}),
    ]
    mapping = {"购买日期": "purchaseDate", "状态": "status", "购入价格": "purchasePrice"}
    kept, dropped = shaping.drop_invalid_mappings(rows, mapping)
    assert kept == mapping
    assert dropped == {}


def test_analyze_sheet_defaults_fill_missing_required_category():
    rows = [
        (2, {"资产编号": "IT-0001", "名称": "ThinkPad X1"}),
        (3, {"资产编号": "IT-0002", "名称": "ThinkPad X2"}),
    ]
    mapping = {"资产编号": "assetCode", "名称": "name"}
    without = shaping.analyze_sheet(rows, mapping, _master(), set(), set())
    assert without["stats"]["errors"] == 2

    with_default = shaping.analyze_sheet(
        rows, mapping, _master(), set(), set(), defaults={"categoryName": "笔记本电脑"}
    )
    assert with_default["stats"] == {"total": 2, "ready": 2, "duplicates": 0, "errors": 0}
    assert with_default["rows"][0]["normalized"]["categoryId"] == 1


def test_analyze_sheet_defaults_do_not_override_existing_values():
    rows = [(2, {"资产编号": "IT-0001", "名称": "ThinkPad X1", "分类": "打印机"})]
    mapping = {"资产编号": "assetCode", "名称": "name", "分类": "categoryName"}
    result = shaping.analyze_sheet(
        rows, mapping, _master(), set(), set(), defaults={"categoryName": "笔记本电脑"}
    )
    assert result["rows"][0]["normalized"]["categoryId"] == 2


def test_normalize_status_accepts_common_english_values():
    assert shaping.normalize_status("In Use") == "in_use"
    assert shaping.normalize_status("In Store") == "idle"
    assert shaping.normalize_status("Broken") == "maintenance"
    assert shaping.normalize_status("Disposed") == "scrapped"
