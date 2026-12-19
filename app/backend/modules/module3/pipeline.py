"""
Tech Transfer AI Module 3 - Component-Level Scale-Up Parameter Engine
==========================================================
Implements the full component-by-component scale-up framework from
biopharma_component_scaleup_2026.md across four unit operations:

  1. Seed & Production Bioreactors
  2. Chromatography Skid (Protein A)
  3. Low-pH Hold Vessel (Viral Inactivation)
  4. TFF / UF-DF Skid

For each unit operation, every FUNCTIONAL SUB-COMPONENT is treated
separately: physics-first where the governing equations are deterministic,
ML/scipy-fitting where historical data enables data-driven prediction, and
explicit DATA-GAP flags where the pipeline cannot proceed without additional
characterization data.

Manufacturing Context
---------------------
  CDMO     - Facility-fit optimization against pre-characterized standard
              single-use equipment. CDMO path uses Equipment Characterization
              Library lookups (kLa/mixing tables) rather than fitted models.
  In-House - Sponsor owns the molecule and vessel. kLa constants are fitted
              from water-run characterization data (scipy.optimize). Peak OUR
              is predicted from VCD time-series (sklearn RandomForest). Heat
              transfer and jacket sizing are checked from first principles.

Method Legend per Component
----------------------------
  PHYSICS  - Deterministic Python equations (no training data needed).
  ROM      - Reduced-Order Model: pre-computed table lookup + interpolation.
  FIT      - scipy.optimize.curve_fit on measured characterization runs.
  ML       - sklearn model trained on historical process run data.
  CONST    - Scale-invariant constant; regulatory or vendor lock.
  GAP      - Data gap: component cannot be fully automated without additional
              measured data. Pipeline flags the gap and states what is needed.

References (abbreviated - see data/README_SOURCES.md for full citations):
  Van't Riet (1979)       - kLa power-law form
  Paul et al. (2004)      - Np values
  Incropera et al. (2007) - Q = U·A·ΔT heat transfer
  Nienow (2006)           - CHO shear limit
  Zlokarnik (2001)        - mixing time correlation
  ICH Q5A(R2) (2023)      - viral inactivation requirements
  Millipore TB1005 (2022) - TFF constant-load-ratio scale-up
  biopharma_component_scaleup_2026.md - component decomposition framework
"""

from __future__ import annotations

import json
import math
import bisect
import warnings
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

import numpy as np
from scipy.optimize import curve_fit
from scipy.interpolate import interp1d

try:
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.preprocessing import StandardScaler
    _SKLEARN_AVAILABLE = True
except ImportError:
    _SKLEARN_AVAILABLE = False
    warnings.warn("scikit-learn not installed. ML-based OUR prediction unavailable; "
                  "falling back to published A-Mab OUR value.", ImportWarning)


# ─────────────────────────────────────────────────────────────────
# Enums
# ─────────────────────────────────────────────────────────────────

class ManufacturingContext(str, Enum):
    CDMO = "CDMO"
    IN_HOUSE = "In-House"


class FlagLevel(str, Enum):
    PASS = "Pass"
    WARNING = "Warning"
    FAIL = "Fail"
    INFO = "Info"
    GAP = "Data Gap"


class Method(str, Enum):
    PHYSICS = "Physics"
    ROM = "ROM (lookup table)"
    FIT = "scipy.optimize fit"
    ML = "sklearn ML"
    CONST = "Scale-invariant constant"
    GAP = "Data Gap"


# ─────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────

RHO_CELL_CULTURE = 1010.0        # kg/m³
NU_CELL_CULTURE  = 7.2e-7        # m²/s kinematic viscosity at 37°C
MU_CELL_CULTURE  = NU_CELL_CULTURE * RHO_CELL_CULTURE  # Pa·s dynamic

C_STAR_37C       = 0.21          # mmol/L O₂ saturation at 37°C, air, 1 atm
OUR_PEAK_AMAB    = 2.0           # mmol/L/h peak CHO OUR (A-Mab case study)
KOLMOGOROV_LIMIT = 50.0          # µm CHO shear threshold (Nienow 2006)
MIXING_MAX_S     = 60.0          # s max mixing time for large-scale SUB

VI_pH_MIN, VI_pH_MAX = 3.5, 3.8
VI_HOLD_MIN_MIN  = 60.0
VI_TEMP_MIN_C, VI_TEMP_MAX_C = 15.0, 25.0
VI_MIX_MAX_S     = 60.0

DELTA_H_O2_KJ_MOL = 460.0       # kJ/mol metabolic heat of O₂ consumption


# ─────────────────────────────────────────────────────────────────
# Dataclasses - component results
# ─────────────────────────────────────────────────────────────────

@dataclass
class ComponentResult:
    """Base class for one functional sub-component result."""
    component_name: str
    method: Method
    flag: FlagLevel
    note: str
    details: dict = field(default_factory=dict)
    data_gap_description: Optional[str] = None


@dataclass
class BioreactorResult:
    unit_op: str
    vessel_id: str
    working_volume_L: float
    context: ManufacturingContext
    impeller:      ComponentResult = field(default=None)
    sparger:       ComponentResult = field(default=None)
    heat_transfer: ComponentResult = field(default=None)
    vessel_shell:  ComponentResult = field(default=None)
    sensors:       ComponentResult = field(default=None)
    overall_flag: FlagLevel = FlagLevel.INFO


@dataclass
class ChromatographyResult:
    unit_op: str
    context: ManufacturingContext
    column_sizing:  ComponentResult = field(default=None)
    pressure_drop:  ComponentResult = field(default=None)
    skid_piping:    ComponentResult = field(default=None)
    bed_height:     ComponentResult = field(default=None)
    sensors:        ComponentResult = field(default=None)
    overall_flag: FlagLevel = FlagLevel.INFO


@dataclass
class ViralInactivationResult:
    unit_op: str
    context: ManufacturingContext
    mixer_acid:   ComponentResult = field(default=None)
    hold_vessel:  ComponentResult = field(default=None)
    compliance:   ComponentResult = field(default=None)
    overall_flag: FlagLevel = FlagLevel.INFO


@dataclass
class TFFResult:
    unit_op: str
    context: ManufacturingContext
    membrane:  ComponentResult = field(default=None)
    hydraulics: ComponentResult = field(default=None)
    pumps:     ComponentResult = field(default=None)
    feed_channel: ComponentResult = field(default=None)
    overall_flag: FlagLevel = FlagLevel.INFO


@dataclass
class Module3Report:
    context: ManufacturingContext
    product: str
    bioreactors: list[BioreactorResult]
    chromatography: ChromatographyResult
    viral_inactivation: ViralInactivationResult
    tff: TFFResult
    data_gaps: list[str]
    summary_flags: dict[str, FlagLevel]


# ─────────────────────────────────────────────────────────────────
# Data loaders
# ─────────────────────────────────────────────────────────────────

def _data(filename: str) -> Path:
    return Path(__file__).parent / "data" / filename


def _load(filename: str) -> dict | list:
    with open(_data(filename), encoding="utf-8") as f:
        return json.load(f)


# ─────────────────────────────────────────────────────────────────
# Physics helpers
# ─────────────────────────────────────────────────────────────────

def _pv(Np, N_rpm, Di_m, V_m3):
    """P/V (W/m³): Np·ρ·N³·Di⁵ / V. Source: Paul et al. (2004)."""
    N = N_rpm / 60
    return Np * RHO_CELL_CULTURE * N**3 * Di_m**5 / V_m3


def _tip_speed(N_rpm, Di_m):
    return math.pi * (N_rpm / 60) * Di_m


def _kolmogorov(epsilon_m2_s3):
    """λ_K (m) = (ν³/ε)^0.25. Source: Kolmogorov (1941)."""
    return (NU_CELL_CULTURE**3 / epsilon_m2_s3) ** 0.25


def _vant_riet(PV, vs, C, alpha, beta):
    """kLa (1/s) = C·(P/V)^α·vs^β. Source: Van't Riet (1979)."""
    return C * (PV ** alpha) * (vs ** beta)


def _zlokarnik(Di_m, DT_m, N_rpm):
    """θ_m (s): turbulent mixing time. Source: Zlokarnik (2001)."""
    return 5.9 * ((Di_m / DT_m) ** -2.0) / (N_rpm / 60)


def _superficial_vs(vvm, V_L, DT_m):
    """vs (m/s) superficial gas velocity."""
    A = math.pi / 4 * DT_m**2
    return (vvm * V_L / 1000) / (A * 3600)


def _viscosity_buffer(T_C: float = 20.0) -> float:
    """
    Temperature-dependent dynamic viscosity of aqueous buffer (Pa·s).
    Empirical fit to water viscosity data (Kestin et al. 1978):
      μ(T) = A × exp(B / (T + C_coeff))
    Valid 0–60°C. Cold Protein A buffers (4–8°C) are ~1.5–2× more viscous than at 20°C.
    Source: Kestin et al. (1978) J. Phys. Chem. Ref. Data.
    """
    return 2.414e-5 * 10 ** (247.8 / (T_C + 273.15 - 140.0))


def _viscosity_protein(mu_buffer_Pa_s: float, C_mg_mL: float) -> float:
    """
    Concentration-dependent dynamic viscosity for mAb solutions (Pa·s).
    Exponential Ross-Minton model: μ(C) = μ₀ × exp(k_H × C + k_H² × C²)
    where k_H ≈ 0.014 mL/mg for a typical IgG1 (Shire et al. 2004).
    Above ~150 mg/mL, viscosity spikes non-linearly (5–100× water viscosity).
    Source: Shire et al. (2004) J. Pharm. Sci.; Liu et al. (2005) J. Pharm. Sci.
    """
    k_H = 0.014  # mL/mg, IgG1 typical (Shire 2004)
    return mu_buffer_Pa_s * math.exp(k_H * C_mg_mL + k_H**2 * C_mg_mL**2 * 0.5)


