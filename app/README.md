# Tech Transfer AI (Web App)

Original local FastAPI web tool for AI-assisted biologics technology transfer. Version 0.3.0, with all four modules built and registered in `backend/main.py`.

## Folder structure

```
app/
├── backend/
│   ├── main.py                          ← FastAPI entry point, registers M1–M4 routers, serves frontend
│   ├── requirements.txt
│   ├── data/
│   │   ├── ttp/
│   │   │   ├── a-mab-case-study.pdf     ← A-Mab Case Study v2.1 (source TTP)
│   │   │   ├── amab_ttp_dataset.json    ← structured TTP parameters (M1, M2 input)
│   │   │   └── README_SOURCES.md
│   │   └── equipment/
│   │       ├── cdmo_equipment.json      ← synthetic CDMO IQ/OQ/PQ dataset (M2 input)
│   │       └── README_SOURCES.md
│   ├── outputs/                         ← generated .docx / .xlsx files (auto-created)
│   └── modules/                         ← every module: __init__.py, router.py, pipeline.py (+ renderer, data/)
│       ├── module1/                     ← TTP parsing + URS generation (see module1/README.md)
│       │   ├── pipeline.py              ← extraction (demo dataset or Claude) + translation rules
│       │   ├── router.py                ← /api/m1
│       │   ├── docx_renderer.py         ← Word output
│       │   └── urs_template.j2          ← Jinja2 URS skeleton
│       ├── module2/                     ← Gap analysis
│       │   ├── pipeline.py              ← range comparison, gap color, severity
│       │   ├── router.py                ← /api/m2
│       │   └── excel_renderer.py        ← Excel output
│       ├── module3/                     ← Scale-up engine
│       │   ├── pipeline.py              ← physics + ROM + curve-fit + ML component models
│       │   ├── router.py                ← /api/m3
│       │   └── data/                    ← vendor specs + synthetic run histories (see data/README_SOURCES.md)
│       └── module4/                     ← Deviation & CAPA
│           ├── pipeline.py              ← FDA Data Dashboard + openFDA clients, risk scoring, CAPA builder
│           ├── router.py                ← /api/m4
│           ├── excel_renderer.py        ← Excel output
│           └── data/
│               ├── cfr_to_unit_op.json  ← 21 CFR clause → unit op / category map
│               └── capa_templates.json  ← CAPA text templates by category
└── frontend/
    ├── index.html                       ← one page, a tab per module
    └── static/
        ├── css/main.css
        └── js/main.js
```

## Run locally

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Open **http://localhost:8000**. API docs: http://localhost:8000/docs. Health check: `GET /health`.

### Environment variables

| Variable | Needed for | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | M1 LLM mode | Only when uploading a TTP text instead of using the demo dataset |
| `FDA_DD_USER` | M4 | Email registered with the FDA Data Dashboard API. M4 returns HTTP 503 without it |
| `FDA_DD_KEY` | M4 | Key FDA emails you for the Data Dashboard API. M4 returns HTTP 503 without it |
| `FDA_PCB_KEY` | — | Product Code Builder key. Listed as optional in `module4/pipeline.py`, but the current code does not read it |

Windows PowerShell example, before running `uvicorn`: `$env:FDA_DD_USER="you@example.com"; $env:FDA_DD_KEY="..."`

---

## Module 1 — TTP parsing and URS generation

Builds a draft User Requirements Specification for one unit operation's equipment from the TTP.

- **Input:** `data/ttp/amab_ttp_dataset.json` (demo), or an uploaded TTP text file parsed by Claude (`claude-sonnet-4-6`, needs `ANTHROPIC_API_KEY`).
- **Unit operations (6):** N-2 Seed Culture, N-1 Seed Culture, Production Fermentation, Protein A Capture, Viral Inactivation, UF/DF.
- **Output:** URS rendered in the browser plus a downloadable `.docx` (`outputs/URS_<unit_op>_<id>.docx`).

| Endpoint | Purpose |
|---|---|
| `GET /api/m1/unit-operations` | List unit ops in the TTP dataset |
| `POST /api/m1/generate-urs` | Generate URS (form: `unit_op`, `doc_number`, `use_llm`, `ttp_text`) |
| `POST /api/m1/extract` | Upload TTP text and return extracted parameters (LLM) |
| `GET /api/m1/download/{filename}` | Download the `.docx` |

## Module 2 — Gap analysis

Compares each TTP required range against the CDMO's OEM-rated, OQ-qualified and PQ-historical ranges for the matching equipment in `data/equipment/cdmo_equipment.json`.

