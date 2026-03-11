"""
run_dss.py
──────────
Novatra Solar DSS — full pipeline runner.

Runs the complete pipeline for a single household query:
    1. Load recommended solar technology  (from technology_trends.json)
    2. Size the system and estimate costs  (system_sizing_and_cost.py)
    3. Load tariff forecast for the state  (forecast_multiyear_long.csv)
    4. Run ROI analysis with risk outputs  (roi_calculator.py)
    5. Print a clean summary and export    (dss_output.json)

Usage:
    python engines/run_dss.py

To change the household, edit the USER_INPUTS dict at the bottom of this file.
All file paths come from config.py — nothing is hardcoded here.

Pipeline prerequisites (run once, in order, before using the DSS):
    python engines/tech_trend_analysis.py          → technology_trends.json
    python tariff_forecast/forecast_multiyear.py   → forecast_multiyear_long.csv
                                                      cluster_cagr_rates.json
The sizing and ROI steps are run live inside this script — no pre-run needed.
"""

import json
import sys
from pathlib import Path
from datetime import datetime

import pandas as pd

# ── Path setup ─────────────────────────────────────────────────────────────────
# Ensure engines/ is on the path so sibling modules can be imported cleanly.
ENGINE_DIR = Path(__file__).parent
sys.path.insert(0, str(ENGINE_DIR))

import config
from system_sizing_and_cost import SolarSystemSizer
from roi_calculator import ROICalculator


# ──────────────────────────────────────────────────────────────────────────────
# LOCATION DATA
# Peak sun hours by Indian state — stable MNRE/NASA historical averages.
# No weather model needed: these don't vary meaningfully year-to-year for
# a 25-year investment calculation.
# ──────────────────────────────────────────────────────────────────────────────

PEAK_SUN_HOURS: dict = {
    "Rajasthan":        5.5,
    "Gujarat":          5.3,
    "Madhya Pradesh":   5.2,
    "Maharashtra":      5.0,
    "Andhra Pradesh":   5.2,
    "Telangana":        5.3,
    "Karnataka":        5.1,
    "Tamil Nadu":       4.7,
    "Kerala":           4.5,
    "Goa":              4.8,
    "Punjab":           4.9,
    "Haryana":          5.0,
    "Delhi":            4.9,
    "Uttar Pradesh":    4.9,
    "Bihar":            4.8,
    "Jharkhand":        4.7,
    "Odisha":           4.8,
    "West Bengal":      4.6,
    "Chhattisgarh":     4.9,
    "Himachal Pradesh": 4.7,
    "Uttarakhand":      4.8,
    "Assam":            4.2,
    "Meghalaya":        4.0,
    "Manipur":          4.3,
    "Nagaland":         4.2,
    "Mizoram":          4.4,
    "Tripura":          4.3,
    "Arunachal Pradesh":4.5,
    "Sikkim":           4.4,
    "Jammu & Kashmir":  4.9,
    "Ladakh":           5.8,   # highest irradiance in India
    "Puducherry":       4.9,
    "Chandigarh":       5.0,
}
DEFAULT_PEAK_SUN_HOURS = 4.7   # conservative national fallback


# ──────────────────────────────────────────────────────────────────────────────
# VALIDATION
# ──────────────────────────────────────────────────────────────────────────────

DEFAULT_SHADING_LOSS = 0.05   # 5% — conservative national average for urban rooftops

