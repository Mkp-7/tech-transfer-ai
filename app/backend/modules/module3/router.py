"""
Module 3 - FastAPI router
Component-Level Scale-Up Engine
"""

from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

from .pipeline import run_module3, ManufacturingContext, FlagLevel

router = APIRouter(prefix="/api/m3", tags=["Module 3 - Scale-Up Engine"])


class ScaleUpRequest(BaseModel):
    context: str = "CDMO"
    harvest_volume_L: float = 2000.0
    harvest_titer_g_L: float = 2.0
    prod_rpm: Optional[float] = None
    prod_vvm: Optional[float] = None
    buffer_temp_C: float = 20.0
    prot_mg_mL: float = 0.0


def _flag_to_str(flag) -> str:
    return flag.value if hasattr(flag, "value") else str(flag)


def _component_to_dict(c) -> dict:
    if c is None:
        return None
    return {
        "component_name": c.component_name,
        "method": c.method.value if hasattr(c.method, "value") else str(c.method),
        "flag": _flag_to_str(c.flag),
        "note": c.note,
        "details": c.details,
        "data_gap_description": c.data_gap_description,
    }


def _result_to_dict(r) -> dict:
    if r is None:
        return None
    out = {
        "unit_op": r.unit_op,
        "context": r.context.value if hasattr(r.context, "value") else str(r.context),
        "overall_flag": _flag_to_str(r.overall_flag),
    }
    if hasattr(r, "impeller"):
        out["vessel_id"] = getattr(r, "vessel_id", None)
        out["impeller"] = _component_to_dict(r.impeller)
        out["sparger"] = _component_to_dict(r.sparger)
        out["heat_transfer"] = _component_to_dict(r.heat_transfer)
        out["vessel_shell"] = _component_to_dict(r.vessel_shell)
        out["sensors"] = _component_to_dict(r.sensors)
    if hasattr(r, "column_sizing"):
        out["column_sizing"] = _component_to_dict(r.column_sizing)
        out["pressure_drop"] = _component_to_dict(r.pressure_drop)
        out["skid_piping"] = _component_to_dict(r.skid_piping)
        out["bed_height"] = _component_to_dict(r.bed_height)
        out["sensors"] = _component_to_dict(r.sensors)
    if hasattr(r, "mixer_acid"):
        out["mixer_acid"] = _component_to_dict(r.mixer_acid)
        out["hold_vessel"] = _component_to_dict(r.hold_vessel)
        out["compliance"] = _component_to_dict(r.compliance)
    if hasattr(r, "membrane"):
        out["membrane"] = _component_to_dict(r.membrane)
        out["hydraulics"] = _component_to_dict(r.hydraulics)
        out["pumps"] = _component_to_dict(r.pumps)
        out["feed_channel"] = _component_to_dict(r.feed_channel)
    return out


@router.get("/contexts")
def list_contexts():
    return {
        "contexts": ["CDMO", "In-House"],
        "description": "CDMO uses vendor lookup tables and ROM; In-House uses physics + ML (scipy/sklearn).",
    }


@router.post("/run")
def run_scaleup(req: ScaleUpRequest):
    try:
        ctx = ManufacturingContext.CDMO if req.context == "CDMO" else ManufacturingContext.IN_HOUSE
        kwargs = dict(
            context=ctx,
            harvest_vol_L=req.harvest_volume_L,
            harvest_titer_g_L=req.harvest_titer_g_L,
        )
        if req.prod_rpm is not None:
            kwargs["prod_rpm"] = req.prod_rpm
        if req.prod_vvm is not None:
            kwargs["prod_vvm"] = req.prod_vvm
        results = run_module3(**kwargs)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    unit_ops = {}
    for br in results.bioreactors:
        unit_ops[br.unit_op] = br
    unit_ops["Chromatography"] = results.chromatography
    unit_ops["Viral Inactivation"] = results.viral_inactivation
    unit_ops["TFF"] = results.tff

    serialized = {k: _result_to_dict(v) for k, v in unit_ops.items()}

    flag_order = {"Fail": 0, "Warning": 1, "Data Gap": 2, "Pass": 3, "Info": 4}
    summary = {k: _flag_to_str(v) for k, v in results.summary_flags.items()}
    overall = min(summary.values(), key=lambda f: flag_order.get(f, 4), default="Pass")

    return {
        "context": req.context,
        "harvest_volume_L": req.harvest_volume_L,
        "harvest_titer_g_L": req.harvest_titer_g_L,
        "overall_flag": overall,
        "summary": summary,
        "results": serialized,
    }
