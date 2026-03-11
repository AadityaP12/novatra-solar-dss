"""
roi_calculator.py
─────────────────
ROI analysis for a rooftop solar investment.

Receives pre-computed inputs from upstream modules — no energy recalculation,
no Monte Carlo, no system sizing. One job: determine if the investment pays off,
under which scenario, and by how much.

Forecast horizon:
    Years  1–15 : tariff from ML forecast model (high confidence, CEA data-driven)
    Years 16–25 : cluster CAGR continuation (clearly labelled as assumption)

Inputs (from upstream modules):
    From system_sizing_and_cost.py:
        installed_kw        : system capacity
        net_cost_inr        : cost after subsidies
        annual_kwh          : list[25] — year-by-year generation with degradation

    From forecast_multiyear_long.csv (tariff forecast module):
        tariff_base         : list[15] — base scenario ₹/kWh per year
        tariff_optimistic   : list[15] — optimistic scenario
        tariff_pessimistic  : list[15] — pessimistic scenario
        tariff_cagr_pct     : cluster CAGR used for years 16–25 (base scenario)

    From user / location module:
        monthly_kwh         : household consumption
        budget_inr          : user's budget

    Optional (loan financing):
        loan_amount_inr     : amount financed (0 = cash purchase)
        loan_rate_annual    : annual interest rate, e.g. 0.09
        loan_tenure_years   : repayment period

Output: plain dict, JSON-exportable.
"""

import json
import math
from typing import Dict, List, Any
from dataclasses import dataclass, field
from datetime import datetime


# ──────────────────────────────────────────────────────────────
# CONSTANTS
# ──────────────────────────────────────────────────────────────

FORECAST_YEARS       = 15      # ML model horizon
ANALYSIS_YEARS       = 25      # Full panel lifetime
DISCOUNT_RATE        = 0.08    # 8% — household opportunity cost / FD rate
MAINTENANCE_RATE     = 0.015   # 1.5% of net cost per year
INFLATION_RATE       = 0.06    # Maintenance cost escalation
INVERTER_REPLACE_YR  = 13      # Year inverter is replaced (end of warranty)
INVERTER_COST_PER_KW = 12000   # ₹/kW for replacement

SCENARIOS = ["pessimistic", "base", "optimistic"]

# CAGR multipliers for optimistic/pessimistic extensions beyond year 15
# Wider spread than the ML-forecast period to reflect growing uncertainty
CAGR_OPT_MULT  = 1.4
CAGR_PESS_MULT = 0.6


# ──────────────────────────────────────────────────────────────
# OUTPUT DATACLASSES
# ──────────────────────────────────────────────────────────────

@dataclass
class ScenarioResult:
    scenario:            str
    # 15-year horizon (ML-forecast, high confidence)
    payback_years_15:    float
    npv_15:              float
    total_savings_15:    float
    # 25-year horizon (CAGR extension, assumption-based)
    payback_years_25:    float
    npv_25:              float
    irr_pct:             float    # Always on 25-year basis
    total_savings_25:    float
    # Full cashflow series (25 values)
    annual_cashflows:    List[float] = field(default_factory=list)
    # Which year the ML forecast ends and CAGR begins
    forecast_boundary:   int = FORECAST_YEARS

@dataclass
class ROIResult:
    viable:              bool
    notes:               List[str]
    scenarios:           List[ScenarioResult]
    lcoe_inr_per_kwh:    float    # Based on 25-year generation, base scenario costs
    loan_emi_annual:     float    # 0 if cash purchase
    recommendation:      str
    warnings:            List[str]
    generated_at:        str


# ──────────────────────────────────────────────────────────────
# MAIN CLASS
# ──────────────────────────────────────────────────────────────