def _interpolate_lookup(table: list[dict], rpm: float, vvm: float, key: str) -> float:
    """Bilinear interpolation on kLa/mixing-time lookup table."""
    rpm_vals = sorted(set(r["rpm"] for r in table))
    vvm_vals = sorted(set(r["vvm"] for r in table))
    lut = {(r["rpm"], r["vvm"]): r[key] for r in table}

    def _near(r, v):
        return min(table, key=lambda row: abs(row["rpm"] - r) + abs(row["vvm"] - v) * 10)[key]

    rlo = max((r for r in rpm_vals if r <= rpm), default=rpm_vals[0])
    rhi = min((r for r in rpm_vals if r >= rpm), default=rpm_vals[-1])
    vlo = max((v for v in vvm_vals if v <= vvm), default=vvm_vals[0])
    vhi = min((v for v in vvm_vals if v >= vvm), default=vvm_vals[-1])

    t_r = (rpm - rlo) / (rhi - rlo) if rhi != rlo else 0.0
    t_v = (vvm - vlo) / (vhi - vlo) if vhi != vlo else 0.0

    return (_near(rlo, vlo) * (1 - t_r) * (1 - t_v) +
            _near(rhi, vlo) * t_r * (1 - t_v) +
            _near(rlo, vhi) * (1 - t_r) * t_v +
            _near(rhi, vhi) * t_r * t_v)


# ─────────────────────────────────────────────────────────────────
# In-House ML / fitting helpers
# ─────────────────────────────────────────────────────────────────

def fit_kla_constants_inhouse(vessel_id: str) -> tuple[float, float, float]:
    """
    Fit Van't Riet constants (C, α, β) for a specific in-house vessel
    from water-run kLa characterization data using scipy.optimize.curve_fit.
    Returns (C, alpha, beta).
    Method: FIT - scipy.optimize.curve_fit on synthetic_kla_waterruns.json.
    Source: Van't Riet (1979); biopharma_component_scaleup_2026.md Section 1.
    """
    data = _load("synthetic_kla_waterruns.json")
    runs = [r for r in data["runs"] if r["vessel_id"] == vessel_id]
    if not runs:
        # Fall back to Van't Riet (1979) coalescing water constants
        return 0.026, 0.40, 0.50

    PV_arr = np.array([r["P_V_W_m3"] for r in runs])
    vs_arr = np.array([r["vs_m_s"]   for r in runs])
    kLa_arr = np.array([r["kLa_measured_per_h"] / 3600 for r in runs])  # convert to 1/s

    def model(X, C, alpha, beta):
        pv, vs = X
        return C * (pv ** alpha) * (vs ** beta)

    try:
        popt, _ = curve_fit(model, (PV_arr, vs_arr), kLa_arr,
                            p0=[0.026, 0.40, 0.50], bounds=([0, 0.1, 0.1], [1, 1, 1]),
                            maxfev=5000)
        return float(popt[0]), float(popt[1]), float(popt[2])
    except RuntimeError:
        return 0.026, 0.40, 0.50


def predict_OUR_peak_ml(batch_logs: dict) -> tuple[float, str]:
    """
    Predict peak OUR (mmol/L/h) from bioreactor time-series batch logs
    using a RandomForestRegressor trained on (VCD, agitation, aeration) features.
    OUR ≈ kLa × (C* - DO_measured). Proxy: trained on VCD × agitation correlate.
    Method: ML - sklearn RandomForestRegressor.
    Returns (predicted_OUR, method_note).
    Source: biopharma_component_scaleup_2026.md Section 1 (sparger/MFC component).
    """
    if not _SKLEARN_AVAILABLE:
        return OUR_PEAK_AMAB, "sklearn unavailable - using A-Mab published OUR (2.0 mmol/L/h)"

    # Build training set: X = [VCD, agitation_rpm, aeration_vvm], y = OUR proxy
    X_rows, y_rows = [], []
    for uo_data in batch_logs.get("unit_operations", {}).values():
        for run in uo_data.get("runs", []):
            for tp in run.get("timepoints", []):
                vcd   = tp.get("VCD_1e6_cells_mL", 0)
                rpm   = tp.get("agitation_rpm", 0)
                vvm   = tp.get("aeration_vvm", 0)
                do_pct = tp.get("DO_pct_saturation", 40)
                if vcd > 0:
                    # OUR proxy = VCD × specific OUR (mmol/cell/h), empirical estimate
                    # Specific OUR for CHO: 1.5-2.5e-10 mmol/cell/h → peak ~0.4 mmol/L/h at 2M cells
                    our_proxy = vcd * 0.20  # mmol/L/h approximation
                    X_rows.append([vcd, rpm, vvm, do_pct])
                    y_rows.append(our_proxy)

    if len(X_rows) < 20:
        return OUR_PEAK_AMAB, "Insufficient batch data - using A-Mab published OUR (2.0 mmol/L/h)"

    X = np.array(X_rows)
    y = np.array(y_rows)
    rf = RandomForestRegressor(n_estimators=50, random_state=42, n_jobs=1)
    rf.fit(X, y)
    # Predict at peak: VCD=12M cells/mL, agitation=90 RPM, vvm=0.05, DO=40%
    peak_input = np.array([[12.0, 90.0, 0.05, 40.0]])
    our_pred = float(rf.predict(peak_input)[0])
    return max(our_pred, 0.5), f"sklearn RandomForestRegressor trained on {len(X_rows)} batch timepoints. Peak VCD=12M → predicted OUR={our_pred:.2f} mmol/L/h."


# ─────────────────────────────────────────────────────────────────
# BIOREACTOR components
# ─────────────────────────────────────────────────────────────────

def _solve_rpm_vvm_for_OUR(vessel: dict, OUR_required: float, context: ManufacturingContext,
                            fitted_C=None, fitted_alpha=None, fitted_beta=None,
                            tip_speed_limit: float = None) -> tuple[float, float, str]:
    """
    COUPLED kLa SOLVER - Refinement 1.
    Given a required peak OUR (mmol/L/h), find the minimum (RPM, vvm) pair that satisfies
      kLa × C* ≥ OUR_required
    without violating impeller tip speed. Returns (solved_rpm, solved_vvm, method_note).

    CDMO:  Searches pre-characterised lookup table for the first (rpm, vvm) pair
           ordered by ascending P/V cost (rpm dominates power) that meets OUR.
    In-House: Solves kLa = C·(P/V)^α·vs^β analytically for the minimum N at each vvm,
              then picks the vvm step that keeps tip speed below the vessel limit.

    Source: Van't Riet (1979); Nienow (2006); biopharma_component_scaleup_2026.md Section 1.
    """
    geom = vessel["vessel_geometry"]
    imp  = vessel["impeller"]
    DT   = geom["vessel_diameter_D_T_m"]
    Di   = imp["impeller_diameter_D_i_m"]
    Np   = imp["power_number_Np"]
    n_imp = imp["count"]
    V_m3  = geom["nominal_working_volume_L"] / 1000
    tip_lim = tip_speed_limit or imp.get("tip_speed_limit_m_s", 2.0)

    # Required kLa (1/h): kLa × C* ≥ OUR_required
    kLa_min_h = OUR_required / C_STAR_37C

    if context == ManufacturingContext.CDMO:
        table = vessel["characterization_data"]["kLa_lookup_table"]
        # Sort by ascending RPM (proxy for P/V cost), then ascending vvm
        for row in sorted(table, key=lambda r: (r["rpm"], r["vvm"])):
            if row["kLa_per_h"] >= kLa_min_h:
                tip = _tip_speed(row["rpm"], Di)
                if tip <= tip_lim:
                    note = (f"Coupled solver (ROM): minimum setpoint is {row['rpm']} RPM / "
                            f"{row['vvm']} vvm → kLa {row['kLa_per_h']:.1f}/h ≥ required "
                            f"{kLa_min_h:.1f}/h, tip speed {tip:.2f} m/s ≤ {tip_lim} m/s limit.")
                    return float(row["rpm"]), float(row["vvm"]), note
        # Nothing in table satisfies: return max table point and warn
        last = sorted(table, key=lambda r: r["kLa_per_h"])[-1]
        note = (f"WARNING: table max kLa {last['kLa_per_h']:.1f}/h < required {kLa_min_h:.1f}/h. "
                "Consider O₂ enrichment or higher-performing impeller geometry.")
        return float(last["rpm"]), float(last["vvm"]), note
    else:
        # In-House analytical solve: for each candidate vvm, solve N from kLa = C·(P/V)^α·vs^β
        C = fitted_C or 0.026
        a = fitted_alpha or 0.40
        b = fitted_beta or 0.50
        kLa_min_s = kLa_min_h / 3600
        vvm_candidates = [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10]
        for vvm_c in vvm_candidates:
            vs = _superficial_vs(vvm_c, geom["nominal_working_volume_L"], DT)
            # kLa = C·(P/V)^a·vs^b → P/V = (kLa / (C·vs^b))^(1/a)
            if vs <= 0 or C <= 0 or vs**b <= 0:
                continue
            PV_needed = (kLa_min_s / (C * vs**b)) ** (1.0 / a)
            # P/V = Np·ρ·N³·Di⁵·n_factor / V → N³ = P/V·V / (Np·ρ·Di⁵·n_factor)
            n_factor = 1.9 if n_imp == 2 else 1.0
            N3 = PV_needed * V_m3 / (Np * RHO_CELL_CULTURE * Di**5 * n_factor)
            if N3 <= 0:
                continue
            N_rps = N3 ** (1.0 / 3.0)
            rpm_c = N_rps * 60
            tip = _tip_speed(rpm_c, Di)
            if tip <= tip_lim:
                kLa_check = _vant_riet(PV_needed, vs, C, a, b) * 3600
                note = (f"Coupled solver (FIT): vvm={vvm_c}, solved RPM={rpm_c:.0f} → "
                        f"kLa {kLa_check:.1f}/h ≥ required {kLa_min_h:.1f}/h, "
                        f"tip speed {tip:.2f} m/s ≤ {tip_lim} m/s.")
                return rpm_c, vvm_c, note
        note = (f"No (RPM, vvm) pair within tip-speed limit achieves kLa {kLa_min_h:.1f}/h. "
                "Consider O₂ enrichment sparging.")
        last_vvm = vvm_candidates[-1]
        vs_last = _superficial_vs(last_vvm, geom["nominal_working_volume_L"], DT)
        rpm_max = tip_lim / (math.pi * Di) * 60
        return rpm_max, last_vvm, note


