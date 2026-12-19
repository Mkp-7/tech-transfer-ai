"""
Module 4 - FastAPI router
=========================
Endpoints:
  POST /api/m4/run               -> run deviation/CAPA analysis, return JSON + Excel
  GET  /api/m4/download/{filename} -> download generated Excel report
  GET  /api/m4/site-info/{fei}   -> quick site profile (inspection history) for a FEI number
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException
from fastapi.responses import FileResponse

from .pipeline import (
    run_module4,
    Module4Result,
    CAPAEntry,
    UnitOpRisk,
    InspectionSummary,
)
from .excel_renderer import render_capa_excel

router = APIRouter(prefix="/api/m4", tags=["Module 4 - Deviation & CAPA"])

BASE_DIR   = Path(__file__).parent.parent.parent   # backend/
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def _inspection_to_dict(s: InspectionSummary | None) -> dict | None:
    if s is None:
        return None
    return {
        "fei_number":          s.fei_number,
        "site_name":           s.site_name,
        "country":             s.country,
        "total_inspections":   s.total_inspections,
        "nai":                 s.nai,
        "vai":                 s.vai,
        "oai":                 s.oai,
        "last_inspection_date": s.last_inspection_date,
        "has_warning_letter":  s.has_warning_letter,
        "site_health_score":   round(s.site_health_score, 1),
    }


def _risk_to_dict(r: UnitOpRisk) -> dict:
    return {
        "unit_op":                r.unit_op,
        "risk_score":             r.risk_score,
        "risk_tier":              r.risk_tier,
        "top_cfr_clauses":        r.top_cfr_clauses,
        "industry_citation_count": r.industry_citation_count,
        "site_citation_count":    r.site_citation_count,
        "module_flags":           r.module_flags,
    }


def _capa_to_dict(c: CAPAEntry) -> dict:
    return {
        "unit_op":             c.unit_op,
        "category":            c.category,
        "cfr_number":          c.cfr_number,
        "cfr_description":     c.cfr_description,
        "root_cause_theme":    c.root_cause_theme,
        "corrective_action":   c.corrective_action,
        "preventive_action":   c.preventive_action,
        "owner_role":          c.owner_role,
        "verification_method": c.verification_method,
        "risk_tier":           c.risk_tier,
    }


def _result_to_dict(result: Module4Result, xlsx_filename: str) -> dict:
    high_count = sum(1 for r in result.unit_op_risks if r.risk_tier == "High")
    med_count  = sum(1 for r in result.unit_op_risks if r.risk_tier == "Medium")
    low_count  = sum(1 for r in result.unit_op_risks if r.risk_tier == "Low")

    return {
        "status":             "ok",
        "site_name":          result.site_name,
        "fei_number":         result.fei_number,
        "inspection_summary": _inspection_to_dict(result.inspection_summary),
        "risk_summary": {
            "high":   high_count,
            "medium": med_count,
            "low":    low_count,
            "total_capas": len(result.capa_register),
        },
        "unit_op_risks":  [_risk_to_dict(r) for r in result.unit_op_risks],
        "capa_register":  [_capa_to_dict(c) for c in result.capa_register],
        "recall_summary": result.recall_summary,
        "errors":         result.errors,
        "xlsx_filename":  xlsx_filename,
        "download_url":   f"/api/m4/download/{xlsx_filename}",
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("/run")
def run_analysis(
    fei_number: str = Form(..., description="FDA Establishment Identifier for the CDMO"),
    site_name:  str = Form("", description="Display name for the site (optional - resolved from FDA if blank)"),
    module2_flags: str = Form("{}", description="JSON: {unit_op: [flag, ...]} from Module 2 gap analysis"),
    module3_flags: str = Form("{}", description="JSON: {unit_op: [flag, ...]} from Module 3 scale-up"),
):
    """
    Run the full Module 4 deviation and CAPA analysis for a CDMO site.

    Requires FDA_DD_USER and FDA_DD_KEY environment variables to be set.
    Returns structured JSON and generates a downloadable Excel CAPA register.
    """
    import json

    if not os.getenv("FDA_DD_USER") or not os.getenv("FDA_DD_KEY"):
        raise HTTPException(
            status_code=503,
            detail="FDA Data Dashboard credentials not configured. "
                   "Set FDA_DD_USER and FDA_DD_KEY environment variables.",
        )

    # Parse module flags from JSON strings
    try:
        m2 = json.loads(module2_flags) if module2_flags.strip() else {}
        m3 = json.loads(module3_flags) if module3_flags.strip() else {}
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid module flags JSON: {e}")

    try:
        result = run_module4(
            fei_number=fei_number.strip(),
            site_name=site_name.strip(),
            module2_flags=m2 or None,
            module3_flags=m3 or None,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    xlsx_filename = f"CAPA_{fei_number}_{uuid.uuid4().hex[:6]}.xlsx"
    xlsx_path = OUTPUT_DIR / xlsx_filename

    try:
        render_capa_excel(result, str(xlsx_path))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Excel generation failed: {e}")

    return _result_to_dict(result, xlsx_filename)


@router.get("/site-info/{fei_number}")
def get_site_info(fei_number: str):
    """
    Return inspection history and site health score for a FEI number.
    Useful for a quick lookup before running the full analysis.
    """
    from .pipeline import fetch_site_inspection_history

    dd_user = os.getenv("FDA_DD_USER")
    dd_key  = os.getenv("FDA_DD_KEY")

    if not dd_user or not dd_key:
        raise HTTPException(
            status_code=503,
            detail="FDA_DD_USER and FDA_DD_KEY must be set.",
        )

    try:
        summary = fetch_site_inspection_history(fei_number, dd_user, dd_key)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return _inspection_to_dict(summary)


@router.get("/download/{filename}")
def download_report(filename: str):
    """Download a previously generated CAPA register Excel file."""
    path = OUTPUT_DIR / filename
    if not path.exists() or not filename.endswith(".xlsx"):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(
        path=str(path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=filename,
    )
