"""
Tech Transfer AI Module 1 - TTP Parsing & URS Auto-Generation
==================================================
Two-step pipeline:
  Step 1: Parse TTP source → structured ProcessParameter objects
  Step 2: Apply translation rules → generate URS draft via Jinja2 template

Usage (demo mode, no API key needed):
  python3 module1_pipeline.py --demo --unit-op "Production Bioreactor"

Usage (LLM mode, requires ANTHROPIC_API_KEY):
  python3 module1_pipeline.py --ttp-text path/to/ttp.txt --unit-op "Production Bioreactor"

Assumptions flagged inline as ASSUMPTION-*.
"""

import json
import os
import sys
import argparse
from datetime import date
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field

from jinja2 import Environment, FileSystemLoader
from pydantic import BaseModel


# ─────────────────────────────────────────────────────────────────
# Data models
# ─────────────────────────────────────────────────────────────────

class ProcessParameter(BaseModel):
    unit_op: str
    name: str
    setpoint: str
    range: str
    unit: str
    control_method: str
    criticality: str          # CPP | KPP | Non-critical
    linked_cqas: list[str]


class CQARecord(BaseModel):
    name: str
    criticality: str
    rationale: str = ""


class TTPExtract(BaseModel):
    product: str
    process_type: str
    cqas: list[CQARecord]
    parameters: list[ProcessParameter]
    equipment_map: dict[str, str] = {}   # unit_op -> equipment_name


# ─────────────────────────────────────────────────────────────────
# Criticality classification rules (Step 1 fallback / LLM prompt)
# ─────────────────────────────────────────────────────────────────

CQA_IMPACT_KEYWORDS = {
    "CPP":  ["titer", "aggregation", "glycosylation", "galactosylation",
             "afucosylation", "high mannose", "hcp", "host cell protein",
             "cell viability"],
    "KPP":  ["process performance", "glucose", "osmolality", "viable cell density",
             "inoculation", "harvest", "feed rate"],
}

def classify_criticality(linked_cqas: list[str], existing: str) -> str:
    """
    Fallback rule-based criticality if TTP doesn't label a parameter.
    Rule: linked to CQA → CPP; linked to process performance CQA → KPP; else Non-critical.
    ASSUMPTION-1: Parameters with no linked CQAs and not labeled in TTP are classified Non-critical.
    """
    if existing and existing.lower() in ("cpp", "kpp", "non-critical"):
        return existing
    combined = " ".join(linked_cqas).lower()
    for cqa_key in ["aggregation", "glycosylation", "galactosylation",
                    "afucosylation", "high mannose", "hcp"]:
        if cqa_key in combined:
            return "CPP"
    if any(k in combined for k in ["titer", "viability", "cell"]):
        return "KPP"
    return "Non-critical"


# ─────────────────────────────────────────────────────────────────
# Step 1 - TTP → Structured parameters
# ─────────────────────────────────────────────────────────────────

def load_demo_dataset(ttp_json_path: str, unit_op_filter: Optional[str] = None) -> TTPExtract:
    """
    Load from pre-structured JSON dataset (demo mode / A-Mab case study representative data).
    In production, this would be replaced by LLM extraction from raw TTP text.
    """
    with open(ttp_json_path, encoding="utf-8") as f:
        raw = json.load(f)

    cqas = [CQARecord(**c) for c in raw["cqas"]]
    parameters = []
    equipment_map = {}
    for uo in raw["unit_operations"]:
        equipment_map[uo["unit_op"]] = uo.get("equipment_name", uo["unit_op"])
        if unit_op_filter and uo["unit_op"] != unit_op_filter:
            continue
        for p in uo["parameters"]:
            parameters.append(ProcessParameter(
                unit_op=uo["unit_op"],
                name=p["name"],
                setpoint=p["setpoint"],
                range=p["range"],
                unit=p["unit"],
                control_method=p["control_method"],
                criticality=classify_criticality(p.get("linked_cqas", []), p.get("criticality", "")),
                linked_cqas=p.get("linked_cqas", []),
            ))

    return TTPExtract(
        product=raw["product"],
        process_type=raw["process_type"],
        cqas=cqas,
        parameters=parameters,
        equipment_map=equipment_map,
    )


