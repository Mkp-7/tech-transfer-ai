"""
Module 4: Deviation and CAPA Analysis
======================================
Pulls FDA inspection citations and recall data for a CDMO, scores each unit op
for risk, and generates a CAPA register and risk heat map.

Environment variables required:
    FDA_DD_USER   - your email (Authorization-User for FDA Data Dashboard)
    FDA_DD_KEY    - key FDA emailed you (Authorization-Key for FDA Data Dashboard)

Optional:
    FDA_PCB_KEY   - Product Code Builder API key (for product code filtering)
"""

import json
import os
import urllib.request
import urllib.error
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

DATA_DIR = Path(__file__).parent / "data"
CFR_MAP_PATH = DATA_DIR / "cfr_to_unit_op.json"
CAPA_TEMPLATE_PATH = DATA_DIR / "capa_templates.json"

DD_BASE = "https://api-datadashboard.fda.gov/v1"
OPENFDA_BASE = "https://api.fda.gov"

# How many industry-wide Biologics baseline citations to pull (max 5000 per request)
BASELINE_ROWS = 5000
# Max citations to pull per CDMO site
SITE_ROWS = 5000

UNIT_OPS = ["bioreactor", "tff", "chromatography", "viral_inactivation"]

RISK_WEIGHTS = {
    "industry_frequency": 0.40,
    "site_specific":      0.40,
    "module2_3_flags":    0.20,
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class InspectionSummary:
    fei_number: str
    site_name: str
    country: str
    total_inspections: int = 0
    nai: int = 0
    vai: int = 0
    oai: int = 0
    last_inspection_date: str = ""
    has_warning_letter: bool = False

    @property
    def oai_ratio(self):
        if self.total_inspections == 0:
            return 0.0
        return self.oai / self.total_inspections

    @property
    def site_health_score(self):
        """0 (clean) to 100 (poor). Used as a multiplier in risk scoring."""
        base = self.oai_ratio * 60
        if self.has_warning_letter:
            base += 30
        if self.vai > 0:
            base += 10
        return min(100, base)


@dataclass
class CitationRecord:
    fei_number: str
    site_name: str
    country: str
    inspection_date: str
    cfr_number: str
    short_description: str


@dataclass
class UnitOpRisk:
    unit_op: str
    risk_score: float          # 0-100
    risk_tier: str             # High / Medium / Low
    top_cfr_clauses: list      # most frequent CFR clauses for this unit op
    industry_citation_count: int
    site_citation_count: int
    module_flags: list         # Yellow/Red gaps from modules 2 and 3


@dataclass
class CAPAEntry:
    unit_op: str
    category: str
    cfr_number: str
    cfr_description: str
    root_cause_theme: str
    corrective_action: str
    preventive_action: str
    owner_role: str
    verification_method: str
    risk_tier: str


@dataclass
class Module4Result:
    site_name: str
    fei_number: str
    inspection_summary: Optional[InspectionSummary]
    unit_op_risks: list[UnitOpRisk]
    capa_register: list[CAPAEntry]
    recall_summary: dict
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# FDA Data Dashboard client
# ---------------------------------------------------------------------------

def _dd_post(endpoint: str, body: dict, user: str, key: str) -> dict:
    req = urllib.request.Request(
        f"{DD_BASE}/{endpoint}",
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization-User": user,
            "Authorization-Key": key,
        },
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def fetch_site_citations(fei_number: str, user: str, key: str) -> list[CitationRecord]:
    body = {
        "start": 1,
        "rows": SITE_ROWS,
        "sort": "InspectionEndDate",
        "sortorder": "DESC",
        "returntotalcount": False,
        "columns": [
            "FEINumber", "LegalName", "CountryName",
            "InspectionEndDate", "ActCFRNumber", "ShortDescription",
        ],
        "filters": {"FEINumber": [fei_number]},
    }
    data = _dd_post("inspections_citations", body, user, key)
    return [
        CitationRecord(
            fei_number=r.get("FEINumber", ""),
            site_name=r.get("LegalName", ""),
            country=r.get("CountryName", ""),
            inspection_date=r.get("InspectionEndDate", ""),
            cfr_number=r.get("ActCFRNumber", ""),
            short_description=r.get("ShortDescription", ""),
        )
        for r in data.get("result", [])
    ]


def fetch_biologics_baseline(user: str, key: str) -> list[CitationRecord]:
    body = {
        "start": 1,
        "rows": BASELINE_ROWS,
        "sort": "InspectionEndDate",
        "sortorder": "DESC",
        "returntotalcount": False,
        "columns": [
            "FEINumber", "LegalName", "CountryName",
            "InspectionEndDate", "ActCFRNumber", "ShortDescription",
        ],
        "filters": {"ProgramArea": ["Biologics"]},
    }
    data = _dd_post("inspections_citations", body, user, key)
    return [
        CitationRecord(
            fei_number=r.get("FEINumber", ""),
            site_name=r.get("LegalName", ""),
            country=r.get("CountryName", ""),
            inspection_date=r.get("InspectionEndDate", ""),
            cfr_number=r.get("ActCFRNumber", ""),
            short_description=r.get("ShortDescription", ""),
        )
        for r in data.get("result", [])
    ]


def fetch_site_inspection_history(fei_number: str, user: str, key: str) -> InspectionSummary:
    body = {
        "start": 1,
        "rows": 100,
        "sort": "InspectionEndDate",
        "sortorder": "DESC",
        "returntotalcount": True,
        "columns": [
            "FEINumber", "LegalName", "CountryName",
            "InspectionEndDate", "Classification",
        ],
        "filters": {"FEINumber": [fei_number]},
    }
    try:
        data = _dd_post("inspections_classifications", body, user, key)
    except Exception:
        return InspectionSummary(fei_number=fei_number, site_name="", country="")

    rows = data.get("result", [])
    if not rows:
        return InspectionSummary(fei_number=fei_number, site_name="", country="")

    summary = InspectionSummary(
        fei_number=fei_number,
        site_name=rows[0].get("LegalName", ""),
        country=rows[0].get("CountryName", ""),
        total_inspections=len(rows),
        last_inspection_date=rows[0].get("InspectionEndDate", ""),
    )
    for r in rows:
        c = (r.get("Classification") or "").upper()
        if "NAI" in c:
            summary.nai += 1
        elif "OAI" in c:
            summary.oai += 1
        elif "VAI" in c:
            summary.vai += 1
    return summary


# ---------------------------------------------------------------------------
# openFDA recalls client
# ---------------------------------------------------------------------------

def fetch_site_recalls(site_name: str) -> dict:
    """
    Returns a summary of drug recalls associated with the site name.
    Uses a loose search since openFDA recall records use recalling_firm.
    """
    # Encode spaces as + for the search query
    encoded = urllib.parse.quote(f'"{site_name}"')
    url = (
        f"{OPENFDA_BASE}/drug/enforcement.json"
        f"?search=recalling_firm:{encoded}&limit=5"
    )
    try:
        import urllib.parse
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r)
        total = data.get("meta", {}).get("results", {}).get("total", 0)
        entries = [
            {
                "product": rec.get("product_description", "")[:80],
                "reason": rec.get("reason_for_recall", "")[:100],
                "classification": rec.get("classification", ""),
                "date": rec.get("recall_initiation_date", ""),
            }
            for rec in data.get("results", [])
        ]
        return {"total": total, "recent": entries}
    except Exception:
        return {"total": 0, "recent": []}


