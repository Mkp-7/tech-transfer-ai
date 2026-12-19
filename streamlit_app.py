"""Streamlit interface for Tech Transfer AI. The original FastAPI app remains available."""
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import re
import sys

import pandas as pd
import streamlit as st

BACKEND = Path(__file__).resolve().parent / "app" / "backend"
sys.path.insert(0, str(BACKEND))

from modules.module1 import pipeline as m1
from modules.module1.docx_renderer import render_urs_docx
from modules.module2 import pipeline as m2
from modules.module2.excel_renderer import render_gap_analysis_excel
from modules.module2.router import _analysis_to_dict
from modules.module3.router import ScaleUpRequest, run_scaleup
from modules.module4 import pipeline as m4
from modules.module4.excel_renderer import render_capa_excel
from modules.module4.router import _result_to_dict

TTP = BACKEND / "data" / "ttp" / "amab_ttp_dataset.json"
EQUIPMENT = BACKEND / "data" / "equipment" / "cdmo_equipment.json"
TEMPLATE = BACKEND / "modules" / "module1" / "urs_template.j2"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

st.set_page_config(page_title="Tech Transfer AI", layout="wide")
st.title("Tech Transfer AI")
st.caption("Personal research project · AI-assisted biologics technology transfer")
st.info("Demonstration only. Uses a hypothetical A-Mab process and synthetic qualification/run data; not validated for GMP decisions.", icon="ℹ️")

# Streamlit Cloud makes top-level secrets available as environment variables.
# Read only the named keys if necessary; never display them.
for key in ("ANTHROPIC_API_KEY", "FDA_DD_USER", "FDA_DD_KEY"):
    if not os.getenv(key):
        try:
            if st.secrets.get(key):
                os.environ[key] = str(st.secrets[key])
        except FileNotFoundError:
            pass
        except KeyError:
            pass

