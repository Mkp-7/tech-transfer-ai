# Domain Context File: CDMO Equipment Data Storage, File Formats & Facility-Fit Mapping Reality

## 1. Purpose & Scope
This document provides technical domain context on how pharmaceutical Contract Development and Manufacturing Organizations (CDMOs) store equipment qualification data in real-world operations, the exact file formats involved, and how Chemistry, Manufacturing, and Controls (CMC) scientists and Manufacturing Science and Technology (MSAT) process engineers manually reconcile these files during Technology Transfer (Tech Transfer).

---

## 2. Real-World Equipment Data Storage & File Format Architecture

In a Good Manufacturing Practice (GMP) facility, equipment data is never stored in a single centralized database. Because Quality Assurance (QA), Maintenance, Engineering, and Manufacturing Operations use separate validated software platforms, the data is fragmented across four distinct storage layers:

### Layer 1: Equipment Master List (Asset & Calibration Metadata)
* **Storage System:** Computerized Maintenance Management Systems (CMMS) such as Blue Mountain RAM or IBM Maximo, or Enterprise Resource Planning (ERP) modules such as SAP Plant Maintenance (SAP PM).
* **Exported File Format:** `.xlsx` (Microsoft Excel) or `.csv` (Comma-Separated Values).
* **Internal Structure:** A flat relational table with one row per physical asset.
* **Key Fields:** `Asset_ID` (e.g., `BR-201`), `Asset_Description`, `Manufacturer`, `Model_Number`, `Serial_Number`, `Suite_Room_Location`, `GMP_Criticality` (Direct Impact vs. Indirect Impact), `Qualification_Status` (*Qualified*, *Under Maintenance*, *Decommissioned*), and `Next_Calibration_Due_Date`.
* **Blind Spot:** Contains **no engineering process parameters**. It tells an engineer *what* the machine is and *whether* it is in compliance, but not its working volume, agitation limits, or sensor tolerances.

### Layer 2: IQ & OQ Reports (Physical Specs & Qualified Operating Ranges)
* **Storage System:** Electronic Document Management Systems (EDMS) such as Veeva Vault QualityDocs, MasterControl, or Kneat Gx.
* **Stored File Format:** Locked, read-only `.pdf` files (typically 50 to 300+ pages per asset).
* **Sub-Formats Within the PDF:**
  * **Native Text PDFs:** Word-processed validation protocols rendered to static PDF upon final electronic signature. Contain structured summary tables, Requirement Traceability Matrices (RTMs), and pass/fail test scripts.
  * **Flattened / Scanned Image PDFs:** Legacy equipment records or vendor-executed Factory Acceptance Tests (FATs) printed on paper, filled in with wet-ink signatures, stamped, and scanned back into the EDMS as rasterized images (requiring OCR to extract text).
  * **Embedded Vendor Appendices:** Third-party NIST-traceable calibration certificates, material certificates of conformance (CoC), and OEM spec sheets appended to the back of the PDF in varying layouts and orientations.
* **Regulatory Driver:** **FDA 21 CFR Part 11 (`21 CFR § 11.10`)** and **EU GMP Annex 11** require closed systems to protect electronic records from alteration and generate accurate, human-readable copies for regulatory inspection. Consequently, EDMS platforms automatically convert editable `.docx` protocols into locked, non-editable `.pdf` renditions upon QA approval.
* **Data Contents:**
  * **Installation Qualification (IQ):** Physical dimensions, vessel geometry (height-to-diameter aspect ratio), wetted materials of construction (e.g., 316L stainless steel, electropolish Ra finish), utility connections (clean steam, WFI, instrument air), and P&ID instrument tag numbers (e.g., `TIT-201A`, `PIT-201B`).
  * **Operational Qualification (OQ):** Tested minimum and maximum operating ranges, control loop tolerances, alarm/interlock setpoints, and sensor accuracy (e.g., *Agitation: 20–150 RPM ± 2 RPM*; *Temperature: 37.0°C ± 0.5°C*).

### Layer 3: P&IDs and Engineering Drawings (Connectivity & Loop Verification)
* **Storage System:** Engineering Document Control repositories (e.g., Autodesk Vault, Meridian, or an engineering folder inside the EDMS).
* **Stored File Format:** `.pdf` exports of AutoCAD Piping and Instrumentation Diagrams (P&IDs) or General Arrangement (GA) drawings (often exported as vector PDFs or large-format raster scans).
* **Data Contents:** Schematic flow paths showing vessel ports, piping internal diameters, valve types, and ISA-5.1 instrument loop callout bubbles.

### Layer 4: PQ Reports & Batch Telemetry (Process Performance)
* **Storage System:** Split between the **EDMS** (for the formal report) and **Operational Technology (OT) Data Historians** (such as AVEVA PI System or Emerson DeltaV).
* **Stored File Format:**
  * **PQ Summary Report:** Locked `.pdf` file inside the EDMS.
  * **Raw Process Logs:** `.csv` exports or proprietary time-series database tables pulled from the OT Historian.
