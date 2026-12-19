"""
Tech Transfer AI Module 4 - Excel CAPA Register Renderer
=============================================
Generates a four-tab Excel workbook from a Module4Result:
  Tab 1: Executive Summary     - site profile, inspection history, risk overview
  Tab 2: Risk Heat Map         - unit ops vs. deviation categories (color-coded)
  Tab 3: CAPA Register         - one row per CAPA entry (High and Medium risks)
  Tab 4: Audit Checklist       - focused questions for the CDMO audit
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .pipeline import Module4Result, CAPAEntry, UnitOpRisk, InspectionSummary

# ---------------------------------------------------------------------------
# Colour palette (matches Module 2)
# ---------------------------------------------------------------------------

_BRAND_BLUE  = "1A4FA8"
_WHITE       = "FFFFFF"
_LIGHT_GREY  = "F8FAFC"
_BORDER_GREY = "E2E8F0"

_HIGH_FILL   = "FEE2E2"
_HIGH_TEXT   = "991B1B"
_MED_FILL    = "FEF9C3"
_MED_TEXT    = "854D0E"
_LOW_FILL    = "DCFCE7"
_LOW_TEXT    = "166534"
_GREY_FILL   = "F1F5F9"

_OAI_FILL    = "FEE2E2"
_VAI_FILL    = "FEF9C3"
_NAI_FILL    = "DCFCE7"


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


def _cell(ws, row: int, col: int, value, fill_hex: str = _LIGHT_GREY,
          bold: bool = False, align: str = "left", wrap: bool = True) -> None:
    c = ws.cell(row=row, column=col, value=value)
    c.fill = _fill(fill_hex)
    c.font = _font(bold=bold, size=10)
    c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    c.border = _border()


def _tier_fill(tier: str) -> str:
    return {"High": _HIGH_FILL, "Medium": _MED_FILL, "Low": _LOW_FILL}.get(tier, _GREY_FILL)


# ---------------------------------------------------------------------------
# Tab 1: Executive Summary
# ---------------------------------------------------------------------------

def _build_summary_tab(ws, result: Module4Result) -> None:
    ws.title = "Executive Summary"
    ws.sheet_view.showGridLines = False

    ws.merge_cells("A1:G1")
    c = ws["A1"]
    c.value = "Module 4: Deviation and CAPA Analysis - Executive Summary"
    c.font = Font(bold=True, size=14, color=_BRAND_BLUE, name="Calibri")
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    # Site information
    s: Optional[InspectionSummary] = result.inspection_summary
    meta = [
        ("CDMO Site Name",   result.site_name),
        ("FEI Number",       result.fei_number),
        ("Country",          s.country if s else ""),
        ("Total Inspections", str(s.total_inspections) if s else ""),
        ("Inspection Outcomes",
         f"NAI: {s.nai}  VAI: {s.vai}  OAI: {s.oai}" if s else ""),
        ("Last Inspection Date", s.last_inspection_date if s else ""),
        ("Site Health Score",
         f"{s.site_health_score:.0f} / 100" if s else ""),
        ("Recalls Found",    str(result.recall_summary.get("total", 0))),
    ]
    for i, (label, value) in enumerate(meta, start=3):
        _cell(ws, i, 1, label, fill_hex=_GREY_FILL, bold=True)
        _cell(ws, i, 2, value, fill_hex=_LIGHT_GREY)
        ws.merge_cells(f"B{i}:G{i}")

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 20

    # Risk summary table
    start = 13
    ws.cell(row=start - 1, column=1, value="Unit Op Risk Summary").font = _font(bold=True, size=11)
    _header_row(ws, start, ["Unit Operation", "Risk Score", "Risk Tier",
                             "Industry Citations", "Site Citations",
                             "Module Flags", "Top CFR Clauses"])
    for col, w in enumerate([26, 14, 12, 18, 14, 14, 50], start=1):
        ws.column_dimensions[get_column_letter(col)].width = w

    for i, risk in enumerate(result.unit_op_risks, start=start + 1):
        fill = _tier_fill(risk.risk_tier)
        _cell(ws, i, 1, risk.unit_op.replace("_", " ").title(), fill_hex=fill)
        _cell(ws, i, 2, risk.risk_score, fill_hex=fill, align="center")
        _cell(ws, i, 3, risk.risk_tier, fill_hex=fill, bold=True, align="center")
        _cell(ws, i, 4, risk.industry_citation_count, fill_hex=_LIGHT_GREY, align="center")
        _cell(ws, i, 5, risk.site_citation_count, fill_hex=_LIGHT_GREY, align="center")
        _cell(ws, i, 6, len(risk.module_flags), fill_hex=_LIGHT_GREY, align="center")
        _cell(ws, i, 7, ", ".join(risk.top_cfr_clauses[:3]), fill_hex=_LIGHT_GREY)
        ws.row_dimensions[i].height = 20

    # Recall summary
    recalls = result.recall_summary.get("recent", [])
    if recalls:
        r_start = start + len(result.unit_op_risks) + 3
        ws.cell(row=r_start - 1, column=1, value="Recent Recalls").font = _font(bold=True, size=11)
        _header_row(ws, r_start, ["Product", "Reason for Recall", "Classification", "Date"])
        for j, rec in enumerate(recalls, start=r_start + 1):
            _cell(ws, j, 1, rec.get("product", ""), fill_hex=_LIGHT_GREY)
            _cell(ws, j, 2, rec.get("reason", ""), fill_hex=_LIGHT_GREY)
            _cell(ws, j, 3, rec.get("classification", ""), fill_hex=_LIGHT_GREY)
            _cell(ws, j, 4, rec.get("date", ""), fill_hex=_LIGHT_GREY)


# ---------------------------------------------------------------------------
# Tab 2: Risk Heat Map
# ---------------------------------------------------------------------------

CATEGORIES = [
    "equipment_qualification",
    "cleaning_validation",
    "data_integrity",
    "process_controls",
    "sterility_aseptic",
    "analytical_testing",
    "investigations",
    "biologics_facility",
    "biologics_release",
]

CAT_LABELS = {
    "equipment_qualification": "Equipment Qualification",
    "cleaning_validation":     "Cleaning Validation",
    "data_integrity":          "Data Integrity",
    "process_controls":        "Process Controls",
    "sterility_aseptic":       "Sterility / Aseptic",
    "analytical_testing":      "Analytical Testing",
    "investigations":          "Investigations / CAPA",
    "biologics_facility":      "Biologics Facility / License",
    "biologics_release":       "Biologics Release",
}


def _build_heatmap_tab(ws, result: Module4Result) -> None:
    ws.title = "Risk Heat Map"
    ws.sheet_view.showGridLines = False

    ws.merge_cells("A1:K1")
    c = ws["A1"]
    c.value = "Risk Heat Map - Unit Operations vs. Deviation Categories"
    c.font = Font(bold=True, size=13, color=_BRAND_BLUE, name="Calibri")
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    # Build lookup: (unit_op, category) -> count from CAPA register
    from collections import defaultdict
    heat: dict[tuple, int] = defaultdict(int)
    for capa in result.capa_register:
        heat[(capa.unit_op, capa.category)] += 1

    # Also factor in unit op risk tier
    tier_map = {r.unit_op: r.risk_tier for r in result.unit_op_risks}

    # Header row: categories across columns
    ws.cell(row=3, column=1, value="Unit Operation").fill = _fill(_BRAND_BLUE)
    ws.cell(row=3, column=1).font = _font(bold=True, color=_WHITE)
    ws.cell(row=3, column=1).alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row=3, column=1).border = _border()
    ws.column_dimensions["A"].width = 24

    for col_i, cat in enumerate(CATEGORIES, start=2):
        c = ws.cell(row=3, column=col_i, value=CAT_LABELS[cat])
        c.fill = _fill(_BRAND_BLUE)
        c.font = _font(bold=True, color=_WHITE, size=9)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _border()
        ws.column_dimensions[get_column_letter(col_i)].width = 18
        ws.row_dimensions[3].height = 40

    # Data rows: unit ops
    for row_i, op in enumerate(UNIT_OPS, start=4):
        tier = tier_map.get(op, "Low")
        row_fill = _tier_fill(tier)

        c = ws.cell(row=row_i, column=1, value=op.replace("_", " ").title())
        c.fill = _fill(row_fill)
        c.font = _font(bold=True, size=10)
        c.alignment = Alignment(horizontal="left", vertical="center")
        c.border = _border()
        ws.row_dimensions[row_i].height = 28

        for col_i, cat in enumerate(CATEGORIES, start=2):
            count = heat.get((op, cat), 0)
            if count > 0:
                cell_fill = _HIGH_FILL if tier == "High" else _MED_FILL
                label = f"{count} CAPA"
            elif tier == "High":
                cell_fill = "FFF1F2"
                label = ""
            elif tier == "Medium":
                cell_fill = "FEFCE8"
                label = ""
            else:
                cell_fill = "F0FDF4"
                label = ""
            c = ws.cell(row=row_i, column=col_i, value=label)
            c.fill = _fill(cell_fill)
            c.font = _font(size=9)
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = _border()

    # Legend
    leg_row = 4 + len(UNIT_OPS) + 2
    ws.cell(row=leg_row, column=1, value="Legend:").font = _font(bold=True)
    for col, (label, fill) in enumerate([
        ("High Risk", _HIGH_FILL), ("Medium Risk", _MED_FILL), ("Low Risk", _LOW_FILL)
    ], start=2):
        c = ws.cell(row=leg_row, column=col, value=label)
        c.fill = _fill(fill)
        c.font = _font(size=9)
        c.alignment = Alignment(horizontal="center")
        c.border = _border()


UNIT_OPS = ["bioreactor", "tff", "chromatography", "viral_inactivation"]


# ---------------------------------------------------------------------------
# Tab 3: CAPA Register
# ---------------------------------------------------------------------------

def _build_capa_tab(ws, result: Module4Result) -> None:
    ws.title = "CAPA Register"
    ws.sheet_view.showGridLines = False

    headers = [
        "No.",
        "Unit Operation",
        "Deviation Category",
        "Risk Tier",
        "CFR Clause",
        "CFR Short Description",
        "Root Cause Theme",
        "Corrective Action",
        "Preventive Action",
        "Owner Role",
        "Verification Method",
        "Target Date",
        "Status",
        "Notes",
    ]
    _header_row(ws, 1, headers)
    ws.row_dimensions[1].height = 36

    col_widths = [6, 22, 24, 12, 22, 30, 50, 60, 60, 28, 40, 14, 14, 24]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    for row_i, capa in enumerate(result.capa_register, start=2):
        fill = _tier_fill(capa.risk_tier)
        alt = _LIGHT_GREY if row_i % 2 == 0 else _WHITE

        row_data = [
            row_i - 1,
            capa.unit_op.replace("_", " ").title(),
            CAT_LABELS.get(capa.category, capa.category),
            capa.risk_tier,
            capa.cfr_number,
            capa.cfr_description,
            capa.root_cause_theme,
            capa.corrective_action,
            capa.preventive_action,
            capa.owner_role,
            capa.verification_method,
            "",   # Target date - to be filled
            "Open",
            "",   # Notes
        ]
        for col_i, val in enumerate(row_data, start=1):
            cell_fill = alt
            if col_i == 4:   # Risk Tier
                cell_fill = fill
            elif col_i == 13:  # Status
                cell_fill = _MED_FILL
            _cell(ws, row_i, col_i, val, fill_hex=cell_fill,
                  bold=(col_i == 4), align="center" if col_i in (1, 4, 12, 13) else "left")

        ws.row_dimensions[row_i].height = 70


# ---------------------------------------------------------------------------
# Tab 4: Audit Checklist
# ---------------------------------------------------------------------------

_AUDIT_TEMPLATE = [
    ("Equipment Qualification",
     "Confirm IQ/OQ/PQ documentation is complete and current for all production-scale {unit_op} equipment.",
     "Critical - must be resolved before PPQ."),
    ("Cleaning Validation",
     "Request cleaning validation reports for all {unit_op} product-contact surfaces. Verify TOC and bioburden acceptance limits.",
     "Must complete before tech transfer."),
    ("Data Integrity",
     "Confirm audit trails are enabled and uneditable on all {unit_op} computerised systems. Verify 21 CFR Part 11 / Annex 11 compliance.",
     "Required for BLA submission."),
    ("Process Controls",
     "Review SOPs for {unit_op} against your process parameters. Confirm deviation and change control procedures cover your critical parameters.",
     "Review before first engineering run."),
    ("Sterility / Aseptic",
     "Review environmental monitoring program for areas associated with {unit_op}. Confirm EM alert/action levels, cleanroom classification, and trend analysis.",
     "Required for aseptic operations."),
    ("Inspection History",
     "Review all 483 observations and inspection outcomes for this site from the last 5 years. Confirm open CAPAs from prior inspections are closed.",
     "Review before site qualification."),
    ("Quality Agreement",
     "Confirm deviations from your batches will be shared within 48 hours. Confirm change notification obligations for equipment, process, and materials.",
     "Execute before PPQ starts."),
]


def _build_audit_tab(ws, result: Module4Result) -> None:
    ws.title = "Audit Checklist"
    ws.sheet_view.showGridLines = False

    ws.merge_cells("A1:F1")
    c = ws["A1"]
    c.value = f"Pre-Tech Transfer Audit Checklist - {result.site_name}"
    c.font = Font(bold=True, size=13, color=_BRAND_BLUE, name="Calibri")
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    headers = ["No.", "Area", "Question / Check", "Priority Note",
               "Finding", "Action Required"]
    _header_row(ws, 3, headers)
    ws.row_dimensions[3].height = 28

    col_widths = [6, 28, 70, 40, 24, 50]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # Build unit ops referenced in CAPA register
    unit_ops_in_capas = list(dict.fromkeys(c.unit_op for c in result.capa_register))

    row_n = 4
    item_n = 1
    for unit_op in (unit_ops_in_capas or UNIT_OPS):
        for area, question, priority in _AUDIT_TEMPLATE:
            q = question.replace("{unit_op}", unit_op.replace("_", " ").title())
            fill = _LIGHT_GREY if row_n % 2 == 0 else _WHITE
            _cell(ws, row_n, 1, item_n, fill_hex=fill, align="center")
            _cell(ws, row_n, 2, area, fill_hex=fill, bold=True)
            _cell(ws, row_n, 3, q, fill_hex=fill)
            _cell(ws, row_n, 4, priority, fill_hex=fill)
            _cell(ws, row_n, 5, "", fill_hex=fill)   # Finding - to be filled during audit
            _cell(ws, row_n, 6, "", fill_hex=fill)   # Action
            ws.row_dimensions[row_n].height = 50
            row_n += 1
            item_n += 1


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def render_capa_excel(result: Module4Result, output_path: str) -> str:
    """
    Render a Module4Result to a four-tab Excel workbook.
    Returns the absolute path of the written file.
    """
    wb = openpyxl.Workbook()
    default = wb.active
    wb.remove(default)

    ws_summary = wb.create_sheet("Executive Summary")
    ws_heatmap  = wb.create_sheet("Risk Heat Map")
    ws_capa     = wb.create_sheet("CAPA Register")
    ws_audit    = wb.create_sheet("Audit Checklist")

    _build_summary_tab(ws_summary, result)
    _build_heatmap_tab(ws_heatmap, result)
    _build_capa_tab(ws_capa, result)
    _build_audit_tab(ws_audit, result)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