def _validate_inputs(inputs: dict) -> None:
    """Raise ValueError with a clear message if any required field is missing or invalid."""
    required = {
        "state":           str,
        "monthly_kwh":     (int, float),
        "budget_inr":      (int, float),
        "usable_area_sqm": (int, float),
    }
    for key, expected_type in required.items():
        if key not in inputs:
            raise ValueError(f"Missing required input: '{key}'")
        if not isinstance(inputs[key], expected_type):
            raise ValueError(
                f"'{key}' must be {expected_type.__name__ if hasattr(expected_type, '__name__') else expected_type}, "
                f"got {type(inputs[key]).__name__}"
            )

    if inputs["monthly_kwh"] <= 0:
        raise ValueError("'monthly_kwh' must be > 0")
    if inputs["usable_area_sqm"] < 10:
        raise ValueError("'usable_area_sqm' must be at least 10 m²")

    # shading_loss_frac is optional — validated only if explicitly provided
    if "shading_loss_frac" in inputs:
        if not isinstance(inputs["shading_loss_frac"], (int, float)):
            raise ValueError("'shading_loss_frac' must be a number")
        if not (0.0 <= inputs["shading_loss_frac"] <= 0.5):
            raise ValueError("'shading_loss_frac' must be between 0.0 and 0.5")

    loan_amt  = inputs.get("loan_amount_inr", 0)
    loan_rate = inputs.get("loan_rate_annual", 0)
    if loan_amt > 0 and loan_rate <= 0:
        raise ValueError("'loan_rate_annual' must be > 0 when 'loan_amount_inr' is set")
    if loan_amt > inputs["budget_inr"]:
        raise ValueError("'loan_amount_inr' cannot exceed 'budget_inr'")


# ──────────────────────────────────────────────────────────────────────────────
# PREREQUISITE CHECKS
# ──────────────────────────────────────────────────────────────────────────────

def _check_prerequisites() -> None:
    """
    Verify the upstream-generated files exist before running the live pipeline.
    Gives the user an actionable error message if they haven't run the prep scripts.
    """
    checks = {
        config.TECHNOLOGY_TRENDS_JSON: "python engines/tech_trend_analysis.py",
        config.FORECAST_LONG_CSV:      "python tariff_forecast/forecast_multiyear.py",
        config.CLUSTER_CAGR_JSON:      "python tariff_forecast/forecast_multiyear.py",
    }
    missing = [(path, cmd) for path, cmd in checks.items() if not path.exists()]
    if missing:
        lines = "\n".join(f"  Missing : {p}\n  Run     : {c}\n" for p, c in missing)
        raise FileNotFoundError(
            f"Pipeline prerequisites not found. Generate them first:\n\n{lines}"
        )


# ──────────────────────────────────────────────────────────────────────────────
# TARIFF LOADER
# ──────────────────────────────────────────────────────────────────────────────

def _load_tariff_inputs(state: str) -> dict:
    """
    Read forecast_multiyear_long.csv and cluster_cagr_rates.json.
    Returns a dict ready to merge into the ROI inputs.
    """
    forecast_df = pd.read_csv(str(config.FORECAST_LONG_CSV))
    state_df    = forecast_df[forecast_df["state"] == state].copy()

    if state_df.empty:
        available = sorted(forecast_df["state"].unique().tolist())
        raise ValueError(
            f"State '{state}' not found in forecast data.\n"
            f"Available states: {available}"
        )

    state_df = state_df.sort_values("forecast_year")
    cluster  = state_df["state_cluster"].iloc[0]

    with open(str(config.CLUSTER_CAGR_JSON)) as f:
        cagr_data = json.load(f)

    if cluster not in cagr_data["clusters"]:
        raise ValueError(f"Cluster '{cluster}' not found in {config.CLUSTER_CAGR_JSON}")

    base_cagr = cagr_data["clusters"][cluster]["base"] / 100

    def _get_series(scenario: str):
        rows = state_df[state_df["scenario"] == scenario]["tariff_rs_kwh"].tolist()
        if not rows:
            raise ValueError(
                f"No tariff data for state='{state}', scenario='{scenario}'. "
                "Re-run forecast_multiyear.py."
            )
        # Soft pad: extrapolate missing years rather than crashing
        if len(rows) != config.FORECAST_YEARS:
            print(
                f"  WARNING: Expected {config.FORECAST_YEARS} tariff rows for "
                f"{state}/{scenario}, got {len(rows)}. "
                f"Padding {config.FORECAST_YEARS - len(rows)} year(s) via CAGR extrapolation."
            )
            while len(rows) < config.FORECAST_YEARS:
                rows.append(round(rows[-1] * (1 + base_cagr), 2))
        return rows

    return {
        "tariff_base":        _get_series("base"),
        "tariff_optimistic":  _get_series("optimistic"),
        "tariff_pessimistic": _get_series("pessimistic"),
        "tariff_cagr_pct":    base_cagr,
        "_cluster":           cluster,   # kept for display, stripped before passing to ROI
    }