def extract_parameters_via_llm(ttp_text: str, unit_op: str) -> TTPExtract:
    """
    Step 1: Use Claude to extract structured process parameters from raw TTP text.
    Returns a TTPExtract with structured parameters for the requested unit operation.
    """
    import anthropic

    client = anthropic.Anthropic()

    system_prompt = """You are a pharmaceutical process engineer expert in biologics manufacturing.
Extract ALL process parameters from the Technology Transfer Package (TTP) text provided.
For each parameter, classify criticality as follows:
- CPP: parameter that impacts a CQA (aggregation, glycosylation, afucosylation, high mannose, HCP, cell viability, titer)
- KPP: parameter affecting process performance but not directly impacting product quality CQAs
- Non-critical: parameters not impacting CQAs or process performance

Return ONLY valid JSON in this exact schema (no extra text):
{
  "product": "string",
  "process_type": "string",
  "cqas": [{"name": "string", "criticality": "Critical|Non-critical", "rationale": "string"}],
  "parameters": [
    {
      "unit_op": "string",
      "name": "string",
      "setpoint": "string",
      "range": "string",
      "unit": "string",
      "control_method": "string",
      "criticality": "CPP|KPP|Non-critical",
      "linked_cqas": ["string"]
    }
  ]
}"""

    user_prompt = f"""Extract all process parameters for the unit operation: {unit_op}

TTP TEXT:
{ttp_text[:40000]}
"""

    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[{"role": "user", "content": user_prompt}],
        system=system_prompt,
    )

    raw_json = message.content[0].text.strip()
    # Strip markdown code fences if present
    if raw_json.startswith("```"):
        raw_json = raw_json.split("```")[1]
        if raw_json.startswith("json"):
            raw_json = raw_json[4:]
    data = json.loads(raw_json)
    return TTPExtract(**data)


# ─────────────────────────────────────────────────────────────────
# Step 2 - Parameter → URS requirement translation rules
# ─────────────────────────────────────────────────────────────────

def _accuracy_rule(control_range_str: str, unit: str) -> str:
    """
    Rule: probe accuracy ≤ 1/10th of the control range.
    ASSUMPTION-2: Control range is symmetric about setpoint; derived from TTP range field.
    """
    try:
        parts = control_range_str.replace("≥", "").replace("≤", "").split("–")
        if len(parts) == 2:
            lo = float(parts[0].strip())
            hi = float(parts[1].strip())
            span = hi - lo
            accuracy = span / 10.0
            # Round to 2 sig figs
            return f"≤ {accuracy:.3g} {unit}"
    except Exception:
        pass
    return f"Per calibration SOP (< 1/10th of control range)"