def _bioreactor_impeller(vessel: dict, N_rpm: float, vvm: float,
                          context: ManufacturingContext,
                          OUR_required: float = OUR_PEAK_AMAB,
                          fitted_C=None, fitted_alpha=None, fitted_beta=None,
                          ) -> tuple["ComponentResult", float, float]:
    """
    Component 1: Impeller Assembly - P/V, tip speed, Kolmogorov shear, kLa.
    Coupled with sparger OUR constraint: calls _solve_rpm_vvm_for_OUR() to find the
    minimum (RPM, vvm) setpoint that satisfies OUR_required without violating tip speed.
    Returns (ComponentResult, solved_rpm, solved_vvm).
    CDMO: ROM lookup; In-House: scipy.optimize-fitted Van't Riet.
    Source: biopharma_component_scaleup_2026.md Section 1; Van't Riet (1979).
    """
    geom = vessel["vessel_geometry"]
    imp  = vessel["impeller"]
    DT   = geom["vessel_diameter_D_T_m"]
    Di   = imp["impeller_diameter_D_i_m"]
    Np   = imp["power_number_Np"]
    n_imp = imp["count"]
    V_m3 = geom["nominal_working_volume_L"] / 1000
    tip_lim = imp.get("tip_speed_limit_m_s", 2.0)

    # ── Coupled solve: find (RPM*, vvm*) that meets OUR without exceeding tip speed ──
    rpm_opt, vvm_opt, solver_note = _solve_rpm_vvm_for_OUR(
        vessel, OUR_required, context, fitted_C, fitted_alpha, fitted_beta, tip_lim)

    # Warn if operator-requested setpoint differs significantly from optimum
    rpm_delta = abs(N_rpm - rpm_opt) / max(rpm_opt, 1) * 100
    vvm_delta = abs(vvm - vvm_opt) / max(vvm_opt, 0.001) * 100
    setpoint_note = ""
    if rpm_delta > 20 or vvm_delta > 30:
        setpoint_note = (f" [Setpoint check: operator requested {N_rpm} RPM/{vvm} vvm; "
                         f"solver recommends {rpm_opt:.0f} RPM/{vvm_opt} vvm to meet OUR.]")

    # ── Evaluate at the operator-provided setpoint (not solver optimum) ──
    pv_single = _pv(Np, N_rpm, Di, V_m3)
    P_V = pv_single * (1.9 if n_imp == 2 else 1.0)
    tip = _tip_speed(N_rpm, Di)
    epsilon = P_V / RHO_CELL_CULTURE
    lK = _kolmogorov(epsilon) * 1e6  # µm
    vs = _superficial_vs(vvm, geom["nominal_working_volume_L"], DT)

    if context == ManufacturingContext.CDMO:
        table = vessel["characterization_data"]["kLa_lookup_table"]
        kLa_h = _interpolate_lookup(table, N_rpm, vvm, "kLa_per_h")
        mix_s = _interpolate_lookup(table, N_rpm, vvm, "mixing_time_s")
        method = Method.ROM
        kLa_note = f"ROM: Equipment Characterization Library (Sartorius AN-50010) bilinear interpolation at {N_rpm} RPM / {vvm} vvm."
    else:
        C = fitted_C or 0.026
        a = fitted_alpha or 0.40
        b = fitted_beta or 0.50
        kLa_s = _vant_riet(P_V, vs, C, a, b)
        kLa_h = kLa_s * 3600
        mix_s = _zlokarnik(Di, DT, N_rpm)
        method = Method.FIT
        kLa_note = f"FIT: Van't Riet kLa = {C:.4f} × (P/V)^{a:.3f} × vs^{b:.3f}. Constants fitted from water-run data."

    supply = kLa_h * C_STAR_37C  # mmol/L/h (kLa [1/h] × C* [mmol/L])

    shear_ok = lK >= KOLMOGOROV_LIMIT
    o2_ok    = supply >= OUR_required
    mix_ok   = mix_s <= MIXING_MAX_S
    tip_ok   = tip <= tip_lim

    if not tip_ok:
        flag = FlagLevel.FAIL
        note = (f"TIP SPEED FAIL: {tip:.2f} m/s > {tip_lim} m/s limit. "
                f"Solver recommends {rpm_opt:.0f} RPM.{setpoint_note}")
    elif not o2_ok:
        flag = FlagLevel.FAIL
        note = (f"O₂ FAIL: supply {supply:.2f} mmol/L/h < peak OUR {OUR_required:.2f} mmol/L/h. "
                f"Solver recommends {rpm_opt:.0f} RPM / {vvm_opt} vvm.{setpoint_note}")
    elif not shear_ok:
        flag = FlagLevel.WARNING
        note = f"Shear WARNING: λ_K {lK:.1f} µm < 50 µm CHO limit (Nienow 2006). Reduce agitation."
    elif not mix_ok:
        flag = FlagLevel.WARNING
        note = f"Mixing WARNING: θ_m {mix_s:.0f} s > {MIXING_MAX_S:.0f} s limit."
    else:
        flag = FlagLevel.PASS
        note = f"All checks pass. kLa {kLa_h:.1f}/h, θ_m {mix_s:.0f} s, λ_K {lK:.1f} µm, O₂ {supply:.2f} mmol/L/h."

    note += f" Solver: {solver_note}{setpoint_note}"

    result = ComponentResult(
        component_name="Impeller Assembly (Motor, Shaft, Blades)",
        method=method,
        flag=flag,
        note=note,
        details={
            "P_V_W_m3": round(P_V, 1),
            "tip_speed_m_s": round(tip, 3),
            "tip_speed_limit_m_s": tip_lim,
            "kolmogorov_eddy_micron": round(lK, 1),
            "kLa_per_h": round(kLa_h, 2),
            "mixing_time_s": round(mix_s, 1),
            "O2_supply_mmol_L_h": round(supply, 2),
            "kLa_method": kLa_note,
            "coupled_solver_rpm": round(rpm_opt, 0),
            "coupled_solver_vvm": round(vvm_opt, 3),
        }
    )
    return result, rpm_opt, vvm_opt


def _bioreactor_sparger(vessel: dict, N_rpm: float, vvm: float,
                         OUR_predicted: float, OUR_method: str,
                         solver_rpm: float, solver_vvm: float) -> ComponentResult:
    """
    Component 2: Sparger & Gas MFCs - superficial gas velocity, OUR sizing.
    Receives minimum (RPM, vvm) back-calculated from the coupled kLa solver in the impeller
    component and reports whether the current vvm satisfies the minimum gas MFC demand.
    Source: biopharma_component_scaleup_2026.md Section 1.
    """
    geom = vessel["vessel_geometry"]
    spar = vessel["sparger"]
    DT   = geom["vessel_diameter_D_T_m"]
    V_L  = geom["nominal_working_volume_L"]

    vs = _superficial_vs(vvm, V_L, DT)
    vvm_in_range = spar["aeration_vvm_range"]["min"] <= vvm <= spar["aeration_vvm_range"]["max"]
    vvm_vs_solver = vvm >= solver_vvm  # Is operator vvm ≥ solver minimum?

    if not vvm_in_range:
        flag = FlagLevel.WARNING
        note = f"WARNING: vvm {vvm} outside sparger qualified range {spar['aeration_vvm_range']}."
    elif not vvm_vs_solver:
        flag = FlagLevel.WARNING
        note = (f"vvm {vvm} in qualified range but below solver minimum {solver_vvm} for OUR "
                f"{OUR_predicted:.2f} mmol/L/h. Increase aeration or rely on higher RPM alone.")
    else:
        flag = FlagLevel.PASS
        note = (f"vvm {vvm} ≥ solver minimum {solver_vvm} and within range {spar['aeration_vvm_range']}. "
                f"vs = {vs*100:.3f} cm/s. MFC demand covered for peak OUR {OUR_predicted:.2f} mmol/L/h.")

    return ComponentResult(
        component_name="Sparger & Gas MFCs",
        method=Method.ML if "RandomForest" in OUR_method else Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "superficial_gas_velocity_cm_s": round(vs * 100, 4),
            "vvm_in_qualified_range": vvm_in_range,
            "predicted_peak_OUR_mmol_L_h": round(OUR_predicted, 2),
            "OUR_prediction_method": OUR_method,
            "sparger_type": spar["type"],
            "coupled_solver_min_vvm": solver_vvm,
        }
    )


