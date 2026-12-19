"""
Tech Transfer AI Module 2 - Excel Report Renderer
======================================
Generates a three-tab Excel workbook from a GapAnalysisResult:
  Tab 1: Executive Summary  - gap counts by severity, overall status
  Tab 2: Detailed Gap Table - one row per parameter
  Tab 3: Resolution Tracker - pre-filled action items for each gap
"""

from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import (
    Alignment,
    Border,
    Font,
    PatternFill,
    Side,
)
from openpyxl.utils import get_column_letter

from .pipeline import GapAnalysisResult, GapResult


# ─────────────────────────────────────────────────────────────────
# Colour palette
# ─────────────────────────────────────────────────────────────────

_BRAND_BLUE   = "1A4FA8"
_WHITE        = "FFFFFF"
_LIGHT_GREY   = "F8FAFC"
_BORDER_GREY  = "E2E8F0"

_GREEN_FILL   = "DCFCE7"   # pass
_GREEN_TEXT   = "166534"
_YELLOW_FILL  = "FEF9C3"   # procedural gap
_YELLOW_TEXT  = "854D0E"
_RED_FILL     = "FEE2E2"   # hardware gap
_RED_TEXT     = "991B1B"
_GREY_FILL    = "F1F5F9"   # undetermined

_CRITICAL_FILL = "FEE2E2"
_MAJOR_FILL    = "FEF9C3"
_MINOR_FILL    = "EFF6FF"


def _fill(hex_color: str) -> PatternFill:
    return PatternFill(fill_type="solid", fgColor=hex_color)


def _font(bold: bool = False, color: str = "000000", size: int = 10) -> Font:
    return Font(bold=bold, color=color, size=size, name="Calibri")


def _border() -> Border:
    side = Side(style="thin", color=_BORDER_GREY)
    return Border(left=side, right=side, top=side, bottom=side)


def _header_row(ws, row: int, values: list[str], col_start: int = 1) -> None:
    for i, val in enumerate(values):
        c = ws.cell(row=row, column=col_start + i, value=val)
        c.fill = _fill(_BRAND_BLUE)
        c.font = _font(bold=True, color=_WHITE, size=10)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _border()


def _data_cell(ws, row: int, col: int, value, fill_hex: str = _LIGHT_GREY, bold: bool = False, align: str = "left") -> None:
    c = ws.cell(row=row, column=col, value=value)
    c.fill = _fill(fill_hex)
    c.font = _font(bold=bold, size=10)
    c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True)
    c.border = _border()


def _gap_color_to_fill(gap_color: str) -> tuple[str, str]:
    """Return (fill_hex, text_hex) for a gap color."""
    return {
        "Green":        (_GREEN_FILL, _GREEN_TEXT),
        "Yellow":       (_YELLOW_FILL, _YELLOW_TEXT),
        "Red":          (_RED_FILL, _RED_TEXT),
        "Undetermined": (_GREY_FILL, "475569"),
    }.get(gap_color, (_LIGHT_GREY, "000000"))


def _severity_fill(severity: str) -> str:
    return {
        "Critical": _CRITICAL_FILL,
        "Major":    _MAJOR_FILL,
        "Minor":    _MINOR_FILL,
        "None":     _GREEN_FILL,
    }.get(severity, _LIGHT_GREY)


# ─────────────────────────────────────────────────────────────────
# Tab 1: Executive Summary
# ─────────────────────────────────────────────────────────────────