def translate_parameter_to_urs(param: ProcessParameter, req_base_num: int) -> dict:
    """
    Apply biologics translation rules to generate URS requirements from a ProcessParameter.
    Returns a dict ready for the Jinja2 template.
    """
    criticality_tag = {"CPP": "**[CPP]**", "KPP": "[KPP]", "Non-critical": ""}.get(
        param.criticality, ""
    )
    urs_requirements = []
    rn = req_base_num

    # --- Generic: setpoint and range must be achievable
    urs_requirements.append({
        "text": f"The system SHALL maintain {param.name} at setpoint {param.setpoint} {param.unit} "
                f"within the operating range {param.range} {param.unit} under normal process conditions.",
        "verification": "Operational Qualification (OQ) challenge test",
        "acceptance_criterion": f"{param.name} measured value within {param.range} {param.unit} for ≥ 95% of run duration",
    })
    rn += 1

    # --- Parameter-specific rules
    name_lc = param.name.lower()

    if "ph" in name_lc and "ph" == name_lc[:2]:
        accuracy = _accuracy_rule(param.range, "pH units")
        urs_requirements.append({
            "text": f"The pH measurement system SHALL have an accuracy of {accuracy} "
                    f"(≤ 1/10th of control range). "
                    f"Probe SHALL support in-situ steam sterilization and autoclave, "
                    f"with two-point calibration before each batch.",
            "verification": "IQ/OQ calibration verification; pH calibration certificate",
            "acceptance_criterion": f"Calibration error ≤ {accuracy} at pH 4.0, 7.0, and 10.0 reference buffers",
        })
        urs_requirements.append({
            "text": f"pH control SHALL be effected via CO₂ sparging (for downward correction) and "
                    f"base addition (NaHCO₃ or Na₂CO₃ as specified in TTP) via peristaltic pump, "
                    f"with independent control loops for each correction direction. "
                    f"Control system SHALL prevent simultaneous acid and base addition.",
            "verification": "OQ functional test",
            "acceptance_criterion": "pH holds setpoint ± 0.05 pH units during simulated process run",
        })

    elif "dissolved oxygen" in name_lc or name_lc == "do":
        accuracy = _accuracy_rule(param.range, "% sat")
        urs_requirements.append({
            "text": f"The DO measurement system SHALL have an accuracy of {accuracy} "
                    f"after two-point (0% / 100%) calibration before each batch.",
            "verification": "OQ calibration test",
            "acceptance_criterion": f"DO sensor reads within {accuracy} of reference at 0% and 100% saturation",
        })
        # DO cascade rule
        if "cascade" in param.control_method.lower() or "o₂" in param.control_method.lower():
            urs_requirements.append({
                "text": "The DO control system SHALL implement a gas overlay cascade strategy: "
                        "Stage 1: air flow (macro-sparger), Stage 2: O₂ enrichment (micro-sparger), "
                        "Stage 3: agitation increase. "
                        "The system SHALL require INDEPENDENT, separately calibrated mass flow controllers (MFCs) "
                        "for O₂ and air supply lines. Each MFC SHALL have accuracy ≤ 2% of full scale.",
                "verification": "OQ MFC calibration + cascade function test",
                "acceptance_criterion": "DO maintains setpoint ± 5% sat during simulated consumption step; "
                                        "each gas stage activates in sequence without overlap",
            })

    elif "temperature" in name_lc or "temp" in name_lc:
        accuracy = _accuracy_rule(param.range, "°C")
        urs_requirements.append({
            "text": f"Temperature sensors (Pt100 or equivalent) SHALL have accuracy of {accuracy} "
                    f"(≤ 1/10th of control range) traceable to NIST/national standards.",
            "verification": "IQ sensor calibration certificate + OQ temperature mapping",
            "acceptance_criterion": f"All mapped locations within {accuracy} of setpoint at steady state",
        })
        if "shift" in name_lc:
            urs_requirements.append({
                "text": "The control system SHALL support programmed temperature ramp/shift steps. "
                        "The temperature shift profile (time, target, ramp rate) SHALL be configurable "
                        "as a recipe parameter. Ramp rate SHALL be controllable to ± 0.5 °C/hr.",
                "verification": "OQ recipe execution test",
                "acceptance_criterion": "Temperature shift occurs at programmed time ± 15 min; "
                                        "reaches target within ± 0.5 °C",
            })

    elif "agitation" in name_lc or "rpm" in unit_lc if (unit_lc := param.unit.lower()) else False:
        urs_requirements.append({
            "text": f"Agitation control SHALL maintain impeller speed within {param.range} {param.unit}. "
                    f"If DO cascade is configured, agitation SHALL participate as a cascade stage "
                    f"and be controllable by the DO control loop.",
            "verification": "OQ agitation calibration + DO cascade function test",
            "acceptance_criterion": f"Measured RPM within ± 2% of setpoint; "
                                    f"cascade activation verified",
        })

    elif "feed" in name_lc:
        urs_requirements.append({
            "text": f"Feed pumps SHALL be calibrated gravimetrically before use. "
                    f"Pump accuracy SHALL be ≤ 2% of target rate over the operational range. "
                    f"If glucose feedback control is specified, the system SHALL accept analogue or "
                    f"digital signal from at-line glucose analyser and adjust pump rate automatically.",
            "verification": "OQ pump calibration; IQ/OQ feedback loop test",
            "acceptance_criterion": "Pump delivers ± 2% of setpoint rate; feedback correction within 1 cycle time",
        })

    elif "glucose" in name_lc:
        urs_requirements.append({
            "text": "At-line glucose analyser integration SHALL provide readings at ≤ 2 hr intervals "
                    "with auto-import to DCS/SCADA. Analyser SHALL be calibrated per manufacturer SOP "
                    "at start of each production run.",
            "verification": "IQ/OQ integration test; calibration record review",
            "acceptance_criterion": "Glucose value transmitted to DCS within 5 min of measurement; "
                                    "calibration error ≤ 5 mg/dL",
        })

    elif "back pressure" in name_lc:
        urs_requirements.append({
            "text": "Back-pressure regulator SHALL maintain headspace pressure within "
                    f"{param.range} {param.unit}. "
                    "High-pressure interlock SHALL alarm and initiate safe shutdown if pressure "
                    "exceeds upper limit by > 0.2 bar.",
            "verification": "OQ pressure hold test; interlock functional test",
            "acceptance_criterion": f"Pressure held within range; interlock trips at upper limit + 0.2 bar",
        })

    elif "osmolality" in name_lc:
        urs_requirements.append({
            "text": "Osmolality SHALL be monitored at minimum at Day 0, Day 3, and harvest. "
                    "Instrument accuracy SHALL be ≤ 5 mOsm/kg.",
            "verification": "IQ instrument calibration record",
            "acceptance_criterion": "Osmolality measurements within range per batch record",
        })

    elif "viability" in name_lc or "harvest" in name_lc:
        urs_requirements.append({
            "text": "Automated cell counting system (e.g. Vi-Cell or equivalent) SHALL be integrated "
                    "or sampled at-line. Harvest trigger SHALL be configurable as a process alarm "
                    "that alerts operator when viability drops below threshold.",
            "verification": "OQ trigger test with simulated viability input",
            "acceptance_criterion": "Alarm triggers within one sample cycle of threshold being crossed",
        })

    # CPP: mandatory batch record capture
    if param.criticality == "CPP":
        urs_requirements.append({
            "text": f"**[21 CFR Part 11 / GMP]** All {param.name} data SHALL be captured at ≤ 1 min intervals "
                    f"in the batch electronic record. Data SHALL be retained for ≥ 15 years, "
                    f"tamper-evident, and audit-trailed. Manual overrides SHALL require dual electronic signature.",
            "verification": "IQ/OQ data integrity test; audit trail review",
            "acceptance_criterion": "100% of CPP data logged; audit trail shows all entries with timestamp, "
                                    "user ID, and reason for change",
        })

    return {
        "parameter": param.name,
        "criticality": param.criticality,
        "criticality_tag": criticality_tag,
        "setpoint": param.setpoint,
        "operating_range": param.range,
        "unit": param.unit,
        "control_method": param.control_method,
        "linked_cqas": param.linked_cqas,
        "urs_requirements": urs_requirements,
    }