def _bioreactor_heat_transfer(vessel: dict, N_rpm: float) -> ComponentResult:
    """
    Component 3: Heat Transfer Jacket / TCU - Q = U·A·ΔT balance.
    Checks that TCU cooling capacity exceeds metabolic + agitation heat load.
    Method: PHYSICS - Incropera et al. (2007).
    Source: biopharma_component_scaleup_2026.md Section 1.
    """
    ht   = vessel["heat_transfer"]
    geom = vessel["vessel_geometry"]
    imp  = vessel["impeller"]
    V_L  = geom["nominal_working_volume_L"]

    U      = ht["U_overall_W_m2_K"]
    A_jk   = ht["jacket_area_m2"]
    TCU_kW = ht["TCU_cooling_capacity_kW"]
    Q_met  = ht["max_metabolic_heat_load_W"]  # at peak OUR

    # Agitation heat contribution: ~95% of motor power → heat
    n_imp  = imp["count"]
    Di     = imp["impeller_diameter_D_i_m"]
    Np     = imp["power_number_Np"]
    P_watts = Np * RHO_CELL_CULTURE * (N_rpm/60)**3 * Di**5
    P_total = P_watts * (1.9 if n_imp == 2 else 1.0)
    Q_agit  = P_total * 0.95  # W (95% converted to heat)

    Q_total = Q_met + Q_agit
    TCU_cap = TCU_kW * 1000  # W

    # Check jacket can remove Q_total at ΔT = 10°C (37°C process, 27°C coolant)
    delta_T_assumed = 10.0
    Q_jacket_max = U * A_jk * delta_T_assumed  # W

    flag = FlagLevel.PASS if TCU_cap > Q_total * 2 else (
           FlagLevel.WARNING if TCU_cap > Q_total else FlagLevel.FAIL)
    note = (
        f"TCU capacity {TCU_kW} kW >> total heat load {Q_total:.0f} W "
        f"(metabolic {Q_met:.0f} W + agitation {Q_agit:.0f} W). "
        f"Jacket can remove {Q_jacket_max:.0f} W at ΔT=10°C. Heat transfer adequate."
        if flag == FlagLevel.PASS
        else f"WARNING: TCU {TCU_kW} kW near total load {Q_total/1000:.2f} kW. "
             "Verify chilled-water flowrate before high-density culture.")

    return ComponentResult(
        component_name="Heat Transfer Jacket / TCU",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "U_W_m2_K": U,
            "jacket_area_m2": A_jk,
            "Q_metabolic_W": round(Q_met, 1),
            "Q_agitation_W": round(Q_agit, 1),
            "Q_total_load_W": round(Q_total, 1),
            "TCU_capacity_W": TCU_cap,
            "Q_jacket_max_at_dT10_W": round(Q_jacket_max, 1),
            "formula": "Q = U * A_jacket * delta_T  (Incropera et al. 2007)",
        }
    )


def _bioreactor_vessel_shell(vessel: dict, ref_vessel: Optional[dict] = None) -> ComponentResult:
    """
    Component 4: Vessel Shell & Baffles - aspect ratio and geometric scaling check.
    Scale law: D_T scales as (V2/V1)^(1/3) to preserve H/D ratio ~1.5–2.0.
    Method: PHYSICS. Source: biopharma_component_scaleup_2026.md Section 1.
    """
    geom = vessel["vessel_geometry"]
    H_D  = geom["aspect_ratio_H_D"]
    DT   = geom["vessel_diameter_D_T_m"]
    V_L  = geom["nominal_working_volume_L"]

    ok = 1.3 <= H_D <= 2.2
    scale_note = ""
    if ref_vessel:
        V_ref = ref_vessel["vessel_geometry"]["nominal_working_volume_L"]
        DT_ref = ref_vessel["vessel_geometry"]["vessel_diameter_D_T_m"]
        DT_predicted = DT_ref * (V_L / V_ref) ** (1/3)
        scale_note = (f" Geometric scale: D_T predicted = {DT_predicted:.3f} m vs "
                      f"actual {DT:.3f} m (Δ = {abs(DT - DT_predicted)/DT*100:.1f}%).")

    flag = FlagLevel.PASS if ok else FlagLevel.WARNING
    note = (f"H/D = {H_D:.2f} - within 1.5–2.0 target range for macro-circulation loop preservation."
            if ok else
            f"WARNING: H/D = {H_D:.2f} outside 1.5–2.0 range. Verify macro-circulation loop quality.")
    note += scale_note

    return ComponentResult(
        component_name="Vessel Shell & Baffles",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "vessel_diameter_m": DT,
            "aspect_ratio_H_D": H_D,
            "V_L": V_L,
            "scale_law": "D_T ∝ (V2/V1)^(1/3) at constant H/D"
        }
    )


def _bioreactor_sensors() -> ComponentResult:
    """
    Component 5: pH, DO, Temp & Off-Gas Sensors - scale-invariant.
    Sensor physics (electrochemical, optical) identical across scales.
    Inline PAT Raman for In-House is flagged as a data gap.
    """
    return ComponentResult(
        component_name="pH / DO / Temp / Off-Gas Sensors",
        method=Method.CONST,
        flag=FlagLevel.INFO,
        note="Sensor physics scale-invariant. Only probe shaft insertion length changes at scale. "
             "Standard single-use pH/DO patches specified per TTP.",
        data_gap_description=(
            "In-House commercial enhancement: inline Raman PAT soft sensors "
            "(1D-CNN chemometric model) for real-time glucose/lactate/VCD inference "
            "require spectral calibration dataset (not generated). Flag for future Module 3 upgrade."
        )
    )


def run_bioreactor(unit_op: str, vessel_id: str, N_rpm: float, vvm: float,
                   context: ManufacturingContext,
                   vessel_lookup: dict,
                   batch_logs: Optional[dict] = None,
                   ref_vessel: Optional[dict] = None) -> BioreactorResult:
    vessel = vessel_lookup[vessel_id]
    result = BioreactorResult(unit_op=unit_op, vessel_id=vessel_id,
                              working_volume_L=vessel["vessel_geometry"]["nominal_working_volume_L"],
                              context=context)

    # kLa fitting for In-House
    C, alpha, beta = None, None, None
    if context == ManufacturingContext.IN_HOUSE:
        C, alpha, beta = fit_kla_constants_inhouse(vessel_id)

    # OUR prediction
    if context == ManufacturingContext.IN_HOUSE and batch_logs and _SKLEARN_AVAILABLE:
        our_pred, our_note = predict_OUR_peak_ml(batch_logs)
    else:
        our_pred = OUR_PEAK_AMAB
        our_note = "A-Mab case study published peak OUR (CASSS/ISPE 2009)"

    result.impeller, solver_rpm, solver_vvm = _bioreactor_impeller(
        vessel, N_rpm, vvm, context, our_pred, C, alpha, beta)
    result.sparger = _bioreactor_sparger(vessel, N_rpm, vvm, our_pred, our_note, solver_rpm, solver_vvm)
    result.heat_transfer = _bioreactor_heat_transfer(vessel, N_rpm)
    result.vessel_shell  = _bioreactor_vessel_shell(vessel, ref_vessel)
    result.sensors       = _bioreactor_sensors()

    flags = [result.impeller.flag, result.sparger.flag, result.heat_transfer.flag, result.vessel_shell.flag]
    result.overall_flag = (FlagLevel.FAIL if FlagLevel.FAIL in flags else
                           FlagLevel.WARNING if FlagLevel.WARNING in flags else FlagLevel.PASS)
    return result


# ─────────────────────────────────────────────────────────────────
# CHROMATOGRAPHY components
# ─────────────────────────────────────────────────────────────────

def _chrom_column_sizing(harvest_vol_L: float, titer_g_L: float,
                          specs: dict, context: ManufacturingContext,
                          bed_height_cm: float, lin_vel: float) -> ComponentResult:
    """
    Component 1: Column Tube / Housing Diameter - linear area-based sizing.
    V_resin = (protein_mass) / load_density; select nearest standard OPUS column.
    Method: PHYSICS. Source: Cytiva MabSelect PrismA DS; biopharma_component_scaleup_2026.md Section 2.
    """
    resin = specs["resin"]
    cols  = specs["standard_column_diameters"]["columns"]
    load_d = (resin["dynamic_binding_capacity"]["CDMO_conservative_load_density_g_L"]
              if context == ManufacturingContext.CDMO
              else resin["dynamic_binding_capacity"]["DBC_10pct_breakthrough_g_L"] * 0.90)

    mass_g   = harvest_vol_L * titer_g_L
    V_res    = mass_g / load_d
    tau_min  = (bed_height_cm / lin_vel) * 60.0

    best_col = None
    for col in sorted(cols, key=lambda c: c["typical_working_volume_range_L"]["max"]):
        cv = math.pi / 4 * (col["diameter_cm"] / 100)**2 * (bed_height_cm / 100) * 1000
        if cv >= V_res:
            best_col = col; break
    if not best_col:
        best_col = cols[-1]

    cv = math.pi / 4 * (best_col["diameter_cm"] / 100)**2 * (bed_height_cm / 100) * 1000
    cycles = math.ceil(V_res / cv)

    flag = (FlagLevel.PASS if cycles == 1 else
            FlagLevel.WARNING if cycles <= 3 else FlagLevel.FAIL)
    note = (f"Required resin {V_res:.1f} L → {best_col['diameter_cm']} cm OPUS column "
            f"({cv:.1f} L), {cycles} cycle(s), τ = {tau_min:.1f} min at {lin_vel} cm/hr.")
    return ComponentResult(
        component_name="Column Tube / Housing Diameter",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "total_protein_g": round(mass_g, 1),
            "load_density_g_L": load_d,
            "required_resin_L": round(V_res, 2),
            "column_diameter_cm": best_col["diameter_cm"],
            "column_volume_L": round(cv, 2),
            "cycle_count": cycles,
            "residence_time_min": round(tau_min, 1),
        }
    )


