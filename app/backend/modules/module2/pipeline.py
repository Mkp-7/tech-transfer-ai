"""
Tech Transfer AI Module 2 - Gap Analysis Engine
====================================
Compares process requirements (URS parameters from Module 1) against
a CDMO's qualified operating ranges (from IQ/OQ/PQ records).

Gap classification follows PDA Technical Report No. 65 (2022):
  Green  - No gap: OQ qualified range fully brackets the required PAR.
  Yellow - Procedural gap: OQ range is narrower than required, but
           OEM-rated hardware limits cover the requirement.
           Resolution: OQ addendum / re-qualification protocol.
  Red    - Hardware gap: OEM hardware limits cannot meet the requirement.
           Resolution: process adaptation, equipment upgrade, or replacement.

Severity scoring follows criticality from the TTP/URS:
  Critical gap  - parameter is classified CPP (Critical Process Parameter)
  Major gap     - parameter is classified KPP (Key Performance Parameter)
  Minor gap     - parameter is classified Non-critical
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# ─────────────────────────────────────────────────────────────────
# Data models
# ─────────────────────────────────────────────────────────────────

@dataclass
class RequiredRange:
    """Process requirement extracted from the TTP / URS (Module 1 output)."""
    unit_op: str
    parameter: str
    setpoint: str
    required_range_str: str
    unit: str
    criticality: str          # CPP | KPP | Non-critical
    linked_cqas: list[str] = field(default_factory=list)
    required_min: Optional[float] = None
    required_max: Optional[float] = None


@dataclass
class CDMOParameter:
    """Single parameter from the CDMO OQ/IQ dataset."""
    name: str
    oem_min: float
    oem_max: float
    oq_qualified_min: float
    oq_qualified_max: float
    unit: str
    sensor_accuracy: str
    control_method: str
    instrument_tag: str
    pq_historical_min: Optional[float] = None
    pq_historical_max: Optional[float] = None
    pq_run_count: int = 0
    notes: str = ""


@dataclass
class CDMOEquipment:
    """Single piece of CDMO equipment with its qualified parameters."""
    unit_op: str
    equipment_id: str
    equipment_name: str
    description: str
    manufacturer: str
    model: str
    working_volume_L: Optional[float]
    suite_room: str
    qualification_status: str
    last_qualified_date: str
    next_calibration_due: str
    parameters: list[CDMOParameter] = field(default_factory=list)


@dataclass
class GapResult:
    """Result of comparing one process requirement against one CDMO parameter."""
    unit_op: str
    parameter: str
    criticality: str
    linked_cqas: list[str]

    # Process requirement
    required_range_str: str
    required_min: Optional[float]
    required_max: Optional[float]
    setpoint: str
    unit: str

    # CDMO capability
    equipment_id: str
    oq_qualified_min: float
    oq_qualified_max: float
    oem_min: float
    oem_max: float
    sensor_accuracy: str
    control_method: str
    instrument_tag: str
    pq_historical_min: Optional[float]
    pq_historical_max: Optional[float]
    pq_run_count: int

    # Gap assessment
    gap_color: str             # Green | Yellow | Red | Undetermined
    severity: str              # None | Minor | Major | Critical
    gap_description: str
    resolution_path: str
    action_required: str


@dataclass
class GapAnalysisResult:
    """Full gap analysis output for a selected unit operation."""
    unit_op: str
    ttp_equipment_name: str
    equipment_id: str
    equipment_name: str
    equipment_description: str
    qualification_status: str
    last_qualified_date: str
    next_calibration_due: str
    gap_results: list[GapResult] = field(default_factory=list)

    @property
    def critical_count(self) -> int:
        return sum(1 for r in self.gap_results if r.severity == "Critical")

    @property
    def major_count(self) -> int:
        return sum(1 for r in self.gap_results if r.severity == "Major")

    @property
    def minor_count(self) -> int:
        return sum(1 for r in self.gap_results if r.severity == "Minor")

    @property
    def pass_count(self) -> int:
        return sum(1 for r in self.gap_results if r.gap_color == "Green")

    @property
    def overall_status(self) -> str:
        if self.critical_count > 0:
            return "Critical gaps - transfer blocked pending resolution"
        if self.major_count > 0:
            return "Major gaps - transfer requires resolution plan"
        if self.minor_count > 0:
            return "Minor gaps - transfer may proceed with documented risk assessment"
        return "No gaps - facility fit confirmed"


# ─────────────────────────────────────────────────────────────────
# Range parsing helpers
# ─────────────────────────────────────────────────────────────────

def _parse_range(range_str: str) -> tuple[Optional[float], Optional[float]]:
    """
    Parse a range string like '35.5 – 37.5', '>= 60', '20 to 60', '0.3 – 0.7'
    into (min, max) floats.
    Returns (None, None) if the string cannot be parsed.
    """
    s = range_str.strip()

    # Handle one-sided constraints: "> 60", ">= 60", "< 10"
    ge_match = re.match(r"^[>≥]=?\s*([\d.]+)", s)
    le_match = re.match(r"^[<≤]=?\s*([\d.]+)", s)
    if ge_match:
        return float(ge_match.group(1)), None
    if le_match:
        return None, float(le_match.group(1))

    # Handle range with dash, en-dash, or "to": "35.5 – 37.5", "35.5-37.5", "35.5 to 37.5"
    range_match = re.search(r"([\d.]+)\s*(?:–|-|to)\s*([\d.]+)", s)
    if range_match:
        return float(range_match.group(1)), float(range_match.group(2))

    # Single numeric value: treat as exact setpoint with no range
    single = re.match(r"^([\d.]+)", s)
    if single:
        v = float(single.group(1))
        return v, v

    return None, None


# ─────────────────────────────────────────────────────────────────
# Dataset loaders
# ─────────────────────────────────────────────────────────────────

def load_ttp_requirements(ttp_json_path: str, unit_op_filter: Optional[str] = None) -> list[RequiredRange]:
    """
    Load process requirements from the TTP dataset (Module 1 input).
    Returns a list of RequiredRange objects for the requested unit operation.
    """
    with open(ttp_json_path, encoding="utf-8") as f:
        raw = json.load(f)

    requirements = []
    for uo in raw["unit_operations"]:
        if unit_op_filter and uo["unit_op"] != unit_op_filter:
            continue
        for p in uo["parameters"]:
            rmin, rmax = _parse_range(p["range"])
            requirements.append(RequiredRange(
                unit_op=uo["unit_op"],
                parameter=p["name"],
                setpoint=p["setpoint"],
                required_range_str=p["range"],
                unit=p["unit"],
                criticality=p.get("criticality", "Non-critical"),
                linked_cqas=p.get("linked_cqas", []),
                required_min=rmin,
                required_max=rmax,
            ))

    return requirements


def load_cdmo_equipment(equipment_json_path: str, unit_op_filter: Optional[str] = None) -> list[CDMOEquipment]:
    """
    Load CDMO equipment records from the synthetic equipment dataset.
    """
    with open(equipment_json_path, encoding="utf-8") as f:
        raw = json.load(f)

    equipment_list = []
    for eq in raw["equipment"]:
        if unit_op_filter and eq["unit_op"] != unit_op_filter:
            continue

        params = []
        for p in eq.get("parameters", []):
            params.append(CDMOParameter(
                name=p["name"],
                oem_min=float(p["oem_min"]),
                oem_max=float(p["oem_max"]),
                oq_qualified_min=float(p["oq_qualified_min"]),
                oq_qualified_max=float(p["oq_qualified_max"]),
                unit=p["unit"],
                sensor_accuracy=p.get("sensor_accuracy", ""),
                control_method=p.get("control_method", ""),
                instrument_tag=p.get("instrument_tag", ""),
                pq_historical_min=p.get("pq_historical_min"),
                pq_historical_max=p.get("pq_historical_max"),
                pq_run_count=p.get("pq_run_count", 0),
                notes=p.get("notes", ""),
            ))

        equipment_list.append(CDMOEquipment(
            unit_op=eq["unit_op"],
            equipment_id=eq["equipment_id"],
            equipment_name=eq.get("equipment_name", eq["equipment_id"]),
            description=eq["description"],
            manufacturer=eq["manufacturer"],
            model=eq["model"],
            working_volume_L=eq.get("working_volume_L"),
            suite_room=eq.get("suite_room", ""),
            qualification_status=eq.get("qualification_status", ""),
            last_qualified_date=eq.get("last_qualified_date", ""),
            next_calibration_due=eq.get("next_calibration_due", ""),
            parameters=params,
        ))

    return equipment_list


# ─────────────────────────────────────────────────────────────────
# Gap classification logic
# ─────────────────────────────────────────────────────────────────

_RESOLUTION_MAP = {
    "Green": {
        "resolution_path": "No action required.",
        "action_required": "Document as facility-fit confirmed in the gap analysis report.",
    },
    "Yellow": {
        "resolution_path": "Execute OQ addendum or re-qualification protocol to extend the qualified range to cover the process requirement.",
        "action_required": (
            "1. Confirm OEM hardware is rated for the required range (refer to equipment datasheet). "
            "2. Author an OQ addendum protocol covering the extended range. "
            "3. Execute challenge tests at the boundary conditions. "
            "4. QA review and approval of OQ addendum before process start. "
            "Reference: PDA TR-65, ISPE Baseline Guide Vol. 5."
        ),
    },
    "Red": {
        "resolution_path": "Process adaptation, capital equipment modification, or equipment replacement required.",
        "action_required": (
            "1. Assess whether process adaptation (e.g. adjusted setpoint or control strategy) "
            "can bring the requirement within the CDMO's hardware limits. "
            "2. If not, evaluate equipment upgrade (e.g. sensor replacement, sparger retrofit) "
            "or replacement with a qualified alternative. "
            "3. Document as a Critical gap in the facility-fit report and escalate to program leadership. "
            "Reference: PDA TR-65, FDA Process Validation Guidance (2011)."
        ),
    },
    "Undetermined": {
        "resolution_path": "Could not parse the required range. Manual review required.",
        "action_required": "Review the TTP parameter range string and assess manually.",
    },
}


def _severity_from_criticality(criticality: str, gap_color: str) -> str:
    """Map parameter criticality + gap color to severity label."""
    if gap_color == "Green":
        return "None"
    mapping = {
        "CPP": "Critical",
        "KPP": "Major",
        "Non-critical": "Minor",
    }
    return mapping.get(criticality, "Minor")


def compare_parameter(req: RequiredRange, cdmo_param: CDMOParameter, equipment_id: str) -> GapResult:
    """
    Compare one process requirement against one CDMO parameter record.
    Returns a GapResult with gap color, severity, description, and resolution path.
    """
    # Determine gap color
    gap_color = "Undetermined"
    gap_description = ""

    r_min = req.required_min
    r_max = req.required_max
    q_min = cdmo_param.oq_qualified_min
    q_max = cdmo_param.oq_qualified_max
    oem_min = cdmo_param.oem_min
    oem_max = cdmo_param.oem_max

    if r_min is None and r_max is None:
        gap_color = "Undetermined"
        gap_description = (
            f"Could not parse required range '{req.required_range_str}'. "
            "Manual review required."
        )
    else:
        # Check whether the required range is fully inside the OQ qualified range
        lower_ok = (r_min is None) or (r_min >= q_min)
        upper_ok = (r_max is None) or (r_max <= q_max)

        if lower_ok and upper_ok:
            gap_color = "Green"
            gap_description = (
                f"No gap. The required range {req.required_range_str} {req.unit} "
                f"falls within the CDMO OQ qualified range "
                f"{q_min} to {q_max} {cdmo_param.unit}."
            )
        else:
            # There is a gap. Check whether OEM hardware covers the requirement.
            oem_lower_ok = (r_min is None) or (r_min >= oem_min)
            oem_upper_ok = (r_max is None) or (r_max <= oem_max)

            if oem_lower_ok and oem_upper_ok:
                gap_color = "Yellow"
                # Build a human-readable description of which bound is out
                issues = []
                if not lower_ok:
                    issues.append(
                        f"lower bound {r_min} {req.unit} is below OQ qualified minimum {q_min} {cdmo_param.unit}"
                    )
                if not upper_ok:
                    issues.append(
                        f"upper bound {r_max} {req.unit} exceeds OQ qualified maximum {q_max} {cdmo_param.unit}"
                    )
                issue_str = " and ".join(issues)
                gap_description = (
                    f"Procedural gap. The required range {req.required_range_str} {req.unit} "
                    f"has {issue_str}. "
                    f"The CDMO OEM hardware ({cdmo_param.manufacturer if hasattr(cdmo_param, 'manufacturer') else 'equipment'}) "
                    f"is rated {oem_min} to {oem_max} {cdmo_param.unit}, which covers the requirement. "
                    "An OQ addendum is required to extend the qualified range."
                )
            else:
                gap_color = "Red"
                issues = []
                if not oem_lower_ok:
                    issues.append(
                        f"lower bound {r_min} {req.unit} is below OEM hardware minimum {oem_min} {cdmo_param.unit}"
                    )
                if not oem_upper_ok:
                    issues.append(
                        f"upper bound {r_max} {req.unit} exceeds OEM hardware maximum {oem_max} {cdmo_param.unit}"
                    )
                issue_str = " and ".join(issues)
                gap_description = (
                    f"Hardware gap. The required range {req.required_range_str} {req.unit} "
                    f"has {issue_str}. "
                    "The equipment cannot physically meet this requirement without modification or replacement."
                )

    severity = _severity_from_criticality(req.criticality, gap_color)
    res = _RESOLUTION_MAP.get(gap_color, _RESOLUTION_MAP["Undetermined"])

    return GapResult(
        unit_op=req.unit_op,
        parameter=req.parameter,
        criticality=req.criticality,
        linked_cqas=req.linked_cqas,
        required_range_str=req.required_range_str,
        required_min=req.required_min,
        required_max=req.required_max,
        setpoint=req.setpoint,
        unit=req.unit,
        equipment_id=equipment_id,
        oq_qualified_min=cdmo_param.oq_qualified_min,
        oq_qualified_max=cdmo_param.oq_qualified_max,
        oem_min=cdmo_param.oem_min,
        oem_max=cdmo_param.oem_max,
        sensor_accuracy=cdmo_param.sensor_accuracy,
        control_method=cdmo_param.control_method,
        instrument_tag=cdmo_param.instrument_tag,
        pq_historical_min=cdmo_param.pq_historical_min,
        pq_historical_max=cdmo_param.pq_historical_max,
        pq_run_count=cdmo_param.pq_run_count,
        gap_color=gap_color,
        severity=severity,
        gap_description=gap_description,
        resolution_path=res["resolution_path"],
        action_required=res["action_required"],
    )


# ─────────────────────────────────────────────────────────────────
# Main analysis runner
# ─────────────────────────────────────────────────────────────────

def run_gap_analysis(
    ttp_json_path: str,
    equipment_json_path: str,
    unit_op: str,
) -> GapAnalysisResult:
    """
    Run gap analysis for a single unit operation.

    Parameters matched by name (case-insensitive, stripped).
    Parameters in the TTP that have no matching CDMO record are flagged as
    'Undetermined - no CDMO record found'.
    Parameters in the CDMO dataset with no TTP requirement are ignored.
    """
    requirements = load_ttp_requirements(ttp_json_path, unit_op_filter=unit_op)
    if not requirements:
        raise ValueError(f"No TTP parameters found for unit operation '{unit_op}'.")

    # Capture TTP equipment_name from the raw dataset for display
    with open(ttp_json_path, encoding="utf-8") as _f:
        _ttp_raw = json.load(_f)
    _ttp_eq_name = next(
        (uo.get("equipment_name", unit_op) for uo in _ttp_raw["unit_operations"] if uo["unit_op"] == unit_op),
        unit_op,
    )

    equipment_list = load_cdmo_equipment(equipment_json_path, unit_op_filter=unit_op)
    if not equipment_list:
        raise ValueError(f"No CDMO equipment record found for unit operation '{unit_op}'.")

    eq = equipment_list[0]  # One equipment record per unit op in the demo dataset

    # Build a lookup of CDMO parameters by normalized name
    cdmo_lookup: dict[str, CDMOParameter] = {
        p.name.strip().lower(): p for p in eq.parameters
    }

    gap_results: list[GapResult] = []
    for req in requirements:
        norm_name = req.parameter.strip().lower()
        cdmo_param = cdmo_lookup.get(norm_name)

        if cdmo_param is None:
            # No matching CDMO record - flag as undetermined
            gap_results.append(GapResult(
                unit_op=req.unit_op,
                parameter=req.parameter,
                criticality=req.criticality,
                linked_cqas=req.linked_cqas,
                required_range_str=req.required_range_str,
                required_min=req.required_min,
                required_max=req.required_max,
                setpoint=req.setpoint,
                unit=req.unit,
                equipment_id=eq.equipment_id,
                oq_qualified_min=float("nan"),
                oq_qualified_max=float("nan"),
                oem_min=float("nan"),
                oem_max=float("nan"),
                sensor_accuracy="",
                control_method="",
                instrument_tag="",
                pq_historical_min=None,
                pq_historical_max=None,
                pq_run_count=0,
                gap_color="Undetermined",
                severity=_severity_from_criticality(req.criticality, "Undetermined"),
                gap_description=(
                    f"No CDMO equipment record found for parameter '{req.parameter}' "
                    f"in unit operation '{unit_op}'. Manual review required."
                ),
                resolution_path="Manual review required - no CDMO data available.",
                action_required=(
                    "Request the relevant IQ/OQ section from the CDMO for this parameter "
                    "and assess manually."
                ),
            ))
        else:
            gap_results.append(compare_parameter(req, cdmo_param, eq.equipment_id))

    return GapAnalysisResult(
        unit_op=unit_op,
        ttp_equipment_name=_ttp_eq_name,
        equipment_id=eq.equipment_id,
        equipment_name=eq.equipment_name,
        equipment_description=eq.description,
        qualification_status=eq.qualification_status,
        last_qualified_date=eq.last_qualified_date,
        next_calibration_due=eq.next_calibration_due,
        gap_results=gap_results,
    )


def list_unit_operations(equipment_json_path: str) -> list[dict]:
    """Return list of unit operations with equipment names from the CDMO equipment dataset."""
    with open(equipment_json_path, encoding="utf-8") as f:
        raw = json.load(f)
    return [
        {"unit_op": eq["unit_op"], "equipment_name": eq.get("equipment_name", eq["unit_op"])}
        for eq in raw["equipment"]
    ]