# ---------------------------------------------------------------------------
# CFR mapping helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_cfr_index(cfr_map: dict) -> list[tuple[str, dict]]:
    """Return (prefix, entry) sorted longest-first for greedy matching."""
    return sorted(
        [(k, v) for k, v in cfr_map.items() if not k.startswith("_")],
        key=lambda x: len(x[0]),
        reverse=True,
    )


def lookup_cfr(cfr_number: str, cfr_index: list) -> Optional[dict]:
    for prefix, entry in cfr_index:
        if cfr_number.startswith(prefix):
            return entry
    return None


# ---------------------------------------------------------------------------
# Risk scoring
# ---------------------------------------------------------------------------

def compute_citation_frequencies(
    citations: list[CitationRecord],
    cfr_index: list,
) -> dict:
    """
    Returns {unit_op: {category: count}} across a list of citations.
    """
    freq = {op: defaultdict(int) for op in UNIT_OPS}
    for c in citations:
        entry = lookup_cfr(c.cfr_number, cfr_index)
        if not entry:
            continue
        for op in entry.get("unit_ops", []):
            if op in freq:
                freq[op][entry["category"]] += 1
    return freq


def score_unit_ops(
    industry_freq: dict,
    site_freq: dict,
    inspection_summary: Optional[InspectionSummary],
    module_flags: dict,  # {unit_op: [flag_description, ...]}
    site_citations: list[CitationRecord],
    cfr_index: list,
) -> list[UnitOpRisk]:
    """
    Returns a UnitOpRisk for each unit op, sorted by score descending.
    """
    # Normalize industry frequencies to a 0-100 scale
    max_industry = max(
        (sum(cat_counts.values()) for cat_counts in industry_freq.values()),
        default=1,
    )

    results = []
    for op in UNIT_OPS:
        ind_total = sum(industry_freq.get(op, {}).values())
        site_total = sum(site_freq.get(op, {}).values())
        flags = module_flags.get(op, [])

        ind_score = (ind_total / max_industry) * 100 if max_industry > 0 else 0

        # Site score amplified by inspection health
        health_mult = 1 + ((inspection_summary.site_health_score / 100) if inspection_summary else 0)
        max_site = max(
            (sum(sf.values()) for sf in site_freq.values()),
            default=1,
        )
        site_score = min(100, (site_total / max(max_site, 1)) * 100 * health_mult)

        flag_score = min(100, len(flags) * 25)  # 25 pts per flag, max 100

        total_score = (
            ind_score * RISK_WEIGHTS["industry_frequency"]
            + site_score * RISK_WEIGHTS["site_specific"]
            + flag_score * RISK_WEIGHTS["module2_3_flags"]
        )

        if total_score >= 50:
            tier = "High"
        elif total_score >= 25:
            tier = "Medium"
        else:
            tier = "Low"

        # Top CFR clauses for this unit op at the site
        op_citations = [
            c for c in site_citations
            if (lookup_cfr(c.cfr_number, cfr_index) or {}).get("unit_ops", [])
            and op in (lookup_cfr(c.cfr_number, cfr_index) or {}).get("unit_ops", [])
        ]
        cfr_counts: dict[str, int] = defaultdict(int)
        for c in op_citations:
            cfr_counts[c.cfr_number] += 1
        top_cfr = sorted(cfr_counts, key=cfr_counts.get, reverse=True)[:5]

        results.append(UnitOpRisk(
            unit_op=op,
            risk_score=round(total_score, 1),
            risk_tier=tier,
            top_cfr_clauses=top_cfr,
            industry_citation_count=ind_total,
            site_citation_count=site_total,
            module_flags=flags,
        ))

    return sorted(results, key=lambda x: x.risk_score, reverse=True)