def _chrom_pressure_drop(specs: dict, lin_vel: float, bed_height_cm: float,
                          col_diam_cm: float = 20.0,
                          buffer_temp_C: float = 20.0,
                          prot_mg_mL: float = 0.0) -> ComponentResult:
    """
    Component 2: Bed Support Frit & Packed Resin - Darcy's Law ΔP.
    Refinement 2 - Viscosity μ(T,C): scales pressure drop by μ_actual / μ_ref.
      Cold buffers (4–8°C) or concentrated eluates must pass temperature/conc override.
    Refinement 3 - Wall-factor compression: for column diameters > 45 cm, Protein A
      agarose beads lose radial wall support and compress under their own weight
      (Stickel & Fotopoulos 2001). A diameter-dependent multiplier raises ΔP prediction
      to avoid underestimating back-pressure on wide columns.
    Method: PHYSICS (Darcy's Law + viscosity scaling + wall compression).
    Sources: Cytiva MabSelect PrismA DS; Kestin et al. (1978); Stickel & Fotopoulos (2001).
    """
    pf    = specs["resin"]["pressure_flow_data"]
    pts   = pf["data_points"]
    max_P = pf["max_operating_pressure_bar"]
    ref_h = pts[0].get("bed_height_cm", 20)
    ref_T = pts[0].get("measured_at_T_C", 20.0)  # vendor curve is at 20°C unless stated

    vels = [p["linear_velocity_cm_hr"] for p in pts]
    dps  = [p["delta_P_bar"] for p in pts]

    if lin_vel <= vels[0]:
        base_dP = dps[0]
    elif lin_vel >= vels[-1]:
        base_dP = dps[-1]
    else:
        f_interp = interp1d(vels, dps, kind="linear")
        base_dP = float(f_interp(lin_vel))

    # ── Refinement 2: viscosity correction μ(T,C) ──────────────────
    mu_ref    = _viscosity_buffer(ref_T)   # Pa·s at vendor-curve temp (20°C default)
    mu_buffer = _viscosity_buffer(buffer_temp_C)
    if prot_mg_mL > 0:
        mu_actual = _viscosity_protein(mu_buffer, prot_mg_mL)
    else:
        mu_actual = mu_buffer
    visc_factor = mu_actual / mu_ref  # Darcy: ΔP ∝ μ·u → scale linearly

    # ── Refinement 3: wall-factor / bed compression multiplier ─────
    # Wide columns (>45 cm) lose radial wall support; agarose beads creep
    # under hydraulic load. Empirical compression factors (Stickel & Fotopoulos 2001):
    #   <45 cm : 1.00 (wall-supported, no correction)
    #   45–80 cm: 1.15 (+15% - partial support loss)
    #   80–120 cm: 1.30 (+30% - significant radial compression)
    #   >120 cm: 1.50 (+50% - conservative estimate for very large columns)
    if col_diam_cm < 45:
        wall_factor = 1.00
        wall_note = f"d={col_diam_cm} cm < 45 cm: no wall-compression correction."
    elif col_diam_cm < 80:
        wall_factor = 1.15
        wall_note = f"d={col_diam_cm} cm: 45–80 cm zone - wall compression multiplier 1.15× applied."
    elif col_diam_cm < 120:
        wall_factor = 1.30
        wall_note = f"d={col_diam_cm} cm: 80–120 cm zone - wall compression multiplier 1.30× applied."
    else:
        wall_factor = 1.50
        wall_note = f"d={col_diam_cm} cm: >120 cm zone - conservative wall compression multiplier 1.50×."

    dP = base_dP * (bed_height_cm / ref_h) * visc_factor * wall_factor

    flag = (FlagLevel.PASS if dP < max_P * 0.75 else
            FlagLevel.WARNING if dP < max_P else FlagLevel.FAIL)
    visc_msg = (f"μ({buffer_temp_C}°C) = {mu_actual*1000:.2f} mPa·s "
                f"(ref {mu_ref*1000:.2f} mPa·s at {ref_T}°C, visc factor {visc_factor:.2f}×)")
    note = (f"Darcy ΔP = {dP:.2f} bar at {lin_vel} cm/hr, {bed_height_cm} cm bed, "
            f"{col_diam_cm} cm column (max {max_P} bar crush limit). "
            f"{visc_msg}. {wall_note} "
            f"{'OK.' if flag == FlagLevel.PASS else 'Reduce velocity or use wider inlet mesh!'}")

    return ComponentResult(
        component_name="Bed Support Frit & Packed Resin Bed",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "delta_P_bar": round(dP, 3),
            "max_operating_pressure_bar": max_P,
            "viscosity_Pa_s": round(mu_actual, 5),
            "viscosity_correction_factor": round(visc_factor, 3),
            "wall_compression_factor": wall_factor,
            "buffer_temp_C": buffer_temp_C,
            "protein_conc_mg_mL": prot_mg_mL,
        },
        data_gap_description=(
            "In-House enhancement: 1D-CNN / MSPC resin fouling detection "
            "from UV absorbance, conductivity, and ΔP time-series across 100+ cycles. "
            "Requires UV chromatogram dataset (not generated). Flag for future Module upgrade."
        )
    )


def _chrom_piping(col_diam_cm: float, lin_vel: float, specs: dict) -> ComponentResult:
    """
    Component 3: Skid Pumps, Valves & Sanitary Piping - linear flow scaling.
    Q = u × Ac; verify against CDMO skid pump limit.
    Method: PHYSICS. Source: biopharma_component_scaleup_2026.md Section 2.
    """
    Ac   = math.pi / 4 * (col_diam_cm / 100)**2
    # Q(L/hr) = u(cm/hr) × Ac(m²) × (1 m/100 cm) × (1000 L/m³)
    Q_Lh = lin_vel * Ac * 10  # L/hr
    Q_Lm = Q_Lh / 60

    # CDMO AKTA process skid: use skid-level pump limit (L/min)
    # Largest OPUS column (200 cm, ~6300 cm²) at 300 cm/hr → ~315 L/min → AKTA process limit
    skid_pump_max = specs.get("CDMO_skid_pump_max_L_min", 300)
    pump_max = skid_pump_max

    flag = FlagLevel.PASS if Q_Lm <= pump_max else FlagLevel.FAIL
    note = (f"Required pump flow {Q_Lm:.1f} L/min (Q = {lin_vel} cm/hr × {Ac:.4f} m² cross-section). "
            f"CDMO skid pump limit {pump_max} L/min - {'OK' if flag == FlagLevel.PASS else 'EXCEEDS LIMIT'}.")

    return ComponentResult(
        component_name="Skid Pumps, Valves & Sanitary Piping",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={"required_flow_L_min": round(Q_Lm, 1), "pump_limit_L_min": pump_max}
    )


def _chrom_bed_height(bed_height_cm: float) -> ComponentResult:
    """Component 4: Resin Bed Height - scale-invariant constant."""
    return ComponentResult(
        component_name="Resin Bed Height (L)",
        method=Method.CONST,
        flag=FlagLevel.PASS,
        note=f"Bed height {bed_height_cm} cm locked from bench to commercial scale. "
             "Preserves identical τ and DBC utilization (ICH scale-up principle).",
        details={"bed_height_cm": bed_height_cm}
    )


def _chrom_sensors() -> ComponentResult:
    """Component 5: UV, pH & Conductivity Flow Cells - scale-invariant."""
    return ComponentResult(
        component_name="UV / pH / Conductivity Flow Cells",
        method=Method.CONST,
        flag=FlagLevel.INFO,
        note="Beer-Lambert law governs UV peak detection; optical path length adjusted for wider piping. "
             "CDMO uses fixed absorbance thresholds (e.g., 50 mAU start/stop) locked in MBR.",
        data_gap_description=(
            "In-House enhancement: 1D-CNN for automated UV-slope peak pooling. "
            "Requires real UV chromatogram time-series dataset."
        )
    )


def run_chromatography(unit_op: str, harvest_vol_L: float, titer_g_L: float,
                        context: ManufacturingContext,
                        bed_height_cm: float = 20.0,
                        lin_vel: float = 200.0,
                        buffer_temp_C: float = 20.0,
                        prot_mg_mL: float = 0.0) -> ChromatographyResult:
    specs = _load("chromatography_specs.json")
    result = ChromatographyResult(unit_op=unit_op, context=context)

    result.column_sizing = _chrom_column_sizing(harvest_vol_L, titer_g_L, specs, context, bed_height_cm, lin_vel)
    col_d = result.column_sizing.details["column_diameter_cm"]
    result.pressure_drop = _chrom_pressure_drop(specs, lin_vel, bed_height_cm,
                                                 col_diam_cm=col_d,
                                                 buffer_temp_C=buffer_temp_C,
                                                 prot_mg_mL=prot_mg_mL)

    result.skid_piping   = _chrom_piping(col_d, lin_vel, specs)
    result.bed_height    = _chrom_bed_height(bed_height_cm)
    result.sensors       = _chrom_sensors()

    flags = [result.column_sizing.flag, result.pressure_drop.flag, result.skid_piping.flag]
    result.overall_flag = (FlagLevel.FAIL if FlagLevel.FAIL in flags else
                           FlagLevel.WARNING if FlagLevel.WARNING in flags else FlagLevel.PASS)
    return result