# ─────────────────────────────────────────────────────────────────
# Instrumentation, alarms, boilerplate builders
# ─────────────────────────────────────────────────────────────────

def build_instruments(parameters: list[ProcessParameter], unit_op_abbrev: str) -> list[dict]:
    instruments = []
    counter = 1
    for p in parameters:
        name_lc = p.name.lower()
        if "ph" in name_lc and name_lc[:2] == "ph":
            instruments.append({
                "tag": f"{unit_op_abbrev}-PHT-{counter:03d}",
                "type": "pH sensor (in-situ, steam-sterilizable)",
                "parameter": "pH",
                "range": "2 – 12 pH units",
                "accuracy": _accuracy_rule(p.range, "pH"),
                "cal_interval": "Per batch (pre-use)",
            })
            counter += 1
        elif "dissolved oxygen" in name_lc:
            instruments.append({
                "tag": f"{unit_op_abbrev}-DOT-{counter:03d}",
                "type": "Optical or polarographic DO sensor",
                "parameter": "Dissolved Oxygen",
                "range": "0 – 100 % saturation",
                "accuracy": _accuracy_rule(p.range, "% sat"),
                "cal_interval": "Per batch (pre-use, two-point)",
            })
            counter += 1
        elif "temperature" in name_lc and "shift" not in name_lc:
            instruments.append({
                "tag": f"{unit_op_abbrev}-TT-{counter:03d}",
                "type": "Pt100 RTD (tri-clamp, in-situ)",
                "parameter": "Temperature",
                "range": "10 – 50 °C",
                "accuracy": _accuracy_rule(p.range, "°C"),
                "cal_interval": "Annual + post-maintenance",
            })
            counter += 1
        elif "agitation" in name_lc:
            instruments.append({
                "tag": f"{unit_op_abbrev}-ST-{counter:03d}",
                "type": "Tachometer / motor encoder",
                "parameter": "Agitation (RPM)",
                "range": "0 – 400 RPM",
                "accuracy": "± 2 RPM",
                "cal_interval": "Annual",
            })
            counter += 1
        elif "back pressure" in name_lc:
            instruments.append({
                "tag": f"{unit_op_abbrev}-PT-{counter:03d}",
                "type": "Pressure transmitter (flush diaphragm)",
                "parameter": "Headspace Pressure",
                "range": "0 – 2 bar(g)",
                "accuracy": "± 0.01 bar",
                "cal_interval": "Annual",
            })
            counter += 1
    return instruments


