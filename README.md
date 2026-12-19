# Tech Transfer AI

A personal research and software engineering project demonstrating AI-assisted technology transfer for commercial biologics manufacturing.

## What it does

| Module | Purpose | Output |
|---|---|---|
| 1. URS Generation | Translate technology transfer package (TTP) parameters into draft user requirements | Preview and Word document |
| 2. Gap Analysis | Compare required ranges against synthetic OEM, OQ and PQ equipment data | Risk-classified results and Excel report |
| 3. Scale-Up Engine | Evaluate bioreactor, chromatography, viral inactivation and TFF components | Component-level findings and JSON export |
| 4. Deviation & CAPA | Use FDA inspection and recall data to assess site risk and draft corrective and preventive actions | Risk summary and Excel CAPA register |

## Run on Streamlit Community Cloud

1. Open [Streamlit Community Cloud](https://share.streamlit.io/) and select **Create app**.
2. Select this repository, branch `main`, and main file path `streamlit_app.py`.
3. Select Python 3.12 or 3.13 in advanced settings, then deploy.
4. If you want optional Claude extraction and live FDA inspection data, add your credentials in the app's **Secrets** settings using this format:

```toml
ANTHROPIC_API_KEY = "your_key"
FDA_DD_USER = "your_fda_account_email"
FDA_DD_KEY = "your_fda_dashboard_key"
```

Never commit actual keys. The URS demo, gap analysis, and scale-up modules work without credentials. GitHub Pages is static hosting and cannot execute the Python engines.

## Run locally

```bash
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

The original FastAPI and HTML/CSS/JavaScript interface is also included:

```bash
cd app/backend
uvicorn main:app --reload --port 8000
```

Open http://localhost:8000. API docs are available at http://localhost:8000/docs.

## Structure

- `streamlit_app.py`: hosted Streamlit entry point.
- `app/backend/modules/`: four Python pipelines, API routes, and document renderers.
- `app/backend/data/`: structured reference and synthetic equipment datasets.
- `app/frontend/`: original FastAPI-served interface.
- `diagram/`: architecture and workflow diagrams.
- `app/README.md`: detailed original application and API documentation.

## Data and scope

The project uses a hypothetical A-Mab (IgG1 monoclonal antibody) reference process, synthetic CDMO equipment and batch data, and public FDA records. See the [TTP sources](app/backend/data/ttp/README_SOURCES.md), [equipment sources](app/backend/data/equipment/README_SOURCES.md), and [scale-up sources](app/backend/modules/module3/data/README_SOURCES.md) for traceability. The reference PDF can be downloaded from its source; it is not required at runtime and is not redistributed in the repository.

This is an independent educational demonstration, not a company-affiliated product or validated GMP system. Generated findings and documents require qualified engineering and quality review before any regulated use.
