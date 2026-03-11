"""
system_sizing_and_cost.py
─────────────────────────
Solar system sizing, cost estimation, performance forecast, and financial analysis.

Rooftop feasibility (structural check, shading measurement, usable area) is handled
by on-site vendor assessment. This module takes those results as inputs.

Inputs required:
    usable_area_sqm       : usable roof area in m² (from vendor assessment)
    shading_loss_frac     : fraction of generation lost to shading, e.g. 0.05 (from vendor)
    monthly_kwh           : household monthly electricity consumption
    peak_sun_hours        : daily peak sun hours for the location (from location module)
    state                 : Indian state name
    budget_inr            : maximum available budget
    technology_trends_json: path to technology_trends.json (from tech_trend_analysis.py)
                            Module reads the recommended technology automatically.
                            Optional override keys: panel_tech, panel_efficiency_pct,
                            panel_cost_per_w_inr (if user wants a specific technology)

Output: plain dict, JSON-exportable.
    sizing   : installed_kw, num_panels, panel specs, inverter specs
    costs    : itemised cost breakdown, subsidies, net_cost
    performance : year1_kwh, annual_kwh[25], consumption_cover, PR, CF
    No financial analysis — that lives in roi_calculator.py.
"""

import json
import math
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
from datetime import datetime


# ──────────────────────────────────────────────────────────────
# CONSTANTS
# ──────────────────────────────────────────────────────────────

SYSTEM_LOSSES = {
    "inverter":    0.97,
    "dc_wiring":   0.02,
    "ac_wiring":   0.01,
    "soiling":     0.04,
    "mismatch":    0.02,
    "temperature": 0.08,
    "other":       0.01,
}

PANEL_AREA_M2        = 2.0
PANEL_STC_W_M2       = 1000
PANEL_DEGRADATION    = 0.005    # 0.5%/year
INDIA_YIELD_RANGE    = (1350, 1700)
DC_AC_MIN, DC_AC_MAX = 0.8, 1.3

MNRE_SUBSIDY = {
    "tier1_kw": 3.0,  "tier1_rate": 18000,
    "tier2_kw": 10.0, "tier2_rate":  9000,
}

STATE_COSTS = {
    "Maharashtra":      {"cost_per_kw": 8500, "permit": 10000, "subsidy_extra": False},
    "Delhi":            {"cost_per_kw": 9000, "permit": 12000, "subsidy_extra": False},
    "Karnataka":        {"cost_per_kw": 7500, "permit":  7000, "subsidy_extra": True},
    "Tamil Nadu":       {"cost_per_kw": 7800, "permit":  8000, "subsidy_extra": True},
    "Telangana":        {"cost_per_kw": 7200, "permit":  7500, "subsidy_extra": False},
    "Gujarat":          {"cost_per_kw": 7000, "permit":  6500, "subsidy_extra": True},
    "West Bengal":      {"cost_per_kw": 7500, "permit":  8000, "subsidy_extra": False},
    "Rajasthan":        {"cost_per_kw": 6500, "permit":  5000, "subsidy_extra": True},
    "Madhya Pradesh":   {"cost_per_kw": 6000, "permit":  5000, "subsidy_extra": False},
    "Uttar Pradesh":    {"cost_per_kw": 6500, "permit":  6000, "subsidy_extra": False},
    "Andhra Pradesh":   {"cost_per_kw": 6800, "permit":  6500, "subsidy_extra": True},
    "Kerala":           {"cost_per_kw": 7200, "permit":  7000, "subsidy_extra": True},
    "Haryana":          {"cost_per_kw": 7000, "permit":  6500, "subsidy_extra": False},
    "Punjab":           {"cost_per_kw": 7000, "permit":  6000, "subsidy_extra": False},
    "Bihar":            {"cost_per_kw": 5500, "permit":  4000, "subsidy_extra": False},
    "Jharkhand":        {"cost_per_kw": 5500, "permit":  4000, "subsidy_extra": False},
    "Odisha":           {"cost_per_kw": 5800, "permit":  4500, "subsidy_extra": False},
    "Chhattisgarh":     {"cost_per_kw": 5500, "permit":  4000, "subsidy_extra": False},
    "Assam":            {"cost_per_kw": 6000, "permit":  5000, "subsidy_extra": False},
    "Himachal Pradesh": {"cost_per_kw": 6500, "permit":  5500, "subsidy_extra": True},
    "Uttarakhand":      {"cost_per_kw": 6500, "permit":  5500, "subsidy_extra": False},
    "Goa":              {"cost_per_kw": 8000, "permit":  7500, "subsidy_extra": False},
}
DEFAULT_STATE_COSTS = {"cost_per_kw": 6000, "permit": 5000, "subsidy_extra": False}