# ---------------------------------------------------------------------------
# CAPA generation
# ---------------------------------------------------------------------------

def generate_capa_register(
    unit_op_risks: list[UnitOpRisk],
    site_name: str,
    site_citations: list[CitationRecord],
    cfr_index: list,
    capa_templates: dict,
) -> list[CAPAEntry]:
    """
    For each High and Medium unit op, generate one CAPA per distinct category.
    """
    capas = []
    for risk in unit_op_risks:
        if risk.risk_tier == "Low":
            continue

        # Find distinct categories cited for this unit op at the site
        categories_seen: dict[str, list[CitationRecord]] = defaultdict(list)
        for c in site_citations:
            entry = lookup_cfr(c.cfr_number, cfr_index)
            if not entry:
                continue
            if risk.unit_op in entry.get("unit_ops", []):
                categories_seen[entry["category"]].append(c)

        # If the unit op has risk from module flags but no site citations, use top industry category
        if not categories_seen and risk.module_flags:
            categories_seen["process_controls"] = []

        for category, citations in categories_seen.items():
            tmpl = capa_templates.get(category, capa_templates.get("process_controls", {}))
            if not tmpl:
                continue

            # Pick the most common CFR clause for this category+unit_op combination
            cfr_counts: dict[str, str] = {}
            for c in citations:
                cfr_counts[c.cfr_number] = c.short_description
            top_cfr = max(cfr_counts, key=lambda k: list(cfr_counts.keys()).count(k)) if cfr_counts else ""
            cfr_desc = cfr_counts.get(top_cfr, "")

            def fmt(text):
                return (
                    text
                    .replace("{unit_op}", risk.unit_op.replace("_", " ").title())
                    .replace("{site_name}", site_name)
                    .replace("{cfr}", top_cfr)
                )

            capas.append(CAPAEntry(
                unit_op=risk.unit_op,
                category=category,
                cfr_number=top_cfr,
                cfr_description=cfr_desc,
                root_cause_theme=fmt(tmpl.get("root_cause_theme", "")),
                corrective_action=fmt(tmpl.get("corrective_action", "")),
                preventive_action=fmt(tmpl.get("preventive_action", "")),
                owner_role=tmpl.get("owner_role", ""),
                verification_method=tmpl.get("verification_method", ""),
                risk_tier=risk.risk_tier,
            ))

    return capas


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_module4(
    fei_number: str,
    site_name: str = "",
    module2_flags: Optional[dict] = None,
    module3_flags: Optional[dict] = None,
) -> Module4Result:
    """
    Run the full Module 4 pipeline.

    Parameters
    ----------
    fei_number : str
        The FDA Establishment Identifier for the CDMO.
    site_name : str
        Display name for the site (for CAPA text). If empty, resolved from API.
    module2_flags : dict, optional
        {unit_op: [flag_description, ...]} from Module 2 gap analysis.
    module3_flags : dict, optional
        {unit_op: [flag_description, ...]} from Module 3 scale-up checks.
    """
    import urllib.parse

    dd_user = os.getenv("FDA_DD_USER")
    dd_key = os.getenv("FDA_DD_KEY")
    errors = []

    cfr_map = _load_json(CFR_MAP_PATH)
    capa_templates = _load_json(CAPA_TEMPLATE_PATH)
    cfr_index = build_cfr_index(cfr_map)

    # --- Step 1: Inspection history ---
    print(f"[M4] Fetching inspection history for FEI {fei_number}...")
    inspection_summary = None
    if dd_user and dd_key:
        try:
            inspection_summary = fetch_site_inspection_history(fei_number, dd_user, dd_key)
            if not site_name and inspection_summary.site_name:
                site_name = inspection_summary.site_name
        except Exception as e:
            errors.append(f"Inspection history fetch failed: {e}")
    else:
        errors.append("FDA_DD_USER / FDA_DD_KEY not set; skipping Data Dashboard calls.")

    # --- Step 2: Site-specific 483 citations ---
    print(f"[M4] Fetching 483 citations for FEI {fei_number}...")
    site_citations: list[CitationRecord] = []
    if dd_user and dd_key:
        try:
            site_citations = fetch_site_citations(fei_number, dd_user, dd_key)
            print(f"[M4]   {len(site_citations)} citations found for site.")
        except Exception as e:
            errors.append(f"Site citations fetch failed: {e}")

    # --- Step 3: Industry baseline ---
    print("[M4] Fetching Biologics industry baseline citations...")
    baseline_citations: list[CitationRecord] = []
    if dd_user and dd_key:
        try:
            baseline_citations = fetch_biologics_baseline(dd_user, dd_key)
            print(f"[M4]   {len(baseline_citations)} baseline citations fetched.")
        except Exception as e:
            errors.append(f"Baseline citations fetch failed: {e}")

    # --- Step 4: Score unit ops ---
    module_flags: dict = {}
    for op in UNIT_OPS:
        flags = []
        if module2_flags:
            flags.extend(module2_flags.get(op, []))
        if module3_flags:
            flags.extend(module3_flags.get(op, []))
        module_flags[op] = flags

    industry_freq = compute_citation_frequencies(baseline_citations, cfr_index)
    site_freq = compute_citation_frequencies(site_citations, cfr_index)

    unit_op_risks = score_unit_ops(
        industry_freq=industry_freq,
        site_freq=site_freq,
        inspection_summary=inspection_summary,
        module_flags=module_flags,
        site_citations=site_citations,
        cfr_index=cfr_index,
    )

    # --- Step 5: Recalls ---
    print(f"[M4] Fetching recall history for '{site_name}'...")
    recall_summary = {}
    try:
        recall_summary = fetch_site_recalls(site_name)
        print(f"[M4]   {recall_summary.get('total', 0)} recalls found.")
    except Exception as e:
        errors.append(f"Recall fetch failed: {e}")

    # --- Step 6: CAPA register ---
    capa_register = generate_capa_register(
        unit_op_risks=unit_op_risks,
        site_name=site_name,
        site_citations=site_citations,
        cfr_index=cfr_index,
        capa_templates=capa_templates,
    )
    print(f"[M4] Generated {len(capa_register)} CAPA entries.")

    return Module4Result(
        site_name=site_name,
        fei_number=fei_number,
        inspection_summary=inspection_summary,
        unit_op_risks=unit_op_risks,
        capa_register=capa_register,
        recall_summary=recall_summary,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# CLI quick-test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    fei = sys.argv[1] if len(sys.argv) > 1 else "3003949970"
    name = sys.argv[2] if len(sys.argv) > 2 else ""

    result = run_module4(fei_number=fei, site_name=name)

    print("\n=== INSPECTION SUMMARY ===")
    if result.inspection_summary:
        s = result.inspection_summary
        print(f"  Site:  {s.site_name} ({s.country})")
        print(f"  FEI:   {s.fei_number}")
        print(f"  Inspections: {s.total_inspections}  NAI={s.nai}  VAI={s.vai}  OAI={s.oai}")
        print(f"  Last:  {s.last_inspection_date}")
        print(f"  Health score: {s.site_health_score:.0f}/100")

    print("\n=== UNIT OP RISK SCORES ===")
    for r in result.unit_op_risks:
        print(f"  [{r.risk_tier:6}] {r.unit_op:25}  score={r.risk_score:5.1f}  "
              f"industry={r.industry_citation_count}  site={r.site_citation_count}  "
              f"flags={len(r.module_flags)}")

    print(f"\n=== CAPA REGISTER ({len(result.capa_register)} entries) ===")
    for c in result.capa_register[:5]:
        print(f"  [{c.risk_tier}] {c.unit_op} / {c.category}")
        print(f"    CFR: {c.cfr_number} - {c.cfr_description}")
        print(f"    Root cause: {c.root_cause_theme[:100]}")
        print()

    print(f"Recalls found: {result.recall_summary.get('total', 0)}")

    if result.errors:
        print("\nErrors:")
        for e in result.errors:
            print("  -", e)