# ──────────────────────────────────────────────────────────────────────────────
# PRINT HELPERS
# ──────────────────────────────────────────────────────────────────────────────

def _print_sizing(sizing: dict, state: str) -> None:
    s = sizing["sizing"]
    c = sizing["costs"]
    p = sizing["performance"]

    print(f"\n  ── SYSTEM  ({state}) {'─' * (44 - len(state))}")
    print(f"  Tech         : {s['panel_tech']}  {s['panel_efficiency']}%  "
          f"({s['num_panels']} × {s['panel_wattage_w']}W panels)")
    print(f"  Installed    : {s['installed_kw']} kW"
          + ("  [roof limited]" if s["roof_limited"] else ""))
    print(f"  Inverter     : {s['num_inverters']}× {s['inverter_brand']} "
          f"{s['inverter_model']} ({s['inverter_kw']} kW)  DC/AC {s['dc_ac_ratio']}")

    print(f"\n  ── COSTS ──────────────────────────────────────────────────")
    print(f"  Before subsidy : ₹{c['total_before_subsidy']:>10,.0f}")
    print(f"  MNRE subsidy   : ₹{c['mnre_subsidy']:>10,.0f}")
    print(f"  State subsidy  : ₹{c['state_subsidy']:>10,.0f}")
    print(f"  Net cost       : ₹{c['net_cost']:>10,.0f}  (₹{c['cost_per_kw']:,.0f}/kW)")

    print(f"\n  ── GENERATION ─────────────────────────────────────────────")
    print(f"  Year 1       : {p['year1_kwh']:,.0f} kWh/yr  "
          f"({p['monthly_avg_kwh']:,.0f} kWh/mo avg)")
    print(f"  Consumption  : {p['consumption_cover']:.0f}% of annual usage covered")
    print(f"  PR / CF      : {p['performance_ratio']:.1%} / {p['capacity_factor']:.1%}")

    if sizing.get("notes"):
        for n in sizing["notes"]:
            print(f"\n  NOTE: {n}")


def _print_roi(roi: dict, cluster: str, base_cagr: float) -> None:
    print(f"\n  ── 15-YEAR WINDOW  (ML forecast — high confidence) ────────")
    print(f"  {'Scenario':<14} {'Payback':>10} {'NPV (₹)':>14} {'Net Savings':>14}")
    print(f"  {'─'*14} {'─'*10} {'─'*14} {'─'*14}")
    for s in roi["scenarios"]:
        pb  = s["payback_years_15"]
        pb_str = f"{pb:.1f} yr" if pb != "not_achievable" else "beyond 15yr"
        print(f"  {s['scenario']:<14} {pb_str:>10} "
              f"{s['npv_15']:>14,.0f} {s['total_savings_15']:>14,.0f}")

    print(f"\n  ── 25-YEAR WINDOW  (yrs 16–25 = Cluster {cluster} CAGR "
          f"{base_cagr*100:.1f}%) ──────")
    print(f"  {'Scenario':<14} {'Payback':>10} {'NPV (₹)':>14} {'IRR':>7} {'Net Savings':>14}")
    print(f"  {'─'*14} {'─'*10} {'─'*14} {'─'*7} {'─'*14}")
    for s in roi["scenarios"]:
        pb  = s["payback_years_25"]
        pb_str = f"{pb:.1f} yr" if pb != "not_achievable" else "—"
        print(f"  {s['scenario']:<14} {pb_str:>10} "
              f"{s['npv_25']:>14,.0f} {s['irr_pct']:>6.1f}% "
              f"{s['total_savings_25']:>14,.0f}")


    print(f"\n  LCOE  : ₹{roi['lcoe_inr_per_kwh']:.2f}/kWh")
    if roi["loan_emi_annual"]:
        print(f"  EMI   : ₹{roi['loan_emi_annual']:,.0f}/yr  "
              f"(₹{roi['loan_emi_annual']//12:,.0f}/mo)")

    print(f"\n  ▶ {roi['recommendation']}")