# ─────────────────────────────────────────────────────────────────
# VIRAL INACTIVATION components
# ─────────────────────────────────────────────────────────────────

def _titration_stoichiometry(eluate_vol_L: float, start_pH: float, target_pH: float,
                              prot_mg_mL: float = 0.0,
                              acid_normality: float = 1.0) -> dict:
    """
    Estimate acid volume (mL 1N citric acid per liter of eluate) needed to reach target pH
    from starting pH, accounting for protein buffering capacity.
    Linear pH-volume model from Henderson-Hasselbalch approximation around Protein A eluate
    pH 4.0 (pKa citrate 3.13/4.76/6.40): empirical slope 0.6–1.2 mL/pH unit/L (Liu 2010).
    Protein contribution: +0.08 mL/mg/mL (cationic amino acids act as buffer, Shire 2004).
    Source: Liu et al. (2010) Biotechnol. Bioeng.; Shire et al. (2004) J. Pharm. Sci.
    """
    dpH = start_pH - target_pH  # pH units to drop
    if dpH <= 0:
        return {"acid_mL_per_L_eluate": 0, "total_acid_mL": 0, "note": "Target pH ≥ start pH; no acid needed."}

    # Empirical buffering around Protein A eluate pH 4.0: ~0.8 mL 1N citric / pH unit / L
    base_mL_per_pH = 0.8 / acid_normality
    prot_buffer    = prot_mg_mL * 0.08 / acid_normality  # protein buffering contribution
    acid_mL_L      = base_mL_per_pH * dpH + prot_buffer
    total_acid_mL  = acid_mL_L * eluate_vol_L

    return {
        "start_pH": start_pH,
        "target_pH": target_pH,
        "acid_mL_per_L_eluate": round(acid_mL_L, 2),
        "total_acid_mL": round(total_acid_mL, 0),
        "acid_normality": acid_normality,
        "note": f"Empirical estimate. Confirm by benchtop 10-mL titration before engineering run.",
    }


def _vi_mixer_acid(vessel_vol_L: float, eluate_vol_L: float,
                   context: ManufacturingContext,
                   vessel_mix_time_s: Optional[float],
                   start_pH: float = 4.0,
                   target_pH: float = 3.6,
                   prot_mg_mL: float = 0.0) -> ComponentResult:
    """
    Component 1: Agitator / Magnetic Mixer & Acid Injection Port.
    Refinement 4:
    (a) Titration stoichiometry: calculates mL 1N citric acid per liter of eluate to reach
        target pH, accounting for protein buffering capacity. Both CDMO and In-House contexts
        get this estimate; acid bag/pump sizing check included for CDMO.
    (b) Two-tank transfer flag: CDMO context flags the two-bag SOP with a hardware check
        that the acid pre-mix bag volume ≥ calculated acid volume. In-House records acid
        feed pump sizing requirement instead.
    CDMO: ROM mixing time + two-bag SOP hardware sizing.
    In-House: Physics Re + acid pump sizing.
    Source: biopharma_component_scaleup_2026.md Section 3; Liu et al. (2010).
    """
    mix_ok = vessel_mix_time_s is not None and vessel_mix_time_s <= VI_MIX_MAX_S

    # ── Titration stoichiometry (both contexts) ──
    titration = _titration_stoichiometry(eluate_vol_L, start_pH, target_pH, prot_mg_mL)
    acid_L    = titration["total_acid_mL"] / 1000
    # CDMO two-tank: pre-mix bag headspace ≥ acid + 20% safety → flag if acid > 5% of vessel
    acid_pct_vessel = (acid_L / vessel_vol_L * 100) if vessel_vol_L > 0 else 0

    if vessel_mix_time_s is None:
        flag = FlagLevel.WARNING
        mix_note = "Vessel mixing time not measured. Verify < 60 s before hold timer starts."
    elif mix_ok:
        flag = FlagLevel.PASS
        mix_note = f"Mixing time {vessel_mix_time_s:.0f} s ≤ {VI_MIX_MAX_S:.0f} s. Acid dispersion adequate."
    else:
        flag = FlagLevel.FAIL
        mix_note = (f"FAIL: Mixing time {vessel_mix_time_s:.0f} s > {VI_MIX_MAX_S:.0f} s. "
                    "Unmixed acid droplets may bypass inactivation. Reposition injection nozzle.")

    if context == ManufacturingContext.CDMO:
        transfer_note = (
            f"Two-tank CDMO SOP: acid {titration['acid_mL_per_L_eluate']:.2f} mL/L × "
            f"{eluate_vol_L:.0f} L = {titration['total_acid_mL']:.0f} mL total. "
            f"Pre-mix in Bag 1 ({acid_pct_vessel:.1f}% of hold vessel), verify pH homogeneity, "
            f"then transfer to Hold Bag 2 before starting ICH timer. "
            f"Bag 1 volume requirement: ≥{titration['total_acid_mL']*1.2/1000:.1f} L (1.2× safety factor)."
        )
    else:
        transfer_note = (
            f"In-House acid feed pump sizing: {titration['total_acid_mL']:.0f} mL "
            f"@ {titration['acid_mL_per_L_eluate']:.2f} mL/L. "
            f"Peristaltic pump flow: 50–200 mL/min to complete addition in < 10 min under agitation. "
            f"Nozzle at impeller discharge zone per In-House mixing characterisation."
        )

    note = f"{mix_note} {transfer_note} {titration['note']}"

    return ComponentResult(
        component_name="Agitator / Magnetic Mixer & Acid Injection Port",
        method=Method.ROM if context == ManufacturingContext.CDMO else Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "vessel_volume_L": vessel_vol_L,
            "eluate_volume_L": eluate_vol_L,
            "measured_mixing_time_s": vessel_mix_time_s,
            "titration_stoichiometry": titration,
            "acid_pct_vessel_volume": round(acid_pct_vessel, 1),
            "two_tank_sop_required": context == ManufacturingContext.CDMO,
        },
        data_gap_description=(
            "In-House commercial enhancement: 3D CFD (Ansys Fluent/OpenFOAM) to map acid-plume "
            "dispersion and position injection nozzles in high-turbulence zones. "
            "Cannot be scripted in pure Python - requires external CFD solver. "
            "Pre-computed CFD ROM (lookup table) can be added when CFD data is available."
        )
    )


def _vi_hold_vessel(vessel_vol_L: float, eluate_vol_L: float) -> ComponentResult:
    """
    Component 2: Hold Vessel Shell & Transfer Pumps - linear volume scaling.
    Tank volume = eluate volume + 10% titrant addition allowance.
    Method: PHYSICS. Source: biopharma_component_scaleup_2026.md Section 3.
    """
    required_L = eluate_vol_L * 1.10
    ok = vessel_vol_L >= required_L
    flag = FlagLevel.PASS if ok else FlagLevel.FAIL
    note = (f"Vessel {vessel_vol_L} L ≥ eluate {eluate_vol_L} L + 10% titrant = {required_L:.0f} L required. OK."
            if ok else
            f"FAIL: Vessel {vessel_vol_L} L < required {required_L:.0f} L. Upsize hold vessel.")
    return ComponentResult(
        component_name="Hold Vessel Shell & Transfer Pumps",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={"vessel_volume_L": vessel_vol_L, "required_volume_L": round(required_L, 0)}
    )


def _vi_compliance(vcr_pH: float, hold_min: float, temp_C: float,
                    prot_mg_mL: Optional[float]) -> ComponentResult:
    """
    Component 3: pH Probes, Temp Control & Hold Timer Logic - scale-invariant.
    ICH Q5A(R2) compliance check. These values are NEVER predicted by ML/AI.
    Method: CONST (regulatory lock). Source: ICH Q5A(R2) (2023).
    """
    ph_ok   = VI_pH_MIN <= vcr_pH <= VI_pH_MAX
    hold_ok = hold_min >= VI_HOLD_MIN_MIN
    temp_ok = VI_TEMP_MIN_C <= temp_C <= VI_TEMP_MAX_C

    fails = []
    if not ph_ok:   fails.append(f"pH {vcr_pH} outside [{VI_pH_MIN}–{VI_pH_MAX}]")
    if not hold_ok: fails.append(f"Hold {hold_min} min < {VI_HOLD_MIN_MIN} min")
    if not temp_ok: fails.append(f"Temp {temp_C}°C outside [{VI_TEMP_MIN_C}–{VI_TEMP_MAX_C}°C]")

    flag = FlagLevel.FAIL if fails else FlagLevel.PASS
    note = (f"ICH Q5A(R2) compliance: pH {vcr_pH}, {hold_min} min, {temp_C}°C - all within validated VCR. "
            "Physical BSL-2/3 viral spiking study (≥4 log₁₀ LRV) mandatory - not ML-replaceable."
            if not fails else
            "FAIL: " + "; ".join(fails) + ". Review Viral Clearance Report before manufacturing.")

    # Acid dosing estimate
    acid_note = ""
    if prot_mg_mL:
        acid_mL_L = 0.8 + prot_mg_mL * 0.08
        acid_note = f" Estimated acid: {acid_mL_L:.1f} mL 1N citric acid/L eluate. Confirm by benchtop titration."

    return ComponentResult(
        component_name="pH Probes, Temp Control & Hold Timer Logic",
        method=Method.CONST,
        flag=flag,
        note=note + acid_note,
        details={
            "vcr_pH": vcr_pH, "hold_time_min": hold_min, "temperature_C": temp_C,
            "LRV_required_log10": 4.0, "model_virus": "X-MuLV (enveloped)",
            "regulatory_basis": "ICH Q5A(R2) (2023)",
        }
    )


