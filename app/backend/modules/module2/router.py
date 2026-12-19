"""
Module 2 - FastAPI router
Endpoints:
  GET  /api/m2/unit-operations   -> list unit ops available in CDMO dataset
  POST /api/m2/run               -> run gap analysis, return JSON + generate Excel
  GET  /api/m2/download/{filename} -> download generated Excel report
"""

from pathlib import Path
import uuid

from fastapi import APIRouter, Form, HTTPException
from fastapi.responses import FileResponse

from .pipeline import run_gap_analysis, list_unit_operations, GapResult, GapAnalysisResult
from .excel_renderer import render_gap_analysis_excel

router = APIRouter(prefix="/api/m2", tags=["Module 2 - Gap Analysis"])

BASE_DIR      = Path(__file__).parent.parent.parent          # backend/
DATA_DIR      = BASE_DIR / "data"
TTP_PATH      = DATA_DIR / "ttp" / "amab_ttp_dataset.json"
EQUIPMENT_PATH = DATA_DIR / "equipment" / "cdmo_equipment.json"
OUTPUT_DIR    = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)


def _gap_result_to_dict(gr: GapResult) -> dict:
    return {
        "unit_op": gr.unit_op,
        "parameter": gr.parameter,
        "criticality": gr.criticality,
        "linked_cqas": gr.linked_cqas,
        "setpoint": gr.setpoint,
        "required_range": gr.required_range_str,
        "unit": gr.unit,
        "equipment_id": gr.equipment_id,
        "oq_qualified_min": gr.oq_qualified_min if not _isnan(gr.oq_qualified_min) else None,
        "oq_qualified_max": gr.oq_qualified_max if not _isnan(gr.oq_qualified_max) else None,
        "oem_min": gr.oem_min if not _isnan(gr.oem_min) else None,
        "oem_max": gr.oem_max if not _isnan(gr.oem_max) else None,
        "sensor_accuracy": gr.sensor_accuracy,
        "control_method": gr.control_method,
        "instrument_tag": gr.instrument_tag,
        "pq_historical_min": gr.pq_historical_min,
        "pq_historical_max": gr.pq_historical_max,
        "pq_run_count": gr.pq_run_count,
        "gap_color": gr.gap_color,
        "severity": gr.severity,
        "gap_description": gr.gap_description,
        "resolution_path": gr.resolution_path,
        "action_required": gr.action_required,
    }


def _analysis_to_dict(result: GapAnalysisResult, xlsx_filename: str) -> dict:
    return {
        "status": "ok",
        "unit_op": result.unit_op,
        "ttp_equipment_name": result.ttp_equipment_name,
        "equipment_id": result.equipment_id,
        "equipment_name": result.equipment_name,
        "equipment_description": result.equipment_description,
        "qualification_status": result.qualification_status,
        "last_qualified_date": result.last_qualified_date,
        "next_calibration_due": result.next_calibration_due,
        "overall_status": result.overall_status,
        "summary": {
            "critical": result.critical_count,
            "major": result.major_count,
            "minor": result.minor_count,
            "pass": result.pass_count,
            "total": len(result.gap_results),
        },
        "gap_results": [_gap_result_to_dict(gr) for gr in result.gap_results],
        "xlsx_filename": xlsx_filename,
        "download_url": f"/api/m2/download/{xlsx_filename}",
    }


def _isnan(v) -> bool:
    import math
    try:
        return math.isnan(v)
    except Exception:
        return False


@router.get("/unit-operations")
def list_unit_ops():
    """Return list of unit operations available in the CDMO equipment dataset."""
    if not EQUIPMENT_PATH.exists():
        raise HTTPException(status_code=404, detail="CDMO equipment dataset not found.")
    unit_ops = list_unit_operations(str(EQUIPMENT_PATH))
    return {"unit_operations": unit_ops}


@router.post("/run")
def run_analysis(
    unit_op: str = Form(...),
):
    """
    Run gap analysis for the given unit operation.
    Uses the demo TTP dataset (Module 1) and the synthetic CDMO equipment dataset.
    Returns structured JSON and generates a downloadable Excel report.
    """
    if not TTP_PATH.exists():
        raise HTTPException(status_code=404, detail="TTP dataset not found. Ensure amab_ttp_dataset.json is in data/ttp/.")
    if not EQUIPMENT_PATH.exists():
        raise HTTPException(status_code=404, detail="CDMO equipment dataset not found. Ensure cdmo_equipment.json is in data/equipment/.")

    try:
        result = run_gap_analysis(
            ttp_json_path=str(TTP_PATH),
            equipment_json_path=str(EQUIPMENT_PATH),
            unit_op=unit_op,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    xlsx_filename = f"GapAnalysis_{unit_op.replace(' ', '_')}_{uuid.uuid4().hex[:6]}.xlsx"
    xlsx_path = OUTPUT_DIR / xlsx_filename

    try:
        render_gap_analysis_excel(result, str(xlsx_path))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Excel generation failed: {e}")

    return _analysis_to_dict(result, xlsx_filename)


@router.get("/download/{filename}")
def download_report(filename: str):
    """Download a previously generated gap analysis Excel report."""
    path = OUTPUT_DIR / filename
    if not path.exists() or not filename.endswith(".xlsx"):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(
        path=str(path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=filename,
    )