def _print_risk(risk: dict) -> None:
    print(f"\n  ── RISK INDICATORS ────────────────────────────────────────")
    be = risk["breakeven_tariff_cagr_pct"]
    if be is not None:
        print(f"  Breakeven CAGR  : {be:.1f}%/yr  — {risk['breakeven_note']}")
    else:
        print(f"  Breakeven CAGR  : ⚠  {risk['breakeven_note']}")

    co = risk["cost_overrun"]
    if co["exceeds_budget"]:
        print(f"  Cost overrun    : ⚠  Stressed cost ₹{co['stressed_cost_inr']:,.0f} "
              f"exceeds budget by ₹{co['budget_shortfall_inr']:,.0f} "
              f"(+{co['overrun_assumption_pct']:.0f}% overrun assumed).")
    else:
        print(f"  Cost overrun    : ✓  Stressed cost ₹{co['stressed_cost_inr']:,.0f} "
              f"stays within budget (+{co['overrun_assumption_pct']:.0f}% overrun assumed).")

    ls = risk["loan_stress"]
    if ls["loan_present"]:
        icon = "⚠" if ls["stressed_emi_flag"] else "✓"
        print(f"  Loan stress     : {icon}  {ls['note']}")


def _print_warnings(roi: dict, sizing: dict) -> None:
    all_warnings = list(roi.get("warnings", []))
    all_warnings += sizing.get("warnings", [])
    if all_warnings:
        print(f"\n  ── WARNINGS ───────────────────────────────────────────────")
        for w in all_warnings:
            print(f"    • {w}")


def _print_notes(roi: dict) -> None:
    print(f"\n  ── FORECAST NOTES ─────────────────────────────────────────")
    for n in roi["notes"]:
        print(f"    • {n}")


# ──────────────────────────────────────────────────────────────────────────────
# MAIN PIPELINE
# ──────────────────────────────────────────────────────────────────────────────