* **Data Contents:** Product-specific or media-fill qualification runs proving the asset maintains Critical Process Parameters (CPPs) over full batch durations, supported by high-frequency sensor logs (pH, dissolved oxygen, pressure, mass flow).

---

## 3. How CMC Scientists & Process Engineers Map the Data in Reality

When a Sponsor (client) transfers a drug process to a CDMO, the Sponsor CMC team provides a **Technology Transfer Dossier (TTD)** containing the lab/clinical batch recipe, Critical Quality Attributes (CQAs), and Critical Process Parameters (CPPs). The CDMO's MSAT process engineers and CMC leads then conduct a manual **Facility-Fit Assessment (Gap Analysis)** across 6 to 10+ pieces of equipment in the manufacturing train.

### Step 1: Virtual Data Room (VDR) Handoff
* CDMO Quality Assurance exports the Equipment Master List (`.xlsx`) from the CMMS and downloads 10 to 30 locked IQ, OQ, PQ, and P&ID `.pdf` files from the EDMS.
* These files are placed into a shared folder or Virtual Data Room as an unstructured bundle of spreadsheets and massive PDFs.

### Step 2: Cross-Document Identity & Tag Reconciliation
* Before reading operating numbers, the engineer manually verifies data lineage across files:
  * Matches `Asset_ID` in the Excel Master List to the serial number on the IQ report cover page.
  * Cross-checks that instrument tags in the OQ test tables (e.g., `TT-201`) match the physical sensor callouts on the P&ID drawing (`TIT-201A`) and the calibration certificates in the OQ appendix.
  * Checks the `Next_Calibration_Due_Date` in the Excel Master List to ensure no sensors will expire during the planned manufacturing campaign.

### Step 3: Manual PDF Mining & Unit Normalization
* The scientist or engineer opens each 200-page OQ PDF alongside a master **Facility-Fit Gap Analysis Workbook** (`.xlsx`).
* They manually scroll through test scripts to find the qualified min/max operating ranges and transcribe them cell-by-cell into Excel.
* Because equipment comes from different vendors (e.g., Cytiva, Sartorius, Thermo Fisher), engineers must manually normalize units and calculate scale-dependent engineering ratios:
  * Converting gas flow rates from `SLPM` (Standard Liters Per Minute) to `vvm` (vessel volumes per minute).
  * Converting mixer speed (`RPM`) into **impeller tip speed (`m/s`)** and **power input per unit volume (`P/V` in `W/m³`)** using vessel dimensions pulled from the IQ report.

### Step 4: Parameter-by-Parameter Gap Scoring
* The engineer compares the **Client Recipe Target & Proven Acceptable Range (PAR)** against the **CDMO Qualified OQ Range** for every unit operation (e.g., Seed Bioreactor -> Production Bioreactor -> Harvest Depth Filter -> Chromatography Skid -> TFF Skid):
  * **Green / No Gap (Direct Fit):** The client's PAR falls completely inside the CDMO's qualified OQ operating range.
  * **Yellow / Procedural & Validation Gap:** The equipment hardware is physically capable (confirmed via OEM manual), but the CDMO only qualified a narrower range in the OQ. Requires executing a targeted **OQ Addendum / Re-qualification protocol**.
  * **Red / Hardware & Scale-Up Gap:** The vessel working volume, minimum agitation turndown ratio, or heat-transfer capacity cannot meet the client's process window. Requires **process adaptation** (engineering runs to prove equivalence) or **capital equipment modification**.

---

## 4. Verifiable Industry & Regulatory Sources

1. **FDA 21 CFR Part 11 (*Electronic Records; Electronic Signatures*, § 11.10):**
   * *Relevance:* Mandates closed-system controls to protect electronic GMP records against unauthorized modification and requires generating accurate, human-readable copies for inspection—directly driving the industry practice of locking signed IQ/OQ/PQ protocols into static, read-only `.pdf` files.
   * *Reference:* [eCFR Title 21, Part 11](https://ecfr.gov) | [FDA Guidance for Industry: Part 11 Scope and Application](https://fda.gov)
2. **PDA Technical Report No. 65 (Revised 2022) (*Technology Transfer*):**
   * *Relevance:* Defines the industry-standard Sending Unit (SU) to Receiving Unit (RU) tech transfer workflow, detailing how Process Engineers and CMC teams conduct **Facility-Fit Assessments** and **Gap Analyses** by mapping process parameters against equipment qualification records and engineering drawings.
   * *Reference:* [Parenteral Drug Association (PDA) Technical Report No. 65](https://pda.org)
3. **ISPE Baseline® Guide: Volume 5 (*Commissioning and Qualification*, 2nd Edition):**
   * *Relevance:* Establishes the standard lifecycle structure for pharmaceutical equipment verification (URS, DQ, IQ, OQ, PQ), Requirement Traceability Matrices, and how critical operating ranges and calibration tolerances are documented.