"""
Renders a URS as a properly styled Word (.docx) document.
Uses python-docx. Mirrors the structure of urs_template.j2.
"""

from pathlib import Path
from datetime import date
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from .pipeline import (
    TTPExtract,
    ProcessParameter,
    translate_parameter_to_urs,
    build_instruments,
    build_alarms,
    classify_criticality,
    STANDARD_CLEANING_REQS,
    STANDARD_DATA_INTEGRITY_REQS,
    STANDARD_DOC_REQS,
    load_demo_dataset,
)


# ── helpers ──────────────────────────────────────────────────────

def _add_heading(doc: Document, text: str, level: int):
    doc.add_heading(text, level=level)


def _add_table(doc: Document, headers: list[str], rows: list[list[str]]):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = h
        hdr[i].paragraphs[0].runs[0].bold = True
    for ri, row in enumerate(rows):
        cells = table.rows[ri + 1].cells
        for ci, val in enumerate(row):
            cells[ci].text = str(val)
    doc.add_paragraph()  # spacing after table


def _add_req(doc: Document, req_id: str, text: str, verification: str, criterion: str):
    p = doc.add_paragraph()
    run = p.add_run(f"{req_id}  ")
    run.bold = True
    p.add_run(text)
    doc.add_paragraph(f"Verification: {verification}", style="List Bullet")
    doc.add_paragraph(f"Acceptance criterion: {criterion}", style="List Bullet")


def _set_footer(doc: Document, doc_number: str, version: str):
    for section in doc.sections:
        footer = section.footer
        p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
        p.clear()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(
            f"{doc_number}  |  {version}  |  {date.today()}  |  "
            "AI-GENERATED DRAFT - Requires qualified review before use"
        )
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)


# ── main renderer ────────────────────────────────────────────────