- **Gap color** (PDA TR-65): **Green** = OQ covers the requirement; **Yellow** = OQ too narrow but OEM hardware covers it (procedural fix: OQ addendum or re-qualification); **Red** = OEM hardware cannot meet it (hardware fix); **Undetermined** = no CDMO data for that parameter.
- **Severity** from criticality: CPP → Critical, KPP → Major, Non-critical → Minor.
- **Output:** results table in the browser plus an `.xlsx` with three sheets: Executive Summary, Detailed Gap Table, Resolution Tracker.
- Runs against the built-in synthetic CDMO profile. Uploading real CDMO Excel/PDF files is shown in the UI as coming soon.

| Endpoint | Purpose |
|---|---|
| `GET /api/m2/unit-operations` | List unit ops in the CDMO dataset |
| `POST /api/m2/run` | Run gap analysis (form: `unit_op`) |
| `GET /api/m2/download/{filename}` | Download the `.xlsx` |

## Module 3 — Scale-up engine

Component-level scale-up following `biopharma_component_scaleup_2026.md`. Each sub-component uses the method that fits it: **Physics** (deterministic equations), **ROM** (lookup and interpolation in the equipment characterization library), **Fit** (`scipy.optimize.curve_fit` on water-run data), **ML** (`sklearn` RandomForest predicting peak OUR from batch logs), **Const** (scale-invariant or regulatory lock), or a **Data Gap** flag when measured data is needed.

| Unit operation | Components checked |
|---|---|
| Bioreactors (N-2, N-1, Production) | Impeller (power, tip speed, Kolmogorov shear, mixing time), sparger / kLa vs OUR, heat transfer (Q = U·A·ΔT), vessel shell, sensors |
| Protein A chromatography | Column sizing (DBC, cycles), pressure drop, skid piping, bed height, sensors |
| Low-pH viral inactivation | Acid mixing, hold vessel, ICH Q5A(R2) compliance (never ML-predicted) |
| TFF / UF-DF | Membrane area, hydraulics, pumps, feed channel |

- **Contexts:** **CDMO** uses vendor characterization tables and ROM lookups. **In-House** fits kLa from water runs and predicts OUR with ML.
- **Inputs:** context, harvest volume (L), harvest titer (g/L), and optional production RPM and vvm overrides. The UI also collects buffer temperature and protein concentration, but the current pipeline does not use them yet.
- **Output:** JSON per component with flag (Pass / Warning / Fail / Data Gap / Info), method, note and details, rendered as a report in the browser. No file download.

| Endpoint | Purpose |
|---|---|
| `GET /api/m3/contexts` | List contexts |
| `POST /api/m3/run` | Run scale-up (JSON body: `context`, `harvest_volume_L`, `harvest_titer_g_L`, `prod_rpm`, `prod_vvm`) |

## Module 4 — Deviation and CAPA analysis

Looks up a CDMO site by FDA Establishment Identifier (FEI) and turns its public FDA compliance history into a risk-ranked CAPA register.

- **Data sources:** FDA Data Dashboard API (`inspections_classifications` for NAI/VAI/OAI history and a site health score, `inspections_citations` for site and industry-wide Biologics 483 citations) and openFDA `drug/enforcement` for recalls.
- **Risk score per unit op** (bioreactor, chromatography, viral inactivation, TFF): 40% industry citation frequency, 40% site-specific citations, 20% flags passed in from Modules 2 and 3. A score of 50 or more is High, 25 or more is Medium, otherwise Low.
- **CAPA register:** citations are mapped to unit ops through `cfr_to_unit_op.json` and filled from `capa_templates.json` (root cause, corrective and preventive action, owner, verification).
- **Output:** results in the browser plus an `.xlsx` with four sheets: Executive Summary, Risk Heat Map, CAPA Register, Audit Checklist.

| Endpoint | Purpose |
|---|---|
| `POST /api/m4/run` | Run analysis (form: `fei_number`, `site_name`, `module2_flags`, `module3_flags` as JSON) |
| `GET /api/m4/site-info/{fei}` | Quick inspection-history lookup |
| `GET /api/m4/download/{filename}` | Download the `.xlsx` |

---

## Adding a module

1. Create `backend/modules/moduleN/` with `__init__.py`, `router.py` (an `APIRouter` with prefix `/api/mN`) and `pipeline.py`.
2. Register it in `backend/main.py`:
   ```python
   from modules.moduleN.router import router as mN_router
   app.include_router(mN_router)
   ```
3. Add the tab in `frontend/index.html` and its logic in `static/js/main.js`.