def run(user_inputs: dict) -> dict:
    """
    Full pipeline entry point.

    Required keys in user_inputs (what the user knows before any vendor interaction):
        state               : Indian state name (must match forecast data)
        monthly_kwh         : monthly electricity consumption from bill (kWh)
        budget_inr          : maximum available budget (₹)
        usable_area_sqm     : rough self-estimate of usable roof area (m²)

    Optional — provided by vendor after on-site assessment:
        shading_loss_frac   : measured shading loss, e.g. 0.05 for 5%
                              defaults to 5% if not provided

    Optional — financing:
        loan_amount_inr     : amount to finance (0 = cash purchase)
        loan_rate_annual    : annual interest rate, e.g. 0.085
        loan_tenure_years   : repayment period in years

    Returns the full combined output dict (JSON-exportable).
    """

    # ── 0. Validate ───────────────────────────────────────────────────────────
    _validate_inputs(user_inputs)
    _check_prerequisites()

    state = user_inputs["state"]

    print("\n" + "=" * 68)
    print(f"  NOVATRA SOLAR DSS  —  {state.upper()}")
    print("=" * 68)

    # ── 1. Sizing ─────────────────────────────────────────────────────────────
    print("\n  [1/3] Sizing system and estimating costs...")

    peak_sun = PEAK_SUN_HOURS.get(state, DEFAULT_PEAK_SUN_HOURS)

    # shading_loss_frac: use vendor-measured value if provided, else national default.
    # Vendor provides this after on-site assessment — not required upfront.
    shading = user_inputs.get("shading_loss_frac", DEFAULT_SHADING_LOSS)
    if "shading_loss_frac" not in user_inputs:
        print(f"  ℹ  shading_loss_frac not provided — using default "
              f"{DEFAULT_SHADING_LOSS:.0%}. Re-run after vendor site assessment "
              f"for a precise figure.")

    sizer  = SolarSystemSizer()
    sizing = sizer.run({
        "usable_area_sqm":        user_inputs["usable_area_sqm"],
        "shading_loss_frac":      shading,
        "monthly_kwh":            user_inputs["monthly_kwh"],
        "peak_sun_hours":         peak_sun,
        "state":                  state,
        "budget_inr":             user_inputs["budget_inr"],
        "technology_trends_json": str(config.TECHNOLOGY_TRENDS_JSON),
    })

    if not sizing["viable"]:
        reason = " | ".join(sizing.get("notes", ["Unknown reason"]))
        print(f"\n  ✗ System not viable: {reason}")
        return {"viable": False, "reason": reason, "state": state}

    # ── 2. Tariff forecast ────────────────────────────────────────────────────
    print("  [2/3] Loading tariff forecast...")

    tariff_inputs = _load_tariff_inputs(state)
    cluster       = tariff_inputs.pop("_cluster")    # display only — not passed to ROI
    base_cagr     = tariff_inputs["tariff_cagr_pct"]

    # ── 3. ROI ────────────────────────────────────────────────────────────────
    print("  [3/3] Running ROI analysis...")

    roi_inputs = {
        "installed_kw":     sizing["sizing"]["installed_kw"],
        "net_cost_inr":     sizing["costs"]["net_cost"],
        "annual_kwh":       sizing["performance"]["annual_kwh"],
        "monthly_kwh":      user_inputs["monthly_kwh"],
        "budget_inr":       user_inputs["budget_inr"],
        **tariff_inputs,
    }

    # Loan fields — only include if provided
    for loan_key in ("loan_amount_inr", "loan_rate_annual", "loan_tenure_years"):
        if loan_key in user_inputs:
            roi_inputs[loan_key] = user_inputs[loan_key]

    roi = ROICalculator().run(roi_inputs)

    # ── 4. Print summary ──────────────────────────────────────────────────────
    _print_sizing(sizing, state)
    _print_roi(roi, cluster, base_cagr)
    _print_risk(roi["risk"])
    _print_warnings(roi, sizing)
    _print_notes(roi)

    # ── 5. Export ─────────────────────────────────────────────────────────────
    output = {
        "generated_at": datetime.now().isoformat(),
        "state":        state,
        "cluster":      cluster,
        "user_inputs":  user_inputs,
        "sizing":       sizing,
        "roi":          roi,
    }

    out_path = config.DATA_DIR / "dss_output.json"
    with open(str(out_path), "w") as f:
        json.dump(output, f, indent=2, default=str)

    print(f"\n  ✅ Full output exported → {out_path}")
    print("=" * 68 + "\n")

    return output


# ──────────────────────────────────────────────────────────────────────────────
# ENTRY POINT — edit USER_INPUTS to run for a different household
# ──────────────────────────────────────────────────────────────────────────────

USER_INPUTS = {
    # ── Required: what the user knows before any vendor interaction ───────────
    "state":              "Tamil Nadu",
    "monthly_kwh":        400,          # from electricity bill (kWh/month)
    "budget_inr":         250_000,      # maximum spend (₹)
    "usable_area_sqm":    32.0,         # rough self-estimate of roof area (m²)

    # ── Optional: provided by vendor after on-site assessment ─────────────────
    # Remove this line to use the default 5% national average.
    "shading_loss_frac":  0.05,

    # ── Optional: financing (remove all three lines for a cash purchase) ───────
    "loan_amount_inr":    100_000,      # amount to finance (₹)
    "loan_rate_annual":   0.085,        # 8.5% annual interest
    "loan_tenure_years":  7,            # 7-year loan
}


if __name__ == "__main__":
    run(USER_INPUTS)