INVERTERS = [
    {"brand": "Sungrow", "model": "SG3KTL",    "kw":  3.0, "price_per_kw": 7500},
    {"brand": "Sungrow", "model": "SG5KTL-MT", "kw":  5.0, "price_per_kw": 7500},
    {"brand": "Huawei",  "model": "SUN2000-5K", "kw":  5.0, "price_per_kw": 8200},
    {"brand": "Sungrow", "model": "SG10KTL",   "kw": 10.0, "price_per_kw": 7200},
    {"brand": "Huawei",  "model": "SUN2000-12K","kw": 12.0, "price_per_kw": 7800},
    {"brand": "Growatt", "model": "MID15KTL",   "kw": 15.0, "price_per_kw": 6800},
    {"brand": "Sungrow", "model": "SG20KTL",   "kw": 20.0, "price_per_kw": 6500},
]


# ──────────────────────────────────────────────────────────────
# OUTPUT DATACLASSES
# ──────────────────────────────────────────────────────────────

@dataclass
class Sizing:
    required_kw:      float
    installed_kw:     float
    num_panels:       int
    panel_wattage_w:  int
    panel_tech:       str
    panel_efficiency: float
    inverter_brand:   str
    inverter_model:   str
    inverter_kw:      float
    num_inverters:    int
    dc_ac_ratio:      float
    roof_limited:     bool

@dataclass
class Costs:
    panels:               float
    inverter:             float
    mounting:             float
    electrical:           float
    labour:               float
    permit:               float
    miscellaneous:        float
    contingency:          float
    total_before_subsidy: float
    mnre_subsidy:         float
    state_subsidy:        float
    net_cost:             float
    cost_per_kw:          float

@dataclass
class Performance:
    year1_kwh:         float
    monthly_avg_kwh:   float
    consumption_cover: float
    performance_ratio: float
    capacity_factor:   float
    annual_kwh:        List[float] = field(default_factory=list)

@dataclass
class Result:
    viable:          bool
    notes:           List[str]
    sizing:          Optional[Sizing]
    costs:           Optional[Costs]
    performance:     Optional[Performance]
    warnings:        List[str]
    recommendations: List[str]
    generated_at:    str


# ──────────────────────────────────────────────────────────────
# MAIN CLASS
# ──────────────────────────────────────────────────────────────

