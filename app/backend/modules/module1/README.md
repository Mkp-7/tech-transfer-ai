# Tech Transfer AI Module 1 — TTP Parsing & URS Generation

Takes a biologics Technology Transfer Package (TTP) and produces a draft User Requirements Specification (URS) for each unit operation's equipment. It runs inside the Tech Transfer AI web app (`/api/m1`, the Module 1 tab) and its structured parameters are also the requirement side of the Module 2 gap analysis.

```
TTP source → [Step 1: Extraction] → structured parameters (JSON)
                                         ↓
                               [Step 2: Translation rules]
                                         ↓
                         URS draft (browser preview + .docx)
```

## Files

| File | Purpose |
|---|---|
| `pipeline.py` | Step 1 (demo load or LLM extraction) and Step 2 (rule-based URS generation); also has a CLI |
| `router.py` | FastAPI routes under `/api/m1` |
| `docx_renderer.py` | Renders the URS to a Word `.docx` in `backend/outputs/` |
| `urs_template.j2` | Jinja2 URS skeleton with standard biologics URS sections |
| `../../data/ttp/amab_ttp_dataset.json` | A-Mab process parameters used in demo mode |

## Running

**Web app** (recommended): start the app as described in `app/README.md`, open the Module 1 tab, pick a unit operation, click **Generate URS Draft**, then **Download .docx**.

**LLM mode:** set `ANTHROPIC_API_KEY`, switch the source to "Upload TTP text file" and upload a plain-text TTP extract. Extraction uses `claude-sonnet-4-6`; Step 2 rules are the same as demo mode.

**CLI** (from `app/backend/modules/module1/`; pass `--dataset` because the default path points next to the script):
```bash
python pipeline.py --demo --dataset ../../data/ttp/amab_ttp_dataset.json --unit-op "Production Fermentation"
python pipeline.py --demo --dataset ../../data/ttp/amab_ttp_dataset.json --all-unit-ops --output all_urs.md
```

## Architecture

### Step 1 — Extraction

**Demo mode:** loads `amab_ttp_dataset.json` directly (pre-structured).

**LLM mode:** sends the raw TTP text to Claude with a structured JSON extraction prompt asking for unit_op, parameter name, setpoint, range, unit, control_method, criticality (CPP/KPP/Non-critical) and linked CQAs.

Fallback criticality rule (if the TTP doesn't label it):
- Impacts aggregation / glycosylation / HCP → **CPP**
- Impacts titer / cell viability / process performance → **KPP**
- Otherwise → **Non-critical**

### Step 2 — URS generation (translation rules)

| Parameter | Key rule encoded |
|---|---|
| **pH** | Probe accuracy ≤ 1/10th control range; independent acid/base loops; no simultaneous dosing |
| **DO** | Accuracy ≤ 1/10th range; cascade control requires independent O₂ and air MFCs, each ≤ 2% FS; cascade stages air → O₂ → agitation |
| **Temperature** | Pt100 accuracy ≤ 1/10th range; NIST-traceable; temperature shift in TTP → configurable recipe ramp |
| **Agitation** | ± 2% of setpoint; DO cascade participation where specified |
| **Feed pumps** | ≤ 2% gravimetric accuracy; glucose-feedback auto-adjustment |
| **Glucose (in-process)** | ≤ 2 hr at-line readings; auto-import to DCS |
| **CPP (any)** | ≤ 1 min data logging, 15-yr retention, audit trail, dual e-signature for overrides |

## Unit operations covered (6)

| Unit operation | Equipment | CPPs |
|---|---|---|
| N-2 Seed Culture | Seed bioreactor, 50 L | None (all KPP at seed stage) |
| N-1 Seed Culture | Seed bioreactor, 500 L | None (all KPP at seed stage) |
| **Production Fermentation** | Production bioreactor, 2000 L | Temperature, pH, DO, Temperature Shift |
| Protein A Capture | Chromatography skid with Protein A column | Elution pH |
| Viral Inactivation | Low-pH hold vessel with pH monitoring | pH, Hold Time |
| UF/DF | TFF skid | None (all KPP) |

## Assumptions (flagged in output)

1. A-Mab v2.1 (CMC Biotech WG) is the representative TTP. Scales and control ranges are illustrative; confirm against the site-specific TTP revision before procurement.
2. Probe accuracy rule = ≤ 1/10th of TTP control range (ICH Q8(R2) principle).
3. DO cascade sequence (air → O₂ → agitation) is inferred from TTP control method text.
4. Instrument tag numbers are placeholders; replace with the site P&ID scheme before issue.
5. 21 CFR Part 11 / EU Annex 11 applicability is assumed for all GMP process control systems.

## Downstream use

- **Module 2** compares these required ranges against the CDMO's OQ/OEM ranges.
- **Module 3** uses the same A-Mab setpoints for scale-up checks.
- **Module 4** can take Module 2 and Module 3 flags as inputs to CAPA risk scoring.
