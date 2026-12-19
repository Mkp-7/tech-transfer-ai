"""
Module 1 - FastAPI router
Endpoints:
  GET  /api/m1/unit-operations          → list available unit ops from dataset
  POST /api/m1/extract                  → extract parameters from uploaded TTP text (LLM mode)
  POST /api/m1/generate-urs             → generate URS from dataset + unit op
  GET  /api/m1/download/{filename}      → download generated .docx
"""

from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
import json
import uuid

from .pipeline import (
    load_demo_dataset,
    extract_parameters_via_llm,
    generate_urs,
)
from .docx_renderer import render_urs_docx

router = APIRouter(prefix="/api/m1", tags=["Module 1 - URS Generation"])

BASE_DIR = Path(__file__).parent.parent.parent          # backend/
DATA_DIR = BASE_DIR / "data" / "ttp"
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

DATASET_PATH = DATA_DIR / "amab_ttp_dataset.json"
TEMPLATE_PATH = Path(__file__).parent / "urs_template.j2"


@router.get("/unit-operations")
def list_unit_operations():
    """Return list of unit operations available in the loaded TTP dataset."""
    with open(DATASET_PATH, encoding="utf-8") as f:
        raw = json.load(f)
    return {
        "product": raw["product"],
        "unit_operations": [
            {
                "unit_op": uo["unit_op"],
                "equipment_name": uo.get("equipment_name", uo["unit_op"]),
            }
            for uo in raw["unit_operations"]
        ],
    }


@router.post("/generate-urs")
def generate_urs_endpoint(
    unit_op: str = Form(...),
    doc_number: str = Form("URS-M1-001"),
    use_llm: bool = Form(False),
    ttp_text: str = Form(None),
):
    """
    Generate a URS for the given unit operation.
    - use_llm=False: uses demo dataset (default)
    - use_llm=True: requires ttp_text to be provided; calls Claude API
    """
    try:
        if use_llm and ttp_text:
            extract = extract_parameters_via_llm(ttp_text, unit_op)
        else:
            extract = load_demo_dataset(str(DATASET_PATH), unit_op_filter=unit_op)

        urs_md = generate_urs(extract, unit_op, str(TEMPLATE_PATH), doc_number=doc_number)

        # Also generate .docx
        filename = f"URS_{unit_op.replace(' ', '_')}_{uuid.uuid4().hex[:6]}.docx"
        docx_path = OUTPUT_DIR / filename
        render_urs_docx(extract, unit_op, str(TEMPLATE_PATH), str(docx_path), doc_number=doc_number)

        return {
            "status": "ok",
            "unit_op": unit_op,
            "doc_number": doc_number,
            "urs_markdown": urs_md,
            "docx_filename": filename,
            "download_url": f"/api/m1/download/{filename}",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/extract")
async def extract_from_ttp(
    unit_op: str = Form(...),
    file: UploadFile = File(...),
):
    """
    Upload a TTP text/PDF file, extract parameters via LLM, return structured JSON.
    """
    content = await file.read()
    try:
        ttp_text = content.decode("utf-8", errors="replace")
    except Exception:
        raise HTTPException(status_code=400, detail="Could not decode uploaded file as text.")

    try:
        extract = extract_parameters_via_llm(ttp_text, unit_op)
        return {
            "status": "ok",
            "product": extract.product,
            "process_type": extract.process_type,
            "cqa_count": len(extract.cqas),
            "parameter_count": len(extract.parameters),
            "parameters": [p.dict() for p in extract.parameters],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/download/{filename}")
def download_urs(filename: str):
    """Download a previously generated .docx URS file."""
    path = OUTPUT_DIR / filename
    if not path.exists() or not path.name.endswith(".docx"):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(
        path=str(path),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=filename,
    )