def build_alarms(parameters: list[ProcessParameter], unit_op_abbrev: str) -> list[dict]:
    alarms = []
    counter = 1
    for p in parameters:
        if p.criticality in ("CPP", "KPP"):
            # Parse range for high/low
            parts = p.range.replace("≥", "").replace("≤", "").split("–")
            lo_hi = []
            try:
                if len(parts) == 2:
                    lo_hi = [parts[0].strip(), parts[1].strip()]
                elif ">" in p.range:
                    lo_hi = [p.range.replace(">","").strip(), None]
            except Exception:
                pass

            if lo_hi:
                alarms.append({
                    "id": f"ALM-{unit_op_abbrev}-{counter:03d}",
                    "parameter": p.name,
                    "alarm_type": "Low alarm" if lo_hi[0] else "Low limit",
                    "setpoint": lo_hi[0] if lo_hi[0] else "N/A",
                    "unit": p.unit,
                    "action": "Alert operator; log event in batch record",
                })
                counter += 1
            if lo_hi and len(lo_hi) > 1 and lo_hi[1]:
                alarms.append({
                    "id": f"ALM-{unit_op_abbrev}-{counter:03d}",
                    "parameter": p.name,
                    "alarm_type": "High alarm",
                    "setpoint": lo_hi[1],
                    "unit": p.unit,
                    "action": "Alert operator; log event; initiate corrective action per SOP",
                })
                counter += 1
    return alarms


STANDARD_DATA_INTEGRITY_REQS = [
    {"id": "DI-001", "text": "The control system SHALL be 21 CFR Part 11 / EU Annex 11 compliant. "
                              "All electronic records SHALL be tamper-evident with audit trail."},
    {"id": "DI-002", "text": "User access SHALL be controlled by role-based access with individual "
                              "named accounts. Shared/generic accounts are prohibited."},
    {"id": "DI-003", "text": "The system SHALL prevent or detect deletion or modification of original data. "
                              "Any correction SHALL be made as an amendment with original value preserved."},
    {"id": "DI-004", "text": "System time SHALL be synchronized to a validated network time source (NTP). "
                              "Time stamps SHALL include date, time (HH:MM:SS), and time zone."},
]