def safe_name(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_") or "report"

def report_bytes(renderer, *args, suffix, **kwargs):
    # Isolate artifacts per request and keep downloads in the session.
    with TemporaryDirectory() as directory:
        path = Path(directory) / f"report.{suffix}"
        renderer(*args, str(path), **kwargs)
        return path.read_bytes()

def show_table(rows):
    if not rows:
        st.caption("No records returned.")
        return
    flat = [{key: json.dumps(value, ensure_ascii=False, default=str) if isinstance(value, (list, dict)) else value
             for key, value in row.items()} for row in rows]
    st.dataframe(pd.DataFrame(flat), use_container_width=True, hide_index=True)

def metrics(summary):
    cols = st.columns(len(summary))
    for col, (name, value) in zip(cols, summary.items()):
        col.metric(name.replace("_", " ").title(), value)

def m4_key(name):
    name = name.lower()
    if "viral" in name:
        return "viral_inactivation"
    if "chrom" in name or "protein a" in name:
        return "chromatography"
    if any(token in name for token in ("tff", "uf/df", "ultrafiltration", "diafiltration")):
        return "tff"
    return "bioreactor"

def grouped_flags(store, selected):
    result = defaultdict(list)
    for name in selected:
        result[m4_key(name)].extend(store[name])
    return dict(result)

def urss():
    st.header("URS Generation")
    with open(TTP, encoding="utf-8") as f:
        units = [op["unit_op"] for op in json.load(f)["unit_operations"]]
    op = st.selectbox("Unit operation", units, key="m1_op")
    doc = st.text_input("Document number", "URS-M1-001")
    mode = st.radio("Technology transfer package", ["A-Mab demo dataset", "Extract from TTP with Claude"], horizontal=True)
    text = ""
    if mode != "A-Mab demo dataset":
        st.warning("The uploaded text is sent to the configured Anthropic API for extraction. Use only data you are authorized to share.")
        file = st.file_uploader("Upload TTP (.txt or text-based PDF)", type=["txt", "pdf"])
        if file:
            try:
                if file.name.lower().endswith(".pdf"):
                    from pypdf import PdfReader
                    text = "\n".join(page.extract_text() or "" for page in PdfReader(file).pages)
                else:
                    text = file.getvalue().decode("utf-8", errors="replace")
            except Exception as exc:
                st.error(f"Unable to read file: {exc}")
        text = st.text_area("Or paste TTP text", value=text, height=160)
    if st.button("Generate URS", type="primary"):
        st.session_state.pop("urs_result", None)
        try:
            with st.spinner("Generating URS..."):
                if mode == "A-Mab demo dataset":
                    extract = m1.load_demo_dataset(str(TTP), unit_op_filter=op)
                elif not os.getenv("ANTHROPIC_API_KEY"):
                    raise ValueError("Configure ANTHROPIC_API_KEY in Streamlit secrets.")
                elif not text.strip():
                    raise ValueError("Upload or paste the TTP text first.")
                else:
                    extract = m1.extract_parameters_via_llm(text, op)
                markdown = m1.generate_urs(extract, op, str(TEMPLATE), doc_number=doc)
                output = report_bytes(render_urs_docx, extract, op, str(TEMPLATE), suffix="docx", doc_number=doc)
                st.session_state.urs_result = (markdown, output, f"URS_{safe_name(op)}.docx")
        except Exception as exc:
            st.error(str(exc))
    if "urs_result" in st.session_state:
        markdown, output, filename = st.session_state.urs_result
        st.download_button("Download Word URS", output, filename, DOCX)
        st.markdown(markdown)

def gap_analysis():
    st.header("Equipment Gap Analysis")
    options = m2.list_unit_operations(str(EQUIPMENT))
    op = st.selectbox("Unit operation", [item["unit_op"] for item in options], key="m2_op")
    if st.button("Run gap analysis", type="primary"):
        st.session_state.pop("gap_result", None)
        try:
            with st.spinner("Comparing process and equipment ranges..."):
                result = m2.run_gap_analysis(str(TTP), str(EQUIPMENT), op)
                filename = f"GapAnalysis_{safe_name(op)}.xlsx"
                output = report_bytes(render_gap_analysis_excel, result, suffix="xlsx")
                data = _analysis_to_dict(result, filename)
                st.session_state.gap_result = (data, output)
                flags = [f"{row['parameter']}: {row['severity']} - {row['gap_color']}"
                         for row in data["gap_results"] if row["severity"] != "None"]
                st.session_state.setdefault("m2_flags", {})[op] = flags
        except Exception as exc:
            st.error(str(exc))
    if "gap_result" in st.session_state:
        data, output = st.session_state.gap_result
        st.subheader(f"{data['unit_op']} · {data['overall_status']}")
        st.write(f"Equipment: {data['equipment_name']} ({data['equipment_id']}) · Qualification: {data['qualification_status']}")
        metrics(data["summary"])
        st.download_button("Download Excel gap analysis", output, data["xlsx_filename"], XLSX)
        show_table(data["gap_results"])

def scale_up():
    st.header("Component-Level Scale-Up")
    context = st.radio("Manufacturing context", ["CDMO", "In-House"], horizontal=True)
    a, b = st.columns(2)
    volume = a.number_input("Harvest volume (L)", min_value=0.01, value=2000.0)
    titer = b.number_input("Harvest titer (g/L)", min_value=0.01, value=2.0)
    override = st.checkbox("Override production bioreactor agitation and aeration")
    rpm = a.number_input("Production agitation (RPM)", min_value=0.01, value=65.0) if override else None
    vvm = b.number_input("Production aeration (vvm)", min_value=0.001, value=0.03, format="%.3f") if override else None
    if st.button("Run scale-up", type="primary"):
        st.session_state.pop("scale_result", None)
        try:
            with st.spinner("Analyzing component-level scale-up..."):
                data = run_scaleup(ScaleUpRequest(context=context, harvest_volume_L=volume,
                                                harvest_titer_g_L=titer, prod_rpm=rpm, prod_vvm=vvm))
                st.session_state.scale_result = data
                st.session_state.m3_flags = {
                    result["unit_op"]: [f"{component['component_name']}: {component['flag']}"
                                         for component in result.values()
                                         if isinstance(component, dict) and component.get("flag") in ("Fail", "Warning", "Data Gap")]
                    for result in data["results"].values() if result
                }
        except Exception as exc:
            st.error(getattr(exc, "detail", str(exc)))
    if "scale_result" in st.session_state:
        data = st.session_state.scale_result
        st.subheader(f"Overall: {data['overall_flag']}")
        show_table([{"Unit operation": key, "Flag": value} for key, value in data["summary"].items()])
        for result in data["results"].values():
            if not result:
                continue
            with st.expander(f"{result['unit_op']} · {result['overall_flag']}"):
                for component in result.values():
                    if not isinstance(component, dict) or "component_name" not in component:
                        continue
                    st.markdown(f"**{component['component_name']}** · {component['flag']} · {component['method']}")
                    if component.get("note"):
                        st.write(component["note"])
                    if component.get("data_gap_description"):
                        st.warning(component["data_gap_description"])
                    if component.get("details"):
                        st.json(component["details"], expanded=False)
        st.download_button("Download scale-up results (JSON)", json.dumps(data, indent=2, default=str),
                           "scale_up_results.json", "application/json")

def capa():
    st.header("Deviation & CAPA")
    fei = st.text_input("FDA Establishment Identifier (FEI)")
    site = st.text_input("Site name (optional)")
    m2_store = st.session_state.get("m2_flags", {})
    m3_store = st.session_state.get("m3_flags", {})
    select2 = st.multiselect("Include Module 2 flags", list(m2_store), default=list(m2_store))
    select3 = st.multiselect("Include Module 3 flags", list(m3_store), default=list(m3_store))
    configured = bool(os.getenv("FDA_DD_USER") and os.getenv("FDA_DD_KEY"))
    if not configured:
        st.warning("Configure FDA_DD_USER and FDA_DD_KEY in Streamlit secrets to retrieve live inspection records.")
    if st.button("Run CAPA analysis", type="primary", disabled=not configured):
        st.session_state.pop("capa_result", None)
        try:
            if not fei.strip().isdigit():
                raise ValueError("Enter a numeric FDA FEI.")
            with st.spinner("Retrieving FDA records and evaluating risk..."):
                result = m4.run_module4(fei_number=fei.strip(), site_name=site.strip(),
                                        module2_flags=grouped_flags(m2_store, select2) or None,
                                        module3_flags=grouped_flags(m3_store, select3) or None)
                filename = f"CAPA_{safe_name(fei)}.xlsx"
                output = report_bytes(render_capa_excel, result, suffix="xlsx")
                st.session_state.capa_result = (_result_to_dict(result, filename), output)
        except Exception as exc:
            st.error(str(exc))
    if "capa_result" in st.session_state:
        data, output = st.session_state.capa_result
        st.subheader(data["site_name"] or data["fei_number"])
        for error in data.get("errors", []):
            st.warning(error)
        metrics(data["risk_summary"])
        if data.get("inspection_summary"):
            st.json(data["inspection_summary"], expanded=False)
        st.download_button("Download Excel CAPA register", output, data["xlsx_filename"], XLSX)
        st.subheader("Unit operation risks")
        show_table(data["unit_op_risks"])
        st.subheader("CAPA register")
        show_table(data["capa_register"])
        if data.get("recall_summary"):
            st.subheader("Recall summary")
            st.json(data["recall_summary"], expanded=False)

page = st.sidebar.radio("Modules", ["1 · URS Generation", "2 · Gap Analysis", "3 · Scale-Up", "4 · Deviation & CAPA"])
[urss, gap_analysis, scale_up, capa][int(page[0]) - 1]()