def run_viral_inactivation(unit_op: str, vessel_vol_L: float, eluate_vol_L: float,
                            vcr_pH: float, hold_min: float, temp_C: float,
                            context: ManufacturingContext,
                            vessel_mix_time_s: Optional[float] = None,
                            prot_mg_mL: Optional[float] = None) -> ViralInactivationResult:
    result = ViralInactivationResult(unit_op=unit_op, context=context)
    result.mixer_acid  = _vi_mixer_acid(vessel_vol_L, eluate_vol_L, context, vessel_mix_time_s,
                                         prot_mg_mL=prot_mg_mL if prot_mg_mL else 0.0)
    result.hold_vessel = _vi_hold_vessel(vessel_vol_L, eluate_vol_L)
    result.compliance  = _vi_compliance(vcr_pH, hold_min, temp_C, prot_mg_mL)

    flags = [result.mixer_acid.flag, result.hold_vessel.flag, result.compliance.flag]
    result.overall_flag = (FlagLevel.FAIL if FlagLevel.FAIL in flags else
                           FlagLevel.WARNING if FlagLevel.WARNING in flags else FlagLevel.PASS)
    return result


# ─────────────────────────────────────────────────────────────────
# TFF components
# ─────────────────────────────────────────────────────────────────

def _tff_membrane(harvest_vol_L: float, specs: dict,
                   load_ratio: Optional[float] = None) -> ComponentResult:
    """
    Component 1: Membrane Cassette Stack - linear area scaling.
    A = V_feed / load_ratio; select cassette increments.
    Method: PHYSICS. Source: Millipore TB1005 (2022).
    """
    mem = specs["membrane_specifications"]["Pellicon_3_Biomax_30kDa_PES"]
    typ = specs["typical_process_parameters_mAb"]
    lr  = load_ratio or typ["load_ratio_L_m2"]["typical"]
    skid_max = specs["CDMO_skid_specs"]["max_membrane_area_m2"]

    req_area = harvest_vol_L / lr
    unit_areas = sorted(mem["standard_cassette_areas_m2"])

    best_unit, best_count = unit_areas[0], math.ceil(req_area / unit_areas[0])
    for ua in reversed(unit_areas):
        cnt = math.ceil(req_area / ua)
        if cnt <= 10:
            best_unit, best_count = ua, cnt; break
    sel_area = best_unit * best_count

    flag = FlagLevel.PASS if sel_area <= skid_max else FlagLevel.FAIL
    note = (f"Required {req_area:.2f} m² → {best_count} × {best_unit} m² Pellicon 3 = {sel_area:.2f} m². "
            f"{'Within' if flag == FlagLevel.PASS else 'EXCEEDS'} CDMO skid max {skid_max} m².")
    return ComponentResult(
        component_name="Membrane Cassette Stack (Total Area)",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "load_ratio_L_m2": lr,
            "required_area_m2": round(req_area, 2),
            "selected_area_m2": round(sel_area, 2),
            "cassette_count": best_count,
            "cassette_unit_m2": best_unit,
        }
    )


def _tff_hydraulics(sel_area_m2: float, specs: dict,
                     target_TMP: float = 1.0,
                     pipe_len_m: float = 10.0,
                     pipe_diam_m: float = 0.025,
                     buffer_temp_C: float = 20.0,
                     prot_mg_mL: float = 0.0) -> ComponentResult:
    """
    Component 2: Retentate Control Valve & Sanitary Manifold Piping.
    Hagen-Poiseuille piping ΔP + TMP = retentate valve setpoint.
    Refinement 2 - Viscosity μ(T,C): H-P ΔP ∝ μ. At high concentration (>150 mg/mL),
      exponential Ross-Minton viscosity term applied. Cold UF buffers (4°C) also raise ΔP.
    Method: PHYSICS. Sources: Millipore TB1005; Sutera & Skalak (1993);
      Shire et al. (2004); Kestin et al. (1978).
    """
    mem = specs["membrane_specifications"]["Pellicon_3_Biomax_30kDa_PES"]
    typ = specs["typical_process_parameters_mAb"]
    cf  = typ["crossflow_rate_L_min_m2"]["typical"]
    Q_L_min = sel_area_m2 * cf
    Q_m3_s  = (Q_L_min / 1000) / 60

    # ── Refinement 2: use actual μ(T, C) instead of generic cell-culture μ ──
    mu_buffer = _viscosity_buffer(buffer_temp_C)
    if prot_mg_mL > 0:
        mu_actual = _viscosity_protein(mu_buffer, prot_mg_mL)
    else:
        mu_actual = mu_buffer
    mu_ref = _viscosity_buffer(20.0)  # reference used in MU_CELL_CULTURE constant

    # Hagen-Poiseuille: ΔP = 128·μ·L·Q / (π·d⁴)
    pipe_dP     = (128 * mu_actual * pipe_len_m * Q_m3_s) / (math.pi * pipe_diam_m**4)
    pipe_dP_bar = pipe_dP / 1e5
    setpoint    = target_TMP + pipe_dP_bar
    max_TMP     = mem["max_TMP_bar"]

    # Warn if high-conc non-Newtonian regime is entered (>150 mg/mL)
    high_conc = prot_mg_mL > 150

    flag = (FlagLevel.PASS if setpoint < max_TMP * 0.8 else
            FlagLevel.WARNING if setpoint < max_TMP else FlagLevel.FAIL)
    if high_conc and flag == FlagLevel.PASS:
        flag = FlagLevel.WARNING  # Promote to Warning: non-Newtonian prediction is approximate

    visc_msg = (f"μ({buffer_temp_C}°C, {prot_mg_mL:.0f} mg/mL) = {mu_actual*1000:.2f} mPa·s "
                f"(ref {mu_ref*1000:.2f} mPa·s at 20°C/0 mg/mL, visc ratio {mu_actual/mu_ref:.2f}×)")
    high_conc_msg = " Non-Newtonian regime (>150 mg/mL): Ross-Minton estimate - confirm by viscometry." if high_conc else ""
    note = (f"Retentate setpoint {setpoint:.2f} bar = TMP {target_TMP} bar + piping ΔP {pipe_dP_bar:.3f} bar "
            f"(H-P: L={pipe_len_m} m, d={pipe_diam_m*1000:.0f} mm, {visc_msg}). "
            f"Max TMP {max_TMP} bar.{high_conc_msg}")

    return ComponentResult(
        component_name="Retentate Control Valve & Sanitary Manifold Piping",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={
            "crossflow_L_min": round(Q_L_min, 1),
            "piping_delta_P_bar": round(pipe_dP_bar, 4),
            "target_TMP_bar": target_TMP,
            "retentate_setpoint_bar": round(setpoint, 3),
            "viscosity_Pa_s": round(mu_actual, 5),
            "viscosity_ratio_vs_20C": round(mu_actual / mu_ref, 3),
            "buffer_temp_C": buffer_temp_C,
            "protein_conc_mg_mL": prot_mg_mL,
        },
        data_gap_description=(
            "In-House enhancement: ML/DL soft sensors (XGBoost, LSTM) for real-time "
            "viscosity prediction and dynamic TMP adjustment at >150 mg/mL concentrations. "
            "Requires inline PAT (Raman, refractive index, Coriolis) time-series dataset - not generated."
        )
    )


def _tff_pumps(sel_area_m2: float, specs: dict) -> ComponentResult:
    """
    Component 3: Feed & Retentate Pumps - linear flow scaling.
    Flow = crossflow_per_area × total_area; check vs. CDMO skid max.
    Method: PHYSICS. Source: biopharma_component_scaleup_2026.md Section 4.
    """
    typ = specs["typical_process_parameters_mAb"]
    skid = specs["CDMO_skid_specs"]
    cf = typ["crossflow_rate_L_min_m2"]["typical"]
    Q  = sel_area_m2 * cf
    max_Q = skid["max_feed_flow_L_min"]

    flag = FlagLevel.PASS if Q <= max_Q else FlagLevel.FAIL
    note = (f"Required feed flow {Q:.1f} L/min = {cf} L/min/m² × {sel_area_m2:.2f} m². "
            f"CDMO skid max {max_Q} L/min - {'OK' if flag == FlagLevel.PASS else 'EXCEEDS limit'}.")
    return ComponentResult(
        component_name="Feed & Retentate Pumps",
        method=Method.PHYSICS,
        flag=flag,
        note=note,
        details={"required_flow_L_min": round(Q, 1), "skid_max_L_min": max_Q}
    )


def _tff_feed_channel() -> ComponentResult:
    """Component 4: Cassette Internal Feed Channel - scale-invariant."""
    return ComponentResult(
        component_name="Cassette Internal Feed Channel (Path & Screen)",
        method=Method.CONST,
        flag=FlagLevel.PASS,
        note="Identical channel path length and screen geometry across lab and commercial cassettes. "
             "Wall shear stress γ_w = 6Q/(wh²) invariant by design. "
             "Use same membrane chemistry and MWCO as lab scale-down run.",
        details={"scale_rule": "Same Pellicon 3 Biomax 30 kDa cassette type at all scales"}
    )