STANDARD_DOC_REQS = [
    {"id": "DOC-001", "text": "Electronic Batch Record (EBR) SHALL capture all CPP and KPP process data "
                               "automatically with ≤ 1 min resolution throughout the run."},
    {"id": "DOC-002", "text": "System SHALL generate a process summary report at run end including: "
                               "time-trend charts for all CPPs, KPPs, alarm log, and operator entries."},
    {"id": "DOC-003", "text": "Calibration records for all instruments SHALL be linked to the EBR "
                               "and traceable to the batch they support."},
]

STANDARD_CLEANING_REQS = [
    {"id": "CL-001", "text": "All product-contact surfaces SHALL be CIP-able or SIP-able where specified. "
                              "CIP/SIP programs SHALL be validated per cleaning validation protocol."},
    {"id": "CL-002", "text": "The system SHALL support automated CIP with temperature, conductivity, "
                              "and time monitoring. CIP parameters SHALL be logged in the EBR."},
    {"id": "CL-003", "text": "Vessel and associated piping SHALL achieve SAL 10E-6 after SIP cycle. "
                              "F₀ ≥ 12 min SHALL be verified during SIP validation."},
]


# ─────────────────────────────────────────────────────────────────
# Step 2 - Render URS
# ─────────────────────────────────────────────────────────────────