def render_urs_docx(
    extract: TTPExtract,
    unit_op: str,
    template_path: str,  # kept for signature compatibility; not used directly
    output_path: str,
    doc_number: str = "URS-M1-001",
) -> str:
    """Generate a Word .docx URS and save to output_path. Returns output_path."""
    params = [p for p in extract.parameters if p.unit_op == unit_op]
    if not params:
        raise ValueError(f"No parameters for unit operation '{unit_op}'")

    doc = Document()

    # ── title block ──
    title = doc.add_heading(
        f"User Requirements Specification (URS)\n{doc_number}", level=0
    )
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    equipment_name = extract.equipment_map.get(unit_op, unit_op)

    doc.add_paragraph(
        f"{equipment_name} - User Requirements Specification\n"
        f"Version: 0.1 DRAFT (AI-Generated)   Date: {date.today()}\n"
        f"Prepared by: Tech Transfer AI Module 1 AI Tool\n"
        f"Status: DRAFT - AI-Generated from TTP\n"
        f"Equipment: {equipment_name}\n"
        f"Unit Operation: {unit_op}"
    )
    doc.add_paragraph()

    # ── 1. Scope ──
    _add_heading(doc, "1. Scope", 1)
    cpps = [p.name for p in params if p.criticality == "CPP"]
    kpps = [p.name for p in params if p.criticality == "KPP"]
    doc.add_paragraph(
        f"This URS defines the user requirements for procurement and qualification of the "
        f"{equipment_name}. This equipment performs the {unit_op} unit operation for the "
        f"manufacture of {extract.product} ({extract.process_type}).\n\n"
        f"CPPs: {', '.join(cpps) if cpps else 'None identified'}.\n"
        f"KPPs: {', '.join(kpps) if kpps else 'None identified'}.\n\n"
        "Requirements derived from CPPs are marked [CPP] and are mandatory. "
        "Requirements derived from KPPs are marked [KPP]."
    )

    # ── 2. Applicable Documents ──
    _add_heading(doc, "2. Applicable Documents and Standards", 1)
    _add_table(doc,
        ["Reference", "Title"],
        [
            ["ICH Q8(R2)", "Pharmaceutical Development"],
            ["ICH Q9", "Quality Risk Management"],
            ["ICH Q10", "Pharmaceutical Quality System"],
            ["21 CFR Part 211 / EU GMP Annex 1", "Current Good Manufacturing Practice"],
            ["GAMP 5", "Risk-Based Approach to Compliant GxP Computerised Systems"],
            [f"TTP-{extract.product[:20]}-001", "Technology Transfer Package (source)"],
        ]
    )

    # ── 3. Process Overview ──
    _add_heading(doc, "3. Process Overview", 1)
    all_cqa_names = set()
    for p in params:
        all_cqa_names.update(p.linked_cqas)
    cqas_impacted = [c for c in extract.cqas if c.name in all_cqa_names
                     or any(w in c.name for w in ["Aggregation", "Galactosylation", "Viability", "Titer"])]
    doc.add_paragraph(f"Unit operation: {unit_op}")
    doc.add_paragraph(f"Process type: {extract.process_type}")
    doc.add_paragraph("CQAs impacted by this unit operation:")
    for cqa in cqas_impacted:
        doc.add_paragraph(f"{cqa.name} ({cqa.criticality})", style="List Bullet")

    # ── 4. Functional Requirements ──
    _add_heading(doc, "4. Functional Requirements - Process Parameter Control", 1)
    req_counter = 1
    for i, p in enumerate(params):
        req = translate_parameter_to_urs(p, req_base_num=(i + 1) * 10)
        crit_label = {"CPP": " [CPP]", "KPP": " [KPP]", "Non-critical": ""}.get(p.criticality, "")
        _add_heading(doc, f"4.{i+1}  {p.name}{crit_label}", 2)
        _add_table(doc,
            ["Field", "Value"],
            [
                ["Criticality", p.criticality],
                ["TTP Setpoint", f"{p.setpoint} {p.unit}"],
                ["TTP Operating Range", f"{p.range} {p.unit}"],
                ["Control Method (TTP)", p.control_method],
            ]
        )
        for j, r in enumerate(req["urs_requirements"]):
            req_id = f"URS-{doc_number}-{req_counter:03d}"
            _add_req(doc, req_id, r["text"], r["verification"], r["acceptance_criterion"])
            req_counter += 1

    # ── 5. Instrumentation ──
    _add_heading(doc, "5. Instrumentation Requirements", 1)
    unit_op_abbrev = "".join(w[0] for w in unit_op.split() if w).upper()[:4]
    instruments = build_instruments(params, unit_op_abbrev)
    if instruments:
        _add_table(doc,
            ["Tag", "Instrument Type", "Parameter", "Range", "Accuracy", "Cal. Interval"],
            [[i["tag"], i["type"], i["parameter"], i["range"], i["accuracy"], i["cal_interval"]]
             for i in instruments]
        )
    else:
        doc.add_paragraph("No instruments defined for this unit operation.")

    # ── 6. Cleaning / SIP ──
    _add_heading(doc, "6. Cleaning and Sterilization Requirements", 1)
    for r in STANDARD_CLEANING_REQS:
        doc.add_paragraph(f"{r['id']}  {r['text']}", style="List Bullet")

    # ── 7. Alarms ──
    _add_heading(doc, "7. Alarm and Interlock Requirements", 1)
    alarms = build_alarms(params, unit_op_abbrev)
    if alarms:
        _add_table(doc,
            ["Alarm ID", "Parameter", "Type", "Setpoint", "Action"],
            [[a["id"], a["parameter"], a["alarm_type"],
              f"{a['setpoint']} {a['unit']}", a["action"]]
             for a in alarms]
        )
    else:
        doc.add_paragraph("No alarms defined.")

    # ── 8. Data Integrity ──
    _add_heading(doc, "8. Data Integrity and 21 CFR Part 11 Requirements", 1)
    for r in STANDARD_DATA_INTEGRITY_REQS:
        doc.add_paragraph(f"{r['id']}  {r['text']}", style="List Bullet")

    # ── 9. Documentation ──
    _add_heading(doc, "9. Documentation Requirements", 1)
    for r in STANDARD_DOC_REQS:
        doc.add_paragraph(f"{r['id']}  {r['text']}", style="List Bullet")

    # ── 10. Assumptions ──
    _add_heading(doc, "10. Assumptions and Open Items", 1)
    assumptions = [
        "Representative A-Mab case study parameters used as TTP source (CMC Biotech WG v2.1). "
        "Confirm ranges against site-specific TTP revision before procurement.",
        "Probe accuracy rule applied as ≤ 1/10th of TTP control range (ICH Q8R2 principle).",
        "DO cascade stages (air → O₂ → agitation) inferred from TTP control method text.",
        "Instrument tag numbers use placeholder abbreviations - replace with P&ID scheme before issue.",
        "21 CFR Part 11 / EU Annex 11 applicability assumed for all GMP process control systems.",
    ]
    for i, a in enumerate(assumptions, 1):
        doc.add_paragraph(f"ASSUMPTION-{i}: {a}", style="List Bullet")

    _set_footer(doc, doc_number, "v0.1 DRAFT")
    doc.save(output_path)
    return output_path