def run_tff(unit_op: str, harvest_vol_L: float, context: ManufacturingContext,
             load_ratio: Optional[float] = None,
             target_TMP: float = 1.0,
             buffer_temp_C: float = 20.0,
             prot_mg_mL: float = 0.0) -> TFFResult:
    specs = _load("tff_specs.json")
    result = TFFResult(unit_op=unit_op, context=context)

    result.membrane  = _tff_membrane(harvest_vol_L, specs, load_ratio)
    sel_area = result.membrane.details["selected_area_m2"]
    result.hydraulics = _tff_hydraulics(sel_area, specs, target_TMP,
                                         buffer_temp_C=buffer_temp_C,
                                         prot_mg_mL=prot_mg_mL)
    result.pumps      = _tff_pumps(sel_area, specs)
    result.feed_channel = _tff_feed_channel()

    flags = [result.membrane.flag, result.hydraulics.flag, result.pumps.flag]
    result.overall_flag = (FlagLevel.FAIL if FlagLevel.FAIL in flags else
                           FlagLevel.WARNING if FlagLevel.WARNING in flags else FlagLevel.PASS)
    return result


# ─────────────────────────────────────────────────────────────────
# Full Module 3 run
# ─────────────────────────────────────────────────────────────────

def run_module3(
    context: ManufacturingContext = ManufacturingContext.CDMO,
    product: str = "A-Mab (Hypothetical IgG1 mAb)",
    n2_rpm: float = 150.0,  n2_vvm: float = 0.05,
    n1_rpm: float = 120.0,  n1_vvm: float = 0.05,
    prod_rpm: float = 65.0, prod_vvm: float = 0.03,
    harvest_vol_L: float = 2000.0,
    harvest_titer_g_L: float = 2.8,
    vcr_pH: float = 3.6,
    vcr_hold_min: float = 60.0,
    vcr_temp_C: float = 20.0,
    tff_load_ratio: Optional[float] = None,
) -> Module3Report:

    vessel_data  = _load("vessel_characterization.json")
    vessel_lookup = {v["vessel_id"]: v for v in vessel_data["vessels"]}

    batch_logs = None
    if context == ManufacturingContext.IN_HOUSE:
        try:
            batch_logs = _load("synthetic_batch_logs.json")
        except FileNotFoundError:
            pass

    # Bioreactors - 3 unit ops, pass smaller vessel as ref for geometric scaling check
    br_n2 = run_bioreactor("N-2 Seed Bioreactor",   "BIOSTAT_STR_10",   n2_rpm,   n2_vvm,   context, vessel_lookup, batch_logs)
    br_n1 = run_bioreactor("N-1 Seed Bioreactor",   "BIOSTAT_STR_200",  n1_rpm,   n1_vvm,   context, vessel_lookup, batch_logs,
                            ref_vessel=vessel_lookup["BIOSTAT_STR_10"])
    br_pr = run_bioreactor("Production Bioreactor", "BIOSTAT_STR_2000", prod_rpm, prod_vvm, context, vessel_lookup, batch_logs,
                            ref_vessel=vessel_lookup["BIOSTAT_STR_200"])

    # Chromatography
    chrom = run_chromatography("Protein A Capture", harvest_vol_L, harvest_titer_g_L, context)

    # Viral inactivation - eluate volume estimated as ~1.2× column volume (Protein A elution)
    chrom_cv = chrom.column_sizing.details["column_volume_L"]
    eluate_vol = chrom_cv * chrom.column_sizing.details["cycle_count"] * 1.2
    prot_conc  = harvest_titer_g_L * 1000 * 5 / 1000  # ~5× concentration after Protein A, mg/mL
    vi = run_viral_inactivation(
        "Viral Inactivation (Low-pH Hold)", 500.0, eluate_vol,
        vcr_pH, vcr_hold_min, vcr_temp_C, context,
        vessel_mix_time_s=45.0,  # 500 L CDMO hold vessel (pre-characterized)
        prot_mg_mL=prot_conc,
    )

    # TFF
    tff = run_tff("UF/DF (Ultrafiltration/Diafiltration)", harvest_vol_L, context, tff_load_ratio)

    # Collect all data gaps across components
    gaps = []
    all_components = (
        [br_n2.impeller, br_n2.sparger, br_n2.heat_transfer, br_n2.vessel_shell, br_n2.sensors,
         br_n1.impeller, br_n1.sparger, br_n1.heat_transfer, br_n1.vessel_shell, br_n1.sensors,
         br_pr.impeller, br_pr.sparger, br_pr.heat_transfer, br_pr.vessel_shell, br_pr.sensors,
         chrom.column_sizing, chrom.pressure_drop, chrom.skid_piping, chrom.bed_height, chrom.sensors,
         vi.mixer_acid, vi.hold_vessel, vi.compliance,
         tff.membrane, tff.hydraulics, tff.pumps, tff.feed_channel]
    )
    seen_gaps = set()
    for c in all_components:
        if c and c.data_gap_description and c.data_gap_description not in seen_gaps:
            gaps.append(f"[{c.component_name}] {c.data_gap_description}")
            seen_gaps.add(c.data_gap_description)

    all_flags = [br_n2.overall_flag, br_n1.overall_flag, br_pr.overall_flag,
                 chrom.overall_flag, vi.overall_flag, tff.overall_flag]
    summary = {
        "bioreactors":   (FlagLevel.FAIL if any(f == FlagLevel.FAIL for f in [br_n2.overall_flag, br_n1.overall_flag, br_pr.overall_flag])
                          else FlagLevel.WARNING if any(f == FlagLevel.WARNING for f in [br_n2.overall_flag, br_n1.overall_flag, br_pr.overall_flag])
                          else FlagLevel.PASS),
        "chromatography": chrom.overall_flag,
        "viral_inactivation": vi.overall_flag,
        "tff": tff.overall_flag,
        "overall": (FlagLevel.FAIL if FlagLevel.FAIL in all_flags else
                    FlagLevel.WARNING if FlagLevel.WARNING in all_flags else FlagLevel.PASS),
    }

    return Module3Report(
        context=context, product=product,
        bioreactors=[br_n2, br_n1, br_pr],
        chromatography=chrom,
        viral_inactivation=vi,
        tff=tff,
        data_gaps=gaps,
        summary_flags=summary,
    )


# ─────────────────────────────────────────────────────────────────
# CLI display
# ─────────────────────────────────────────────────────────────────

def _sym(f: FlagLevel) -> str:
    return {"Pass": "✓", "Warning": "⚠", "Fail": "✗", "Info": "ℹ", "Data Gap": "○", "GAP": "○"}.get(f.value, "?")


def _print_component(c: ComponentResult, indent: str = "   ") -> None:
    sym = _sym(c.flag)
    print(f"{indent}{sym} [{c.method.value}] {c.component_name}")
    for line in c.note.split(". "):
        line = line.strip()
        if line:
            print(f"{indent}   {line}.")
    if c.data_gap_description:
        print(f"{indent}   ○ GAP: {c.data_gap_description[:120]}...")


def _print_report(report: Module3Report) -> None:
    print(f"\n{'='*72}")
    print(f"Tech Transfer AI Module 3 - Component-Level Scale-Up Report")
    print(f"Product : {report.product}")
    print(f"Context : {report.context.value}")
    print(f"{'='*72}")

    for br in report.bioreactors:
        print(f"\n── {br.unit_op} ({br.vessel_id}, {br.working_volume_L:.0f} L) [{_sym(br.overall_flag)} {br.overall_flag.value}] ──")
        for comp in [br.impeller, br.sparger, br.heat_transfer, br.vessel_shell, br.sensors]:
            if comp:
                _print_component(comp)

    print(f"\n── {report.chromatography.unit_op} [{_sym(report.chromatography.overall_flag)} {report.chromatography.overall_flag.value}] ──")
    for comp in [report.chromatography.column_sizing, report.chromatography.pressure_drop,
                 report.chromatography.skid_piping, report.chromatography.bed_height, report.chromatography.sensors]:
        if comp:
            _print_component(comp)

    print(f"\n── {report.viral_inactivation.unit_op} [{_sym(report.viral_inactivation.overall_flag)} {report.viral_inactivation.overall_flag.value}] ──")
    for comp in [report.viral_inactivation.mixer_acid, report.viral_inactivation.hold_vessel, report.viral_inactivation.compliance]:
        if comp:
            _print_component(comp)

    print(f"\n── {report.tff.unit_op} [{_sym(report.tff.overall_flag)} {report.tff.overall_flag.value}] ──")
    for comp in [report.tff.membrane, report.tff.hydraulics, report.tff.pumps, report.tff.feed_channel]:
        if comp:
            _print_component(comp)

    print(f"\n── Summary ──")
    for section, flag in report.summary_flags.items():
        print(f"   {_sym(flag)} {section.replace('_', ' ').title()}: {flag.value}")

    if report.data_gaps:
        print(f"\n── Data Gaps (components requiring additional measured data) ──")
        for i, gap in enumerate(report.data_gaps, 1):
            print(f"   {i}. {gap[:140]}")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Tech Transfer AI Module 3 - Component-Level Scale-Up Engine")
    p.add_argument("--context", choices=["CDMO", "In-House"], default="CDMO")
    p.add_argument("--harvest-volume", type=float, default=2000.0)
    p.add_argument("--harvest-titer",  type=float, default=2.8)
    p.add_argument("--vcr-ph",          type=float, default=3.6)
    p.add_argument("--vcr-hold-time",   type=float, default=60.0)
    p.add_argument("--vcr-temperature", type=float, default=20.0)
    args = p.parse_args()

    ctx = ManufacturingContext.CDMO if args.context == "CDMO" else ManufacturingContext.IN_HOUSE
    report = run_module3(context=ctx,
                         harvest_vol_L=args.harvest_volume,
                         harvest_titer_g_L=args.harvest_titer,
                         vcr_pH=args.vcr_ph,
                         vcr_hold_min=args.vcr_hold_time,
                         vcr_temp_C=args.vcr_temperature)
    _print_report(report)