def generate_urs(
    extract: TTPExtract,
    unit_op: str,
    template_path: str,
    doc_number: str = "URS-M1-001",
) -> str:
    unit_op_abbrev = "".join(w[0] for w in unit_op.split() if w).upper()[:4]

    # Collect parameters for this UO
    params = [p for p in extract.parameters if p.unit_op == unit_op]
    if not params:
        raise ValueError(f"No parameters found for unit operation '{unit_op}'. "
                         f"Available: {list(set(p.unit_op for p in extract.parameters))}")

    # Identify impacted CQAs
    all_cqa_names = set()
    for p in params:
        all_cqa_names.update(p.linked_cqas)
    impacted_cqas = [c for c in extract.cqas if c.name in all_cqa_names
                     or any(word in c.name for word in ["Aggregation", "Galactosylation", "Viability", "Titer"])]

    # Build requirement blocks
    requirements = []
    for i, p in enumerate(params):
        req = translate_parameter_to_urs(p, req_base_num=(i + 1) * 10)
        requirements.append(req)

    instruments = build_instruments(params, unit_op_abbrev)
    alarms = build_alarms(params, unit_op_abbrev)

    # Identify CPPs for scope narrative
    cpps = [p.name for p in params if p.criticality == "CPP"]
    kpps = [p.name for p in params if p.criticality == "KPP"]
    scope_narrative = (
        f"This {unit_op} is a GMP-classified process step for the fed-batch upstream culture of "
        f"{extract.product}. "
        f"Critical Process Parameters (CPPs) for this unit operation are: "
        f"{', '.join(cpps) if cpps else 'None identified'}. "
        f"Key Performance Parameters (KPPs) are: {', '.join(kpps) if kpps else 'None identified'}."
    )

    assumptions = [
        "Representative A-Mab case study parameters used as TTP source (CMC Biotech WG v2.1). "
        "Scale and control ranges are illustrative; confirm against site-specific TTP revision.",
        "Probe accuracy rule applied as ≤ 1/10th of TTP control range per ICH Q8(R2) design space principles.",
        "DO cascade stages (Stage 1: air, Stage 2: O2 enrichment, Stage 3: agitation) assumed based on TTP control method text. "
        "Confirm cascade sequence and limits with process engineer before procurement.",
        "Instrument tag numbers use placeholder abbreviations; replace with P&ID tag scheme before issue.",
        "21 CFR Part 11 / EU Annex 11 applicability assumed for all GMP electronic records.",
    ]

    equipment_name = extract.equipment_map.get(unit_op, unit_op)

    urs_context = {
        "document_number": doc_number,
        "title": f"{equipment_name} - User Requirements Specification",
        "version": "0.1 DRAFT (AI-Generated)",
        "date": str(date.today()),
        "unit_operation": unit_op,
        "equipment_name": equipment_name,
        "equipment_class": equipment_name,
        "nominal_scale": next((p.range for p in params if False), "Per TTP"),
        "prepared_by": "Tech Transfer AI Module 1 AI Tool",
        "product_name": extract.product,
        "process_type": extract.process_type,
        "scope_narrative": scope_narrative,
        "impacted_cqas": [c.dict() for c in impacted_cqas],
        "requirements": requirements,
        "instruments": instruments,
        "alarms": alarms,
        "cleaning_requirements": STANDARD_CLEANING_REQS,
        "data_integrity_requirements": STANDARD_DATA_INTEGRITY_REQS,
        "documentation_requirements": STANDARD_DOC_REQS,
        "assumptions": assumptions,
    }

    env = Environment(
        loader=FileSystemLoader(str(Path(template_path).parent)),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template(Path(template_path).name)
    return template.render(urs=urs_context)


# ─────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Tech Transfer AI Module 1 - TTP → URS pipeline")
    parser.add_argument("--demo", action="store_true",
                        help="Run in demo mode using embedded A-Mab dataset (no API key needed)")
    parser.add_argument("--ttp-text", type=str,
                        help="Path to raw TTP text file (triggers LLM extraction)")
    parser.add_argument("--unit-op", type=str, default="Production Bioreactor",
                        help="Unit operation to generate URS for")
    parser.add_argument("--dataset", type=str,
                        default=str(Path(__file__).parent / "amab_ttp_dataset.json"),
                        help="Path to TTP JSON dataset (demo mode)")
    parser.add_argument("--template", type=str,
                        default=str(Path(__file__).parent / "urs_template.j2"),
                        help="Path to Jinja2 URS template")
    parser.add_argument("--output", type=str,
                        help="Output file path (default: stdout)")
    parser.add_argument("--all-unit-ops", action="store_true",
                        help="Generate URS for all unit operations in dataset")
    args = parser.parse_args()

    if args.demo or not args.ttp_text:
        print(f"[INFO] Demo mode - loading A-Mab dataset from {args.dataset}", file=sys.stderr)
        # Load all unit ops if requested
        if args.all_unit_ops:
            with open(args.dataset, encoding="utf-8") as f:
                raw = json.load(f)
            unit_ops = [uo["unit_op"] for uo in raw["unit_operations"]]
        else:
            unit_ops = [args.unit_op]

        outputs = []
        for uo in unit_ops:
            print(f"[INFO] Extracting parameters for: {uo}", file=sys.stderr)
            extract = load_demo_dataset(args.dataset, unit_op_filter=uo)
            doc_num = f"URS-M1-{unit_ops.index(uo)+1:03d}"
            urs_text = generate_urs(extract, uo, args.template, doc_number=doc_num)
            outputs.append(urs_text)

        final = "\n\n---\n\n".join(outputs)
    else:
        print(f"[INFO] LLM mode - extracting from {args.ttp_text}", file=sys.stderr)
        with open(args.ttp_text, encoding="utf-8") as f:
            ttp_text = f.read()
        extract = extract_parameters_via_llm(ttp_text, args.unit_op)
        final = generate_urs(extract, args.unit_op, args.template)

    if args.output:
        Path(args.output).write_text(final)
        print(f"[INFO] URS written to {args.output}", file=sys.stderr)
    else:
        print(final)


if __name__ == "__main__":
    main()