class ROICalculator:

    # ── helpers ───────────────────────────────────────────────

    def _extend_tariff(self, tariff_15: List[float], cagr: float) -> List[float]:
        """
        Build a 25-year tariff series.
        Years 1–15  : from ML forecast (passed in directly).
        Years 16–25 : compound from year-15 value using cluster CAGR.
        """
        tariffs = list(tariff_15)                      # 15 values
        for _ in range(ANALYSIS_YEARS - FORECAST_YEARS):
            tariffs.append(tariffs[-1] * (1 + cagr))  # extend to 25
        return tariffs

    def _annual_emi(self, principal: float, annual_rate: float, tenure: int) -> float:
        if principal <= 0 or tenure <= 0:
            return 0.0
        r = annual_rate / 12
        n = tenure * 12
        if r == 0:
            return principal / tenure
        monthly = principal * r * (1 + r) ** n / ((1 + r) ** n - 1)
        return monthly * 12

    def _cashflows(self, annual_kwh, tariffs_25, net_cost,
                   installed_kw, loan_emi, loan_tenure) -> List[float]:
        maint_base = net_cost * MAINTENANCE_RATE
        cashflows  = []
        for yr in range(ANALYSIS_YEARS):
            yr1      = yr + 1
            savings  = annual_kwh[yr] * tariffs_25[yr]
            maint    = maint_base * (1 + INFLATION_RATE) ** yr
            inv_repl = installed_kw * INVERTER_COST_PER_KW if yr1 == INVERTER_REPLACE_YR else 0.0
            emi      = loan_emi if yr1 <= loan_tenure else 0.0
            cashflows.append(round(savings - maint - inv_repl - emi, 2))
        return cashflows

    def _payback(self, cashflows: List[float], investment: float) -> float:
        cumulative = 0.0
        for i, cf in enumerate(cashflows):
            cumulative += cf
            if cumulative >= investment:
                prev = cumulative - cf
                frac = (investment - prev) / cf if cf > 0 else 0
                return round(i + frac, 1)
        return float("inf")

    def _npv(self, cashflows: List[float], investment: float) -> float:
        pv = sum(cf / (1 + DISCOUNT_RATE) ** (i + 1) for i, cf in enumerate(cashflows))
        return round(pv - investment)

    def _irr(self, cashflows: List[float], investment: float) -> float:
        all_cf = [-investment] + cashflows
        if all_cf[0] >= 0:
            return 0.0
        lo, hi, mid = 0.0, 5.0, 0.0
        for _ in range(120):
            mid = (lo + hi) / 2
            npv = sum(cf / (1 + mid) ** i for i, cf in enumerate(all_cf))
            if abs(npv) < 0.5:
                break
            lo, hi = (mid, hi) if npv > 0 else (lo, mid)
        return round(mid * 100, 2)

    def _lcoe(self, annual_kwh: List[float], net_cost: float) -> float:
        """
        Levelised Cost of Energy over 25 years.
        LCOE = PV of all costs / PV of all energy generated.
        """
        maint_base = net_cost * MAINTENANCE_RATE
        pv_costs   = net_cost
        pv_energy  = 0.0
        for yr in range(ANALYSIS_YEARS):
            yr1       = yr + 1
            discount  = (1 + DISCOUNT_RATE) ** yr1
            maint     = maint_base * (1 + INFLATION_RATE) ** yr
            inv_repl  = 0.0   # inverter replacement — separate from generation cost
            pv_costs += (maint + inv_repl) / discount
            pv_energy += annual_kwh[yr] / discount
        return round(pv_costs / pv_energy, 2) if pv_energy > 0 else 0.0

    def _recommendation(self, base: ScenarioResult, pess: ScenarioResult) -> str:
        pb  = base.payback_years_25
        npv = base.npv_25
        irr = base.irr_pct
        pess_ok = pess.npv_25 > 0 and pess.payback_years_25 != float("inf")

        if pb <= 7 and npv > 0 and irr >= 15:
            return "STRONG BUY — excellent returns across all scenarios."
        elif pb <= 10 and npv > 0 and pess_ok:
            return "BUY — good investment with acceptable downside risk."
        elif pb <= 12 and npv > 0:
            return "CONDITIONAL BUY — viable under base and optimistic scenarios. Review tariff assumptions."
        elif npv > 0:
            return "HOLD — marginally positive. Consider energy efficiency measures first."
        else:
            return "AVOID — investment does not recover within panel lifetime under base assumptions."

    def _warnings(self, scenarios, monthly_kwh, annual_kwh,
                  net_cost, budget_inr, loan_emi) -> List[str]:
        warns = []
        base  = next(s for s in scenarios if s.scenario == "base")
        pess  = next(s for s in scenarios if s.scenario == "pessimistic")

        if pess.npv_25 < 0:
            warns.append(
                "Pessimistic scenario yields negative NPV — returns depend heavily on tariff escalation.")
        if base.payback_years_25 == float("inf"):
            warns.append("System does not achieve payback within 25 years under base tariff scenario.")
        elif base.payback_years_25 > 12:
            warns.append(
                f"Base payback of {base.payback_years_25:.0f} years is long relative to 25-year panel life.")
        if base.payback_years_15 == float("inf"):
            warns.append(
                "Payback is not achieved within the 15-year ML forecast window — "
                "recovery depends on CAGR-extension years (higher uncertainty).")
        if loan_emi > 0 and loan_emi > annual_kwh[0] * 5.0:
            warns.append(
                "Annual loan repayment may exceed year-1 savings — "
                "expect negative net cashflow in early years.")
        coverage = annual_kwh[0] / (monthly_kwh * 12) * 100
        if coverage > 130:
            warns.append(
                f"System generates {coverage:.0f}% of annual consumption. "
                "Confirm net metering is active to benefit from export.")

        return warns

    def _breakeven_cagr(self, annual_kwh: List[float], net_cost: float,
                        tariff_yr1: float, installed_kw: float,
                        loan_emi: float, loan_tenure: int) -> float:
        """
        Minimum annual tariff CAGR at which the investment pays back within
        ANALYSIS_YEARS. Binary search over CAGR space.
        Returns the breakeven rate as a percentage (e.g. 1.8 means 1.8%/yr).
        Returns None if the investment pays back even at 0% tariff growth.
        """
        maint_base = net_cost * MAINTENANCE_RATE

        def _npv_at_cagr(cagr: float) -> float:
            pv = 0.0
            for yr in range(ANALYSIS_YEARS):
                yr1     = yr + 1
                tariff  = tariff_yr1 * (1 + cagr) ** yr
                savings = annual_kwh[yr] * tariff
                maint   = maint_base * (1 + INFLATION_RATE) ** yr
                inv_r   = installed_kw * INVERTER_COST_PER_KW if yr1 == INVERTER_REPLACE_YR else 0.0
                emi     = loan_emi if yr1 <= loan_tenure else 0.0
                cf      = savings - maint - inv_r - emi
                pv     += cf / (1 + DISCOUNT_RATE) ** yr1
            return pv - net_cost

        # If profitable at 0% growth already, breakeven CAGR is 0 or negative
        if _npv_at_cagr(0.0) >= 0:
            return 0.0

        # Binary search between 0% and 20%
        lo, hi = 0.0, 0.20
        for _ in range(60):
            mid = (lo + hi) / 2
            if _npv_at_cagr(mid) >= 0:
                hi = mid
            else:
                lo = mid
            if hi - lo < 0.0001:
                break

        be = round(hi * 100, 2)
        return be if be <= 19.9 else None   # None = never breaks even

    def _cost_overrun_flag(self, net_cost: float, budget_inr: float) -> Dict:
        """
        Solar installations in India commonly run 10–15% over quote due to
        structural surprises, wiring upgrades, and permit delays.
        Returns a plain dict with the stressed cost and a flag if it exceeds budget.
        """
        OVERRUN_PCT = 0.12          # 12% — conservative mid-point
        stressed    = round(net_cost * (1 + OVERRUN_PCT))
        over_budget = budget_inr > 0 and stressed > budget_inr
        return {
            "overrun_assumption_pct":  OVERRUN_PCT * 100,
            "stressed_cost_inr":       stressed,
            "exceeds_budget":          over_budget,
            "budget_shortfall_inr":    round(stressed - budget_inr) if over_budget else 0,
        }

    def _loan_stress(self, loan_emi: float, annual_kwh: List[float],
                     tariff_yr1: float, loan_tenure: int) -> Dict:
        """
        Tests whether the user can service the loan if the rate rises by 2 pp.
        Compares stressed EMI against year-1 solar savings.
        Only populated when a loan is present.
        """
        if loan_emi == 0:
            return {"loan_present": False}

        yr1_savings = annual_kwh[0] * tariff_yr1
        emi_cover   = round(yr1_savings / loan_emi, 2) if loan_emi > 0 else None
        stressed    = loan_emi * 1.18      # ~2pp rate increase proxy on typical tenure
        flag        = stressed > yr1_savings

        return {
            "loan_present":           True,
            "annual_emi_inr":         round(loan_emi),
            "year1_savings_inr":      round(yr1_savings),
            "emi_coverage_ratio":     emi_cover,   # >1 means savings cover EMI in yr 1
            "stressed_emi_inr":       round(stressed),
            "stressed_emi_flag":      flag,
            "note": (
                "Stressed EMI (rate +2pp) exceeds year-1 savings — "
                "expect net outflow in early years if rates rise."
            ) if flag else (
                "Year-1 savings comfortably cover EMI even under rate stress."
            ),
        }

    # ── entry point ───────────────────────────────────────────

    def run(self, inputs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Single entry point.

        Required keys:
            installed_kw, net_cost_inr, annual_kwh (list[25]),
            tariff_base (list[15]), tariff_optimistic (list[15]),
            tariff_pessimistic (list[15]), tariff_cagr_pct,
            monthly_kwh, budget_inr
        Optional:
            loan_amount_inr, loan_rate_annual, loan_tenure_years
        """
        net_cost     = inputs["net_cost_inr"]
        installed_kw = inputs["installed_kw"]
        annual_kwh   = inputs["annual_kwh"][:ANALYSIS_YEARS]
        monthly_kwh  = inputs["monthly_kwh"]
        budget_inr   = inputs["budget_inr"]
        base_cagr    = inputs["tariff_cagr_pct"]

        loan_amt     = inputs.get("loan_amount_inr", 0)
        loan_rate    = inputs.get("loan_rate_annual", 0.09)
        loan_tenure  = inputs.get("loan_tenure_years", 7)
        loan_emi     = self._annual_emi(loan_amt, loan_rate, loan_tenure)

        # Build 25-year tariff series per scenario
        tariffs = {
            "base":        self._extend_tariff(inputs["tariff_base"],        base_cagr),
            "optimistic":  self._extend_tariff(inputs["tariff_optimistic"],  base_cagr * CAGR_OPT_MULT),
            "pessimistic": self._extend_tariff(inputs["tariff_pessimistic"], base_cagr * CAGR_PESS_MULT),
        }

        scenario_results = []
        for name in SCENARIOS:
            cfs = self._cashflows(annual_kwh, tariffs[name], net_cost,
                                  installed_kw, loan_emi, loan_tenure)

            # 15-year slice (ML forecast window — high confidence)
            cfs_15 = cfs[:FORECAST_YEARS]
            pb_15  = self._payback(cfs_15, net_cost)
            npv_15 = self._npv(cfs_15, net_cost)

            # 25-year (full panel lifetime — includes CAGR extension)
            pb_25  = self._payback(cfs, net_cost)
            npv_25 = self._npv(cfs, net_cost)
            irr    = self._irr(cfs, net_cost)

            scenario_results.append(ScenarioResult(
                scenario=name,
                payback_years_15=pb_15,
                npv_15=npv_15,
                total_savings_15=round(sum(cfs_15)),
                payback_years_25=pb_25,
                npv_25=npv_25,
                irr_pct=irr,
                total_savings_25=round(sum(cfs)),
                annual_cashflows=cfs,
                forecast_boundary=FORECAST_YEARS,
            ))

        base_s = next(s for s in scenario_results if s.scenario == "base")
        pess_s = next(s for s in scenario_results if s.scenario == "pessimistic")

        lcoe     = self._lcoe(annual_kwh, net_cost)
        rec      = self._recommendation(base_s, pess_s)
        warnings = self._warnings(scenario_results, monthly_kwh, annual_kwh,
                                  net_cost, budget_inr, loan_emi)

        # ── Three lightweight risk additions ──────────────────
        tariff_yr1     = tariffs["base"][0]
        breakeven_cagr = self._breakeven_cagr(
            annual_kwh, net_cost, tariff_yr1, installed_kw, loan_emi, loan_tenure)
        cost_overrun   = self._cost_overrun_flag(net_cost, budget_inr)
        loan_stress    = self._loan_stress(loan_emi, annual_kwh, tariff_yr1, loan_tenure)

        result = ROIResult(
            viable=True,
            notes=[
                f"Years 1–{FORECAST_YEARS}: tariff from ML forecast model (CEA data, high confidence).",
                f"Years {FORECAST_YEARS+1}–{ANALYSIS_YEARS}: cluster CAGR continuation "
                f"({base_cagr*100:.1f}% base / {base_cagr*CAGR_OPT_MULT*100:.1f}% optimistic / "
                f"{base_cagr*CAGR_PESS_MULT*100:.1f}% pessimistic). Treat as assumption, not forecast.",
            ],
            scenarios=scenario_results,
            lcoe_inr_per_kwh=lcoe,
            loan_emi_annual=round(loan_emi),
            recommendation=rec,
            warnings=warnings,
            generated_at=datetime.now().isoformat(),
        )

        out = self._to_dict(result)
        out["risk"] = {
            "breakeven_tariff_cagr_pct": breakeven_cagr,
            "breakeven_note": (
                f"Investment pays back within {ANALYSIS_YEARS} years as long as "
                f"tariffs grow at least {breakeven_cagr:.1f}%/yr."
            ) if breakeven_cagr is not None else (
                "Investment does not pay back within panel lifetime even under optimistic tariff growth."
            ),
            "cost_overrun":  cost_overrun,
            "loan_stress":   loan_stress,
        }
        return out

    def _to_dict(self, obj) -> Dict[str, Any]:
        import dataclasses
        def _c(o):
            if dataclasses.is_dataclass(o):
                return {k: _c(v) for k, v in dataclasses.asdict(o).items()}
            if isinstance(o, list):
                return [_c(i) for i in o]
            if isinstance(o, float) and o == float("inf"):
                return "not_achievable"
            return o
        return _c(obj)


# ──────────────────────────────────────────────────────────────
# DEMO
# ──────────────────────────────────────────────────────────────

def run_demo():
    import sys
    import pandas as pd
    sys.path.insert(0, str(__import__('config').ENGINE_DIR))
    from system_sizing_and_cost import SolarSystemSizer
    import config

    # ── Config ────────────────────────────────────────────────
    STATE        = "Tamil Nadu"
    TECH_JSON    = str(config.TECHNOLOGY_TRENDS_JSON)
    FORECAST_CSV = str(config.FORECAST_LONG_CSV)
    CAGR_JSON    = str(config.CLUSTER_CAGR_JSON)
    OUT_JSON     = str(config.ROI_OUTPUT_JSON)

    # ── Step 1: Run sizing (reads recommended tech from JSON) ─
    sizer  = SolarSystemSizer()
    sizing = sizer.run({
        "usable_area_sqm":        32.0,
        "shading_loss_frac":       0.05,
        "monthly_kwh":            400,
        "peak_sun_hours":           4.7,
        "state":                  STATE,
        "budget_inr":             250000,
        "technology_trends_json": TECH_JSON,
    })

    if not sizing["viable"]:
        print(f"Sizing failed: {sizing['notes']}")
        return

    # ── Step 2: Load 15-year tariff series from forecast CSV ──
    # forecast_multiyear_long.csv columns:
    #   state, state_cluster, forecast_year, scenario, tariff_rs_kwh
    forecast_df = pd.read_csv(FORECAST_CSV)
    state_df    = forecast_df[forecast_df["state"] == STATE].copy()

    if state_df.empty:
        raise ValueError(f"State '{STATE}' not found in {FORECAST_CSV}. "
                         "Run forecast_multiyear.py first.")

    state_df = state_df.sort_values("forecast_year")
    cluster  = state_df["state_cluster"].iloc[0]

    # ── Step 3: Load CAGR rate for this state's cluster ───────
    # Loaded before get_tariff_series so the fallback can use it for padding.
    with open(CAGR_JSON, "r") as f:
        cagr_data = json.load(f)

    base_cagr = cagr_data["clusters"][cluster]["base"] / 100

    def get_tariff_series(scenario: str):
        rows = state_df[state_df["scenario"] == scenario]["tariff_rs_kwh"].tolist()
        if len(rows) == 0:
            raise ValueError(
                f"No tariff data found for state='{STATE}', scenario='{scenario}' "
                f"in {FORECAST_CSV}. Run forecast_multiyear.py first."
            )
        if len(rows) != 15:
            # Soft fallback: pad missing years by compounding from the last known
            # value at the cluster base CAGR. Warns the user — does not crash.
            print(f"  WARNING: Expected 15 tariff values for {STATE}/{scenario}, "
                  f"got {len(rows)}. Padding {15 - len(rows)} missing year(s) "
                  f"via CAGR extrapolation ({base_cagr*100:.1f}%).")
            last = rows[-1]
            while len(rows) < 15:
                last = round(last * (1 + base_cagr), 2)
                rows.append(last)
        return rows

    tariff_base        = get_tariff_series("base")
    tariff_optimistic  = get_tariff_series("optimistic")
    tariff_pessimistic = get_tariff_series("pessimistic")

    # ── Step 4: Run ROI calculator ────────────────────────────
    calc   = ROICalculator()
    result = calc.run({
        "installed_kw":       sizing["sizing"]["installed_kw"],
        "net_cost_inr":       sizing["costs"]["net_cost"],
        "annual_kwh":         sizing["performance"]["annual_kwh"],
        "tariff_base":        tariff_base,
        "tariff_optimistic":  tariff_optimistic,
        "tariff_pessimistic": tariff_pessimistic,
        "tariff_cagr_pct":    base_cagr,
        "monthly_kwh":        400,
        "budget_inr":         250000,
        "loan_amount_inr":    100000,
        "loan_rate_annual":   0.085,
        "loan_tenure_years":  7,
    })

    # ── Print output ──────────────────────────────────────────
    print("\n" + "=" * 68)
    print(f"ROI ANALYSIS — DEMO  ({STATE})")
    print("=" * 68)
    print(f"\n  System    : {sizing['sizing']['installed_kw']} kW  |  Net cost ₹{sizing['costs']['net_cost']:,.0f}")
    print(f"  Cluster   : {cluster}  |  Base CAGR (yrs 16–25): {base_cagr*100:.1f}%")
    if result["loan_emi_annual"]:
        print(f"  Loan EMI  : ₹{result['loan_emi_annual']:,.0f}/year  (₹{result['loan_emi_annual']//12:,.0f}/month)")

    print(f"\n  ── 15-YEAR WINDOW  (ML forecast, high confidence) ──────────────")
    print(f"  {'Scenario':<14} {'Payback':>10} {'NPV (₹)':>14} {'15yr Net Savings':>18}")
    print(f"  {'─'*14} {'─'*10} {'─'*14} {'─'*18}")
    for s in result["scenarios"]:
        pb     = s["payback_years_15"]
        pb_str = f"{pb:.1f} yr" if pb != "not_achievable" else "beyond 15yr"
        print(f"  {s['scenario']:<14} {pb_str:>10} {s['npv_15']:>14,.0f} {s['total_savings_15']:>18,.0f}")

    print(f"\n  ── 25-YEAR WINDOW  (yrs 16–25 = CAGR assumption) ──────────────")
    print(f"  {'Scenario':<14} {'Payback':>10} {'NPV (₹)':>14} {'IRR':>8} {'25yr Net Savings':>18}")
    print(f"  {'─'*14} {'─'*10} {'─'*14} {'─'*8} {'─'*18}")
    for s in result["scenarios"]:
        pb     = s["payback_years_25"]
        pb_str = f"{pb:.1f} yr" if pb != "not_achievable" else "—"
        print(f"  {s['scenario']:<14} {pb_str:>10} {s['npv_25']:>14,.0f} "
              f"{s['irr_pct']:>7.1f}% {s['total_savings_25']:>18,.0f}")

    print(f"\n  LCOE      : ₹{result['lcoe_inr_per_kwh']:.2f}/kWh  "
          f"(vs grid ₹{tariff_base[0]:.2f}/kWh today)")
    print(f"\n  ▶ {result['recommendation']}")

    print(f"\n  ── RISK INDICATORS ─────────────────────────────────────────────")
    risk = result["risk"]
    be   = risk["breakeven_tariff_cagr_pct"]
    print(f"  Breakeven tariff CAGR : {be:.1f}%/yr  — {risk['breakeven_note']}")

    co = risk["cost_overrun"]
    overrun_str = (f"  ⚠  Stressed cost ₹{co['stressed_cost_inr']:,.0f} "
                   f"exceeds budget by ₹{co['budget_shortfall_inr']:,.0f}."
                   if co["exceeds_budget"]
                   else f"  ✓  Stressed cost ₹{co['stressed_cost_inr']:,.0f} "
                        f"stays within budget (+{co['overrun_assumption_pct']:.0f}% overrun assumed).")
    print(f"  Cost overrun (+12%)   : {overrun_str}")

    ls = risk["loan_stress"]
    if ls["loan_present"]:
        stress_str = f"  {'⚠' if ls['stressed_emi_flag'] else '✓'}  {ls['note']}"
        print(f"  Loan stress (+2pp)    : {stress_str}")

    print(f"\n  FORECAST NOTES")
    for n in result["notes"]:
        print(f"    • {n}")

    if result["warnings"]:
        print(f"\n  WARNINGS")
        for w in result["warnings"]:
            print(f"    • {w}")

    with open(OUT_JSON, "w") as f:
        json.dump(result, f, indent=2, default=str)
    print(f"\n  ✅ Exported → {OUT_JSON}")


if __name__ == "__main__":
    run_demo()