class SolarSystemSizer:

    # ── helpers ───────────────────────────────────────────────

    def _sys_eff(self) -> float:
        L = SYSTEM_LOSSES
        return (L["inverter"] * (1-L["dc_wiring"]) * (1-L["ac_wiring"])
                * (1-L["soiling"]) * (1-L["mismatch"])
                * (1-L["temperature"]) * (1-L["other"]))

    def _panel_w(self, eff_pct: float) -> int:
        w = eff_pct / 100 * PANEL_AREA_M2 * PANEL_STC_W_M2
        return int(w // 5) * 5

    def _inverter(self, dc_kw: float) -> Dict[str, Any]:
        for inv in sorted(INVERTERS, key=lambda x: x["kw"]):
            if DC_AC_MIN <= dc_kw / inv["kw"] <= DC_AC_MAX:
                return {**inv, "qty": 1}
        for inv in sorted(INVERTERS, key=lambda x: x["kw"]):
            if DC_AC_MIN <= dc_kw / (inv["kw"] * 2) <= DC_AC_MAX:
                return {**inv, "qty": 2}
        return {**max(INVERTERS, key=lambda x: x["kw"]), "qty": 1}

    # ── step 1: size ──────────────────────────────────────────

    def size(self, monthly_kwh, peak_sun_hours, usable_area_sqm, efficiency_pct, panel_tech) -> Sizing:
        sys_eff     = self._sys_eff()
        required_kw = (monthly_kwh / 30.44) / (peak_sun_hours * sys_eff) * 1.10
        panel_w     = self._panel_w(efficiency_pct)
        num_panels  = math.ceil(required_kw * 1000 / panel_w)

        max_by_roof  = int(usable_area_sqm / PANEL_AREA_M2)
        roof_limited = num_panels > max_by_roof
        if roof_limited:
            num_panels = max_by_roof

        installed_kw = round(num_panels * panel_w / 1000, 2)
        inv          = self._inverter(installed_kw)

        return Sizing(
            required_kw=round(required_kw, 2),
            installed_kw=installed_kw,
            num_panels=num_panels,
            panel_wattage_w=panel_w,
            panel_tech=panel_tech,
            panel_efficiency=efficiency_pct,
            inverter_brand=inv["brand"],
            inverter_model=inv["model"],
            inverter_kw=inv["kw"],
            num_inverters=inv["qty"],
            dc_ac_ratio=round(installed_kw / (inv["kw"] * inv["qty"]), 2),
            roof_limited=roof_limited,
        )

    # ── step 2: costs ─────────────────────────────────────────

    def estimate_costs(self, sizing: Sizing, state: str, panel_cost_per_w: float) -> Costs:
        cap  = sizing.installed_kw
        reg  = STATE_COSTS.get(state, DEFAULT_STATE_COSTS)
        inv  = next((i for i in INVERTERS if i["model"] == sizing.inverter_model), INVERTERS[0])

        panels_c    = sizing.num_panels * sizing.panel_wattage_w * panel_cost_per_w
        inverter_c  = sizing.num_inverters * sizing.inverter_kw * inv["price_per_kw"]
        mounting_c  = cap * 8000
        electrical_c= cap * 6000
        labour_c    = cap * reg["cost_per_kw"]
        permit_c    = reg["permit"]
        misc_c      = (panels_c + inverter_c + mounting_c + electrical_c) * 0.05
        subtotal    = panels_c + inverter_c + mounting_c + electrical_c + labour_c + permit_c + misc_c
        contingency = subtotal * 0.05
        total_before= round(subtotal + contingency)

        if cap <= MNRE_SUBSIDY["tier1_kw"]:
            mnre = cap * MNRE_SUBSIDY["tier1_rate"]
        elif cap <= MNRE_SUBSIDY["tier2_kw"]:
            mnre = (MNRE_SUBSIDY["tier1_kw"] * MNRE_SUBSIDY["tier1_rate"]
                    + (cap - MNRE_SUBSIDY["tier1_kw"]) * MNRE_SUBSIDY["tier2_rate"])
        else:
            mnre = (MNRE_SUBSIDY["tier1_kw"] * MNRE_SUBSIDY["tier1_rate"]
                    + 7.0 * MNRE_SUBSIDY["tier2_rate"])

        state_sub = cap * 5000 if reg["subsidy_extra"] else 0.0
        net_cost  = max(total_before - mnre - state_sub, total_before * 0.60)

        return Costs(
            panels=round(panels_c), inverter=round(inverter_c),
            mounting=round(mounting_c), electrical=round(electrical_c),
            labour=round(labour_c), permit=round(permit_c),
            miscellaneous=round(misc_c), contingency=round(contingency),
            total_before_subsidy=total_before,
            mnre_subsidy=round(mnre), state_subsidy=round(state_sub),
            net_cost=round(net_cost), cost_per_kw=round(net_cost / cap),
        )

    # ── step 3: performance ───────────────────────────────────

    def forecast_performance(self, sizing: Sizing, peak_sun_hours, shading_loss_frac, monthly_kwh) -> Performance:
        pr    = self._sys_eff() * (1 - shading_loss_frac)
        year1 = sizing.installed_kw * peak_sun_hours * 365 * pr

        # Sanity check against Indian yield range
        yld = year1 / sizing.installed_kw
        if yld < INDIA_YIELD_RANGE[0]:
            year1 = sizing.installed_kw * INDIA_YIELD_RANGE[0]
        elif yld > INDIA_YIELD_RANGE[1]:
            year1 = sizing.installed_kw * INDIA_YIELD_RANGE[1]

        annual_kwh = [round(year1 * ((1 - PANEL_DEGRADATION) ** yr), 1) for yr in range(25)]

        return Performance(
            year1_kwh=round(year1, 1),
            monthly_avg_kwh=round(year1 / 12, 1),
            consumption_cover=round(year1 / (monthly_kwh * 12) * 100, 1),
            performance_ratio=round(pr, 3),
            capacity_factor=round(year1 / (sizing.installed_kw * 8760), 3),
            annual_kwh=annual_kwh,
        )

    # ── step 4: insights ──────────────────────────────────────

    def _insights(self, sizing, costs, performance, budget_inr):
        warnings, recs = [], []

        if sizing.roof_limited:
            warnings.append("Roof space is the binding constraint — panel count capped below requirement. "
                            "Consider higher-efficiency panels.")
        if costs.net_cost > budget_inr:
            warnings.append(f"Net cost ₹{costs.net_cost:,.0f} exceeds budget ₹{budget_inr:,.0f}. "
                            "Consider reducing system size or exploring solar financing.")
        if performance.consumption_cover < 70:
            warnings.append(f"System covers {performance.consumption_cover:.0f}% of annual consumption. "
                            "Consider a larger system if roof and budget allow.")
        if performance.consumption_cover > 130:
            warnings.append(f"System oversized at {performance.consumption_cover:.0f}% coverage. "
                            "Confirm net metering is available.")

        if DC_AC_MIN + 0.05 <= sizing.dc_ac_ratio <= DC_AC_MAX - 0.05:
            recs.append("DC/AC ratio is well-matched — inverter will run efficiently.")
        if performance.capacity_factor >= 0.17:
            recs.append("Good irradiance — system should perform above Indian average.")
        if performance.consumption_cover >= 90 and performance.consumption_cover <= 115:
            recs.append("System is well-sized for your consumption.")

        return warnings, recs

    # ── tech loader ───────────────────────────────────────────

    def _load_recommended_tech(self, json_path: str):
        """
        Read technology_trends.json and return (tech_name, eff_pct, cost_per_w)
        for the recommended technology (highest value score in HIGH confidence tier).
        Raises FileNotFoundError if path is wrong.
        Raises ValueError if no recommended technology found.
        """
        with open(json_path, "r") as f:
            data = json.load(f)

        stats = data.get("efficiency_stats", [])
        recommended = [s for s in stats if s.get("recommended") is True]

        if not recommended:
            raise ValueError(
                f"No recommended technology found in {json_path}. "
                "Run tech_trend_analysis.py first."
            )

        # Pick highest value score among recommended
        best = max(recommended, key=lambda s: s.get("value_score", 0))
        return best["technology"], float(best["eff_mean"]), float(best["cost_per_w"])

    # ── entry point ───────────────────────────────────────────

    def run(self, inputs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Single entry point.

        Required keys:
            usable_area_sqm, shading_loss_frac,
            monthly_kwh, peak_sun_hours, state, budget_inr,
            technology_trends_json  (path to technology_trends.json)

        Optional overrides (skip JSON lookup if provided):
            panel_tech, panel_efficiency_pct, panel_cost_per_w_inr
        """

        if inputs["usable_area_sqm"] < 10:
            return {"viable": False, "notes": ["Usable area below 10 m² — insufficient for a meaningful system."]}

        # ── Load panel data from technology_trends.json ───────
        # Use override keys if supplied, otherwise read recommended tech from JSON
        if all(k in inputs for k in ("panel_tech", "panel_efficiency_pct", "panel_cost_per_w_inr")):
            panel_tech     = inputs["panel_tech"]
            panel_eff      = inputs["panel_efficiency_pct"]
            panel_cost_w   = inputs["panel_cost_per_w_inr"]
            tech_source    = "manual override"
        else:
            panel_tech, panel_eff, panel_cost_w = self._load_recommended_tech(
                inputs["technology_trends_json"]
            )
            tech_source = inputs["technology_trends_json"]

        # ── Steps ─────────────────────────────────────────────
        sizing = self.size(
            monthly_kwh=     inputs["monthly_kwh"],
            peak_sun_hours=  inputs["peak_sun_hours"],
            usable_area_sqm= inputs["usable_area_sqm"],
            efficiency_pct=  panel_eff,
            panel_tech=      panel_tech,
        )
        if sizing.num_panels < 2:
            return {"viable": False, "notes": ["Fewer than 2 panels fit — system not viable."]}

        notes = []
        if sizing.roof_limited:
            notes.append(f"Roof space limits system to {sizing.num_panels} panels "
                         f"({sizing.installed_kw} kW) — below the {sizing.required_kw} kW needed.")

        costs       = self.estimate_costs(sizing, inputs["state"], panel_cost_w)
        performance = self.forecast_performance(
            sizing, inputs["peak_sun_hours"],
            inputs.get("shading_loss_frac", 0.0), inputs["monthly_kwh"]
        )
        warnings, recs = self._insights(sizing, costs, performance, inputs["budget_inr"])

        result = Result(
            viable=True, notes=notes, sizing=sizing, costs=costs,
            performance=performance, warnings=warnings, recommendations=recs,
            generated_at=datetime.now().isoformat(),
        )
        out = self._to_dict(result)
        out["tech_source"] = tech_source   # so downstream knows where panel data came from
        return out

    def _to_dict(self, obj):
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
    import config
    sizer  = SolarSystemSizer()
    inputs = {
        # From vendor site visit
        "usable_area_sqm":   32.0,
        "shading_loss_frac":  0.05,
        # From household
        "monthly_kwh":       400,
        "budget_inr":        250000,
        # From location module
        "peak_sun_hours":      4.7,   # Chennai
        "state":          "Tamil Nadu",
        # From tech_trend_analysis.py — reads recommended tech automatically
        "technology_trends_json": str(config.TECHNOLOGY_TRENDS_JSON),
    }

    r = sizer.run(inputs)

    print("\n" + "=" * 60)
    print("SOLAR SYSTEM SIZING — DEMO  (Chennai, Tamil Nadu)")
    print("=" * 60)

    if not r["viable"]:
        for n in r["notes"]:
            print(f"\n  ✗ {n}")
        return

    if r["notes"]:
        for n in r["notes"]:
            print(f"\n  NOTE: {n}")

    print(f"\n  Tech source  : {r['tech_source']}")

    s = r["sizing"]
    print(f"\n  SYSTEM")
    print(f"    Required     : {s['required_kw']} kW")
    print(f"    Installed    : {s['installed_kw']} kW  ({s['num_panels']} × {s['panel_wattage_w']}W  {s['panel_tech']}  {s['panel_efficiency']}%)")
    print(f"    Inverter     : {s['num_inverters']}× {s['inverter_brand']} {s['inverter_model']} ({s['inverter_kw']} kW)  DC/AC {s['dc_ac_ratio']}")

    c = r["costs"]
    print(f"\n  COSTS  [₹]")
    print(f"    Panels       : {c['panels']:>10,.0f}")
    print(f"    Inverter     : {c['inverter']:>10,.0f}")
    print(f"    Mounting     : {c['mounting']:>10,.0f}")
    print(f"    Electrical   : {c['electrical']:>10,.0f}")
    print(f"    Labour       : {c['labour']:>10,.0f}")
    print(f"    Permit       : {c['permit']:>10,.0f}")
    print(f"    Misc+Conting : {c['miscellaneous'] + c['contingency']:>10,.0f}")
    print(f"    {'─'*25}")
    print(f"    Before subsidy : {c['total_before_subsidy']:>10,.0f}")
    print(f"    MNRE subsidy   : {c['mnre_subsidy']:>10,.0f}")
    print(f"    State subsidy  : {c['state_subsidy']:>10,.0f}")
    print(f"    NET COST       : {c['net_cost']:>10,.0f}  (₹{c['cost_per_kw']:,.0f}/kW)")

    p = r["performance"]
    print(f"\n  PERFORMANCE")
    print(f"    Year 1       : {p['year1_kwh']:,.0f} kWh/yr  ({p['monthly_avg_kwh']:,.0f} kWh/mo avg)")
    print(f"    Covers       : {p['consumption_cover']:.0f}% of annual consumption")
    print(f"    PR / CF      : {p['performance_ratio']:.1%} / {p['capacity_factor']:.1%}")

    if r["warnings"]:
        print(f"\n  WARNINGS")
        for w in r["warnings"]:
            print(f"    • {w}")

    if r["recommendations"]:
        print(f"\n  RECOMMENDATIONS")
        for rec in r["recommendations"]:
            print(f"    • {rec}")

    print(f"\n  ℹ Financial analysis (payback/NPV/IRR) → run roi_calculator.py")

    with open(str(config.SYSTEM_SIZING_OUTPUT_JSON), "w") as fh:
        json.dump(r, fh, indent=2, default=str)
    print(f"  ✅ Exported → {config.SYSTEM_SIZING_OUTPUT_JSON}")


if __name__ == "__main__":
    run_demo()