def _build_summary_tab(ws, result: GapAnalysisResult) -> None:
    ws.title = "Executive Summary"
    ws.sheet_view.showGridLines = False

    # Title
    ws.merge_cells("A1:F1")
    c = ws["A1"]
    c.value = "Module 2: Gap Analysis - Executive Summary"
    c.font = Font(bold=True, size=14, color=_BRAND_BLUE, name="Calibri")
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    # Metadata block
    meta_rows = [
        ("Unit Operation", result.unit_op),
        ("CDMO Equipment", result.equipment_description),
        ("Equipment ID", result.equipment_id),
        ("Qualification Status", result.qualification_status),
        ("Last Qualified", result.last_qualified_date),
        ("Next Calibration Due", result.next_calibration_due),
        ("Overall Status", result.overall_status),
    ]
    for i, (label, value) in enumerate(meta_rows, start=3):
        ws.cell(row=i, column=1, value=label).font = _font(bold=True)
        ws.cell(row=i, column=1).fill = _fill(_LIGHT_GREY)
        ws.cell(row=i, column=1).border = _border()
        c = ws.cell(row=i, column=2, value=value)
        c.border = _border()
        c.alignment = Alignment(wrap_text=True)
        # Highlight overall status row
        if label == "Overall Status":
            has_crit = result.critical_count > 0
            has_maj  = result.major_count > 0
            fill_hex = _RED_FILL if has_crit else _YELLOW_FILL if has_maj else _GREEN_FILL
            c.fill = _fill(fill_hex)
            c.font = _font(bold=True)

    ws.merge_cells("B3:F3")
    for row in range(3, 10):
        ws.merge_cells(f"B{row}:F{row}")

    # Gap count summary table
    summary_start = 12
    ws.cell(row=summary_start - 1, column=1, value="Gap Count Summary").font = _font(bold=True, size=11)
    _header_row(ws, summary_start, ["Severity", "Count", "Parameters Affected", "Description"])
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 10
    ws.column_dimensions["C"].width = 50
    ws.column_dimensions["D"].width = 50

    severities = [
        ("Critical", result.critical_count, _CRITICAL_FILL),
        ("Major",    result.major_count,    _MAJOR_FILL),
        ("Minor",    result.minor_count,    _MINOR_FILL),
        ("None (Pass)", result.pass_count,  _GREEN_FILL),
    ]
    for i, (sev, cnt, fill_hex) in enumerate(severities, start=summary_start + 1):
        affected = [r.parameter for r in result.gap_results if r.severity == sev.replace(" (Pass)", "") or (sev == "None (Pass)" and r.gap_color == "Green")]
        desc = {
            "Critical": "CPP out of range - directly risks a CQA. Transfer is blocked pending resolution.",
            "Major": "KPP out of range - process performance risk. Resolution plan required before transfer.",
            "Minor": "Non-critical parameter out of range - low risk. Document and monitor.",
            "None (Pass)": "OQ qualified range fully brackets the process requirement.",
        }[sev]
        _data_cell(ws, i, 1, sev, fill_hex=fill_hex, bold=(sev != "None (Pass)"))
        _data_cell(ws, i, 2, cnt, fill_hex=fill_hex, align="center")
        _data_cell(ws, i, 3, ", ".join(affected) if affected else "-", fill_hex=_LIGHT_GREY)
        _data_cell(ws, i, 4, desc, fill_hex=_LIGHT_GREY)


# ─────────────────────────────────────────────────────────────────
# Tab 2: Detailed Gap Table
# ─────────────────────────────────────────────────────────────────

def _build_detail_tab(ws, result: GapAnalysisResult) -> None:
    ws.title = "Detailed Gap Table"
    ws.sheet_view.showGridLines = False

    headers = [
        "Parameter",
        "Criticality",
        "Linked CQAs",
        "Required Range",
        "Unit",
        "CDMO OQ Qualified Min",
        "CDMO OQ Qualified Max",
        "OEM Hardware Min",
        "OEM Hardware Max",
        "Sensor Accuracy",
        "Instrument Tag",
        "PQ Historical Range",
        "PQ Runs",
        "Gap Color",
        "Severity",
        "Gap Description",
    ]
    _header_row(ws, 1, headers)
    ws.row_dimensions[1].height = 36

    col_widths = [30, 14, 30, 22, 12, 22, 22, 18, 18, 22, 18, 22, 10, 14, 12, 60]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    for row_i, gr in enumerate(result.gap_results, start=2):
        gap_fill, _ = _gap_color_to_fill(gr.gap_color)
        sev_fill = _severity_fill(gr.severity)
        alt = _LIGHT_GREY if row_i % 2 == 0 else _WHITE

        pq_range = (
            f"{gr.pq_historical_min} to {gr.pq_historical_max}"
            if gr.pq_historical_min is not None and gr.pq_historical_max is not None
            else "No PQ data"
        )
        oq_min_str = f"{gr.oq_qualified_min:.2f}" if not _is_nan(gr.oq_qualified_min) else "N/A"
        oq_max_str = f"{gr.oq_qualified_max:.2f}" if not _is_nan(gr.oq_qualified_max) else "N/A"
        oem_min_str = f"{gr.oem_min:.2f}" if not _is_nan(gr.oem_min) else "N/A"
        oem_max_str = f"{gr.oem_max:.2f}" if not _is_nan(gr.oem_max) else "N/A"

        row_data = [
            gr.parameter,
            gr.criticality,
            ", ".join(gr.linked_cqas) if gr.linked_cqas else "-",
            gr.required_range_str,
            gr.unit,
            oq_min_str,
            oq_max_str,
            oem_min_str,
            oem_max_str,
            gr.sensor_accuracy,
            gr.instrument_tag,
            pq_range,
            str(gr.pq_run_count),
            gr.gap_color,
            gr.severity,
            gr.gap_description,
        ]
        for col_i, val in enumerate(row_data, start=1):
            cell_fill = alt
            if col_i == 14:   # Gap Color column
                cell_fill = gap_fill
            elif col_i == 15: # Severity column
                cell_fill = sev_fill
            _data_cell(ws, row_i, col_i, val, fill_hex=cell_fill)

        ws.row_dimensions[row_i].height = 50


# ─────────────────────────────────────────────────────────────────
# Tab 3: Resolution Tracker
# ─────────────────────────────────────────────────────────────────

def _build_resolution_tab(ws, result: GapAnalysisResult) -> None:
    ws.title = "Resolution Tracker"
    ws.sheet_view.showGridLines = False

    # Only show parameters with gaps (non-Green)
    gap_rows = [gr for gr in result.gap_results if gr.gap_color != "Green"]

    if not gap_rows:
        ws["A1"] = "No gaps identified for this unit operation. All parameters pass."
        ws["A1"].font = _font(bold=True, color=_GREEN_TEXT)
        return

    headers = [
        "Parameter",
        "Criticality",
        "Gap Color",
        "Severity",
        "Resolution Path",
        "Required Actions",
        "Owner",
        "Target Date",
        "Status",
        "Notes",
    ]
    _header_row(ws, 1, headers)
    ws.row_dimensions[1].height = 36

    col_widths = [30, 14, 14, 12, 40, 70, 20, 16, 16, 30]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    for row_i, gr in enumerate(gap_rows, start=2):
        gap_fill, _ = _gap_color_to_fill(gr.gap_color)
        sev_fill = _severity_fill(gr.severity)
        alt = _LIGHT_GREY if row_i % 2 == 0 else _WHITE

        row_data = [
            gr.parameter,
            gr.criticality,
            gr.gap_color,
            gr.severity,
            gr.resolution_path,
            gr.action_required,
            "",   # Owner - to be filled by CMC team
            "",   # Target Date
            "Open",
            "",   # Notes
        ]
        for col_i, val in enumerate(row_data, start=1):
            cell_fill = alt
            if col_i == 3:
                cell_fill = gap_fill
            elif col_i == 4:
                cell_fill = sev_fill
            elif col_i == 9:  # Status
                cell_fill = _YELLOW_FILL
            _data_cell(ws, row_i, col_i, val, fill_hex=cell_fill)

        ws.row_dimensions[row_i].height = 80


# ─────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────

def _is_nan(v) -> bool:
    try:
        import math
        return math.isnan(v)
    except Exception:
        return False


def render_gap_analysis_excel(result: GapAnalysisResult, output_path: str) -> str:
    """
    Render a GapAnalysisResult to a three-tab Excel workbook.
    Returns the absolute path of the written file.
    """
    wb = openpyxl.Workbook()
    # Remove default sheet
    default = wb.active
    wb.remove(default)

    ws_summary = wb.create_sheet("Executive Summary")
    ws_detail  = wb.create_sheet("Detailed Gap Table")
    ws_resolve = wb.create_sheet("Resolution Tracker")

    _build_summary_tab(ws_summary, result)
    _build_detail_tab(ws_detail, result)
    _build_resolution_tab(ws_resolve, result)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
