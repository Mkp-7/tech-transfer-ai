# CDMO Equipment Dataset — Sources and Methodology

## File
`app/backend/data/equipment/cdmo_equipment.json`

---

## What this dataset represents

This is a synthetic dataset of a hypothetical CDMO facility operating at commercial biologics manufacturing scale. It is derived from publicly available equipment specifications and GMP qualification frameworks. It is not based on any real CDMO's proprietary qualification records.

The dataset represents the structured output of an IQ/OQ/PQ review — the kind a MSAT engineer would compile after reading a CDMO's equipment binders, normalizing units, and entering values into a gap analysis workbook. Module 2 uses it as the reference against which process requirements from the URS (Module 1) are compared.

---

## Deliberate gaps introduced for demo purposes

Three parameters have been given qualification ranges that do not fully cover the A-Mab process requirements, so the Module 2 demo shows all three severity levels:

| Unit Operation | Parameter | Gap type | Severity |
|---|---|---|---|
| Production Bioreactor | Agitation (RPM) | Yellow — OQ narrower than required, but OEM covers it | Major (KPP) |
| Production Bioreactor | Temperature Shift | Yellow — OQ lower bound 32.5 degrees C, A-Mab requires down to 32.0 degrees C | Critical (CPP) |
| Protein A Chromatography | Elution pH | Red — Full A-Mab required range (3.3–3.7) is below OQ lower bound of 3.8 | Critical (CPP) |

---

## Sources

### 1. Sartorius BIOSTAT STR Technical Datasheet
**Citation:** Sartorius AG. BIOSTAT STR Single-Use Bioreactor Technical Datasheet. Sartorius, Goettingen, Germany. Available at: https://www.sartorius.com/en/products/fermentation-bioreactors/single-use-bioreactors/biostat-str

**Use:** OEM-rated hardware operating envelope (temperature, pH, DO, agitation, pressure ranges) for the BIOSTAT STR 10 L, 200 L, and 2000 L vessels. These define the outer hardware limit used to distinguish Yellow gaps (OQ narrower than required but hardware capable) from Red gaps (hardware physically incapable).

---

### 2. A-Mab Case Study
**Citation:** CMC Biotech Working Group. A-Mab: A Case Study in Bioprocess Development (Version 2.1). CASSS / ISPE, 2009. Available at: https://mdsoar.org/bitstreams/8ea8a24a-4ad9-4c78-857d-dc20aa4d7961/download

**Use:** Process requirements (setpoints, Proven Acceptable Ranges, criticality classifications) for all six unit operations. These are the values being compared against the CDMO equipment records. Used in conjunction with the Module 1 TTP dataset.

---

### 3. ISPE Baseline Guide Volume 5: Commissioning and Qualification (2nd Edition)
**Citation:** ISPE. Baseline Guide Volume 5: Commissioning and Qualification, 2nd Edition. International Society for Pharmaceutical Engineering, 2019. Available at: https://ispe.org/publications/guidance-documents/baseline-guide-vol-5-c-q

**Use:** Qualification lifecycle structure (IQ, OQ, PQ), Requirement Traceability Matrix (RTM) conventions, and documentation requirements for qualified operating ranges and calibration tolerances. Used to determine which fields belong in an OQ record and how ranges are expressed.

---

### 4. PDA Technical Report No. 65 (Revised 2022): Technology Transfer
**Citation:** PDA. Technical Report No. 65 (Revised 2022): Technology Transfer. Parenteral Drug Association. Available at: https://pda.org/bookstore/product-detail/5537-tr-65-technology-transfer-revised-2022

**Use:** Facility-fit assessment workflow and gap scoring methodology. The Green/Yellow/Red classification used in Module 2 follows the Direct Fit / Procedural Gap / Hardware Gap categories described in this report.

---

### 5. FDA Process Validation Guidance
**Citation:** FDA. Guidance for Industry: Process Validation — General Principles and Practices. U.S. Food and Drug Administration, January 2011. Available at: https://www.fda.gov/media/71021/download

**Use:** Performance Qualification (PQ) scope definition and use of process performance history (PQ runs, historical operating data) to support qualification range extension assessments.

---

### 6. FDA 21 CFR Part 11
**Citation:** FDA. Electronic Records; Electronic Signatures (21 CFR Part 11). Code of Federal Regulations, Title 21, Part 11. Available at: https://ecfr.gov/current/title-21/chapter-I/subchapter-A/part-11

**Use:** Regulatory driver for why IQ/OQ/PQ reports are stored as locked PDFs in EDMS systems, and why audit trails are required for all CPP data. Cited in Module 1 URS requirements and informing the data architecture context.

---

## Qualification narrowing methodology

OQ ranges in this dataset are set to 60 to 80 percent of the OEM-rated range, reflecting conservative GMP qualification practice. CDMOs validate a narrower window to:

1. Build in safety margins that protect against instrument drift between calibration cycles
2. Simplify maintenance and change control (a narrower OQ range reduces the scope of re-qualification after a repair)
3. Reflect the actual process conditions run during OQ challenge testing

This is consistent with industry practice described in ISPE Baseline Guide Volume 5 and PDA TR-65.

---

## How to cite this dataset

> Synthetic CDMO Equipment Qualification Dataset v1.0. Generated for Tech Transfer AI Module 2 demonstration. Derived from: Sartorius BIOSTAT STR technical documentation (OEM operating ranges), A-Mab Case Study v2.1 (CMC Biotech Working Group, 2009) process requirements, ISPE Baseline Guide Vol. 5 qualification lifecycle structure, and PDA TR-65 facility-fit assessment methodology.
