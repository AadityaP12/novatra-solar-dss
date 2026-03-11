"""
technology_trend_analyzer.py
─────────────────────────────
Single-focus module: profile solar technologies from ALMM data
and forecast near-term efficiency and cost trends.

Outputs
  • Per-technology efficiency stats  (from real ALMM module records)
  • Per-technology cost/W profile    (from TECH_PROFILES reference data)
  • 12 / 24-month efficiency & cost forecasts

No tariff, no payback, no system sizing — those live in other modules.
"""

import json
import pandas as pd
import numpy as np
from datetime import datetime
from typing import Dict, List


# ──────────────────────────────────────────────────────────────
# REFERENCE DATA
# Technology improvement and cost-reduction rates
# Sources: MNRE ALMM reports, industry analyst data
# ──────────────────────────────────────────────────────────────

TECH_PROFILES: Dict[str, Dict] = {
    "Mono c-Si PERC": {
        "base_cost_per_w":   29,
        "efficiency_improvement_rate": 0.003,   # 0.3 % per year
        "cost_reduction_rate":         0.04,    # 4 % per year
        "maturity": "HIGH",
    },
    "Bifacial PERC Mono c-Si": {
        "base_cost_per_w":   30,
        "efficiency_improvement_rate": 0.006,
        "cost_reduction_rate":         0.05,
        "maturity": "HIGH",
    },
    "Bifacial TOPCon": {
        "base_cost_per_w":   32,
        "efficiency_improvement_rate": 0.010,
        "cost_reduction_rate":         0.04,
        "maturity": "MEDIUM",
    },
    "TOPCon (Monofacial)": {
        "base_cost_per_w":   32,
        "efficiency_improvement_rate": 0.010,
        "cost_reduction_rate":         0.04,
        "maturity": "MEDIUM",
    },
    "Mono c-Si": {
        "base_cost_per_w":   29,
        "efficiency_improvement_rate": 0.003,
        "cost_reduction_rate":         0.04,
        "maturity": "HIGH",
    },
    "HJT/HIT": {
        "base_cost_per_w":   38,
        "efficiency_improvement_rate": 0.015,   # fastest-improving
        "cost_reduction_rate":         0.03,
        "maturity": "LOW",
    },
    "Thin Film (CdTe)": {
        "base_cost_per_w":   27,
        "efficiency_improvement_rate": 0.004,
        "cost_reduction_rate":         0.03,
        "maturity": "MEDIUM",
    },
    "Other": {
        "base_cost_per_w":   30,
        "efficiency_improvement_rate": 0.004,
        "cost_reduction_rate":         0.03,
        "maturity": "MEDIUM",
    },
}

FORECAST_HORIZONS = [12, 24]   # months

# Minimum module count thresholds for data confidence tiers
# HIGH = broad market coverage, LOW = limited sample
CONFIDENCE_THRESHOLDS = {
    "HIGH":   500,   # 500+ modules → statistically reliable
    "MEDIUM": 100,   # 100–499 → usable but treat forecasts as directional
    "LOW":    0,     # below 100 → indicative only
}

CONFIDENCE_NOTES = {
    "HIGH":   "Reliable — large sample across many manufacturers and states.",
    "MEDIUM": "Usable — moderate sample, treat forecasts as directional.",
    "LOW":    "Indicative only — too few certified modules for reliable stats.",
}


# ──────────────────────────────────────────────────────────────
# DATA LOADER
# ──────────────────────────────────────────────────────────────

class ALMMLoader:
    """Loads ALMM module and summary CSVs, exposes clean dataframes."""

    def __init__(self, modules_path: str, summary_path: str):
        self.modules = self._load_modules(modules_path)
        self.summary = pd.read_csv(summary_path)

    def _load_modules(self, path: str) -> pd.DataFrame:
        df = pd.read_csv(path)
        df["efficiency_pct"] = pd.to_numeric(df["efficiency_pct"], errors="coerce")
        df.dropna(subset=["efficiency_pct", "technology"], inplace=True)
        return df

    def technologies(self) -> List[str]:
        return sorted(self.modules["technology"].unique().tolist())


# ──────────────────────────────────────────────────────────────
# TECHNOLOGY PROFILER
# ──────────────────────────────────────────────────────────────

class TechnologyProfiler:
    """
    Computes per-technology efficiency statistics directly from ALMM data.
    No synthetic generation — every number comes from a real certified module.
    """

    def __init__(self, loader: ALMMLoader):
        self._modules = loader.modules

    def efficiency_stats(self) -> pd.DataFrame:
        """Efficiency distribution per technology across all certified modules."""
        stats = (
            self._modules
            .groupby("technology")["efficiency_pct"]
            .agg(
                module_count="count",
                eff_min="min",
                eff_max="max",
                eff_mean="mean",
                eff_median="median",
                eff_p25=lambda x: x.quantile(0.25),
                eff_p75=lambda x: x.quantile(0.75),
            )
            .round(2)
            .reset_index()
        )
        coverage = (
            self._modules
            .groupby("technology")
            .agg(
                manufacturers=("manufacturer", "nunique"),
                states=("state",  "nunique"),
            )
            .reset_index()
        )
        df = stats.merge(coverage, on="technology")

        # Assign data confidence tier based on module count
        def _tier(n):
            if n >= CONFIDENCE_THRESHOLDS["HIGH"]:   return "HIGH"
            if n >= CONFIDENCE_THRESHOLDS["MEDIUM"]: return "MEDIUM"
            return "LOW"

        df["data_confidence"] = df["module_count"].apply(_tier)
        df["data_note"]       = df["data_confidence"].map(CONFIDENCE_NOTES)

        # ── Value score: efficiency delivered per rupee spent ─────────
        # Higher score = more efficiency per ₹1 of panel cost.
        # cost comes from TECH_PROFILES (estimated); efficiency from ALMM (real).
        # This is what a household user actually cares about — not raw efficiency alone.
        df["cost_per_w"] = df["technology"].map(
            {k: v["base_cost_per_w"] for k, v in TECH_PROFILES.items()}
        )
        df["value_score"] = (df["eff_mean"] / df["cost_per_w"]).round(4)
        # source tags for transparency
        df["value_score_eff_source"]  = "ALMM_data"
        df["value_score_cost_source"] = "estimated"

        # ── Rank within each confidence tier by value score ───────────
        # HIGH-confidence technologies always rank above LOW ones,
        # regardless of value score — bad data should never beat good data.
        # "Other" excluded — uncategorised catch-all, not a real technology.
        tier_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
        df["_tier_rank"] = df["data_confidence"].map(tier_order)
        df = df.sort_values(["_tier_rank", "value_score"], ascending=[True, False])

        df["recommended"]        = False
        df["recommendation_note"] = ""
        for tier in ["HIGH", "MEDIUM", "LOW"]:
            tier_rows = df[
                (df["data_confidence"] == tier) &
                (df["technology"] != "Other")
            ]
            if len(tier_rows) == 0:
                continue
            top_idx = tier_rows.index[0]
            df.loc[top_idx, "recommended"] = True
            top = df.loc[top_idx]
            df.loc[top_idx, "recommendation_note"] = (
                f"Best value in {tier} confidence tier: "
                f"{top['eff_mean']}% efficiency at ₹{top['cost_per_w']}/W "
                f"(score {top['value_score']})"
            )

        # Don't recommend anything in LOW tier — too little data to trust
        df.loc[df["data_confidence"] == "LOW", "recommended"] = False
        df.loc[df["data_confidence"] == "LOW", "recommendation_note"] = (
            "Not recommended — insufficient certified module data."
        )

        df = df.drop(columns=["_tier_rank"]).reset_index(drop=True)
        return df

    def manufacturer_breakdown(self, technology: str = None) -> pd.DataFrame:
        """Top manufacturers by model count and average efficiency."""
        df = self._modules if technology is None else \
             self._modules[self._modules["technology"] == technology]
        return (
            df.groupby(["manufacturer", "technology"])
            .agg(
                models=("model_number", "count"),
                avg_efficiency=("efficiency_pct", "mean"),
                min_efficiency=("efficiency_pct", "min"),
                max_efficiency=("efficiency_pct", "max"),
            )
            .round(2)
            .sort_values("models", ascending=False)
            .reset_index()
        )


# ──────────────────────────────────────────────────────────────
# TREND FORECASTER
# ──────────────────────────────────────────────────────────────

class TrendForecaster:
    """
    Forecasts efficiency and cost per Watt for each technology.

    Efficiency baseline  → derived from real ALMM mean efficiency
    Cost baseline        → from TECH_PROFILES reference data
    Forecast method      → compound annual rates (no ML; data too sparse for it)
    """

    def __init__(self, profiler: TechnologyProfiler):
        self._stats = profiler.efficiency_stats().set_index("technology")

    def _profile(self, technology: str) -> dict:
        return TECH_PROFILES.get(technology, TECH_PROFILES["Other"])

    def _current_efficiency(self, technology: str) -> float:
        if technology in self._stats.index:
            return float(self._stats.loc[technology, "eff_mean"])
        return 19.5

    def forecast_efficiency(self, technology: str, months: int) -> Dict:
        p        = self._profile(technology)
        base     = self._current_efficiency(technology)
        years    = months / 12.0
        future   = base * (1 + p["efficiency_improvement_rate"] * years)
        change   = (future - base) / base * 100
        margin   = 0.02 if p["maturity"] == "HIGH" else 0.05

        return {
            "current_pct":             round(base,   2),
            "forecast_pct":            round(future, 2),
            "change_pct":              round(change, 2),
            "lower_bound":             round(future * (1 - margin), 2),
            "upper_bound":             round(future * (1 + margin), 2),
            "maturity":                p["maturity"],
            "horizon_months":          months,
            # ── source tags ──────────────────────────────────────────
            "current_pct_source":      "ALMM_data",       # from real certified modules
            "forecast_pct_source":     "estimated",       # compound rate applied to ALMM baseline
            "improvement_rate_source": "estimated",       # industry analyst benchmarks
        }

    def forecast_cost(self, technology: str, months: int) -> Dict:
        p        = self._profile(technology)
        base     = float(p["base_cost_per_w"])
        years    = months / 12.0
        future   = base * ((1 - p["cost_reduction_rate"]) ** years)
        change   = (future - base) / base * 100

        return {
            "current_inr_per_w":          round(base,   2),
            "forecast_inr_per_w":         round(future, 2),
            "change_pct":                 round(change, 2),
            "lower_bound":                round(future * 0.92, 2),
            "upper_bound":                round(future * 1.08, 2),
            "horizon_months":             months,
            # ── source tags ──────────────────────────────────────────
            "current_inr_per_w_source":   "estimated",    # ALMM has no pricing data
            "forecast_inr_per_w_source":  "estimated",    # compound rate on estimated baseline
            "cost_reduction_rate_source": "estimated",    # industry analyst benchmarks
        }

    def forecast_all(self, technologies: List[str]) -> Dict:
        """Full forecast matrix — all technologies × all horizons."""
        results = {}
        for tech in technologies:
            results[tech] = {
                f"{m}m": {
                    "efficiency": self.forecast_efficiency(tech, m),
                    "cost":       self.forecast_cost(tech, m),
                }
                for m in FORECAST_HORIZONS
            }
        return results


# ──────────────────────────────────────────────────────────────
# REPORTER
# ──────────────────────────────────────────────────────────────

class TrendReport:
    """Formats and prints the analysis. Also serialises to JSON."""

    def __init__(self, profiler: TechnologyProfiler, forecaster: TrendForecaster,
                 loader: ALMMLoader):
        self._profiler   = profiler
        self._forecaster = forecaster
        self._loader     = loader

    def print_efficiency_stats(self):
        print("\n" + "=" * 72)
        print("ALMM — EFFICIENCY PROFILE BY TECHNOLOGY  (certified modules)")
        print("Source: MNRE ALMM — all efficiency numbers are real certified data")
        print("Value score = efficiency % ÷ cost per W  (higher = better value)")
        print("=" * 72)
        df = self._profiler.efficiency_stats()

        for _, row in df.iterrows():
            flag = "  ★ RECOMMENDED" if row["recommended"] else ""
            print(
                f"\n  {row['technology']}{flag}"
                f"\n    Modules      : {int(row['module_count'])}  |  "
                f"Manufacturers: {int(row['manufacturers'])}  |  "
                f"States: {int(row['states'])}"
                f"\n    Efficiency   : {row['eff_min']}% – {row['eff_max']}%  "
                f"(mean {row['eff_mean']}%,  median {row['eff_median']}%)"
                f"  [ALMM data]"
                f"\n    Cost/W       : ₹{row['cost_per_w']}  [estimated]"
                f"\n    Value score  : {row['value_score']}  "
                f"(eff ÷ cost — {row['value_score_eff_source']} ÷ {row['value_score_cost_source']})"
                f"\n    Confidence   : {row['data_confidence']}  — {row['data_note']}"
            )
            if row["recommendation_note"]:
                print(f"    Note         : {row['recommendation_note']}")

    def print_manufacturer_breakdown(self, technology: str = None):
        label = technology or "ALL TECHNOLOGIES"
        print(f"\n{'─' * 72}")
        print(f"MANUFACTURER BREAKDOWN — {label}")
        print(f"{'─' * 72}")
        df = self._profiler.manufacturer_breakdown(technology)
        print(df.head(15).to_string(index=False))

    def print_forecasts(self):
        print("\n" + "=" * 72)
        print("TECHNOLOGY TREND FORECASTS")
        print("  [ALMM data] = from real certified modules")
        print("  [estimated] = industry benchmark rates applied to ALMM baseline")
        print("=" * 72)
        df         = self._profiler.efficiency_stats().set_index("technology")
        forecasts  = self._forecaster.forecast_all(self._loader.technologies())

        for tech, horizons in forecasts.items():
            conf = df.loc[tech, "data_confidence"] if tech in df.index else "UNKNOWN"
            is_recommended = bool(df.loc[tech, "recommended"]) if tech in df.index else False
            flag = "  ★ RECOMMENDED" if is_recommended else ""
            print(f"\n  {tech}  [{conf} confidence]{flag}")
            for label, data in horizons.items():
                ef = data["efficiency"]
                cf = data["cost"]
                print(
                    f"    {label:>4}  |  "
                    f"Efficiency [ALMM data]: {ef['current_pct']}% → "
                    f"[estimated]: {ef['forecast_pct']}%  ({ef['change_pct']:+.2f}%)  "
                    f"range [{ef['lower_bound']}–{ef['upper_bound']}]"
                    f"\n          |  "
                    f"Cost       [estimated]: ₹{cf['current_inr_per_w']} → "
                    f"[estimated]: ₹{cf['forecast_inr_per_w']}/W  ({cf['change_pct']:+.1f}%)"
                )

    def to_dict(self) -> Dict:
        techs     = self._loader.technologies()
        eff_stats = self._profiler.efficiency_stats()
        mfr       = self._profiler.manufacturer_breakdown()
        forecasts = self._forecaster.forecast_all(techs)

        return {
            "metadata": {
                "generated_at":   datetime.now().isoformat(),
                "module":         "technology_trend_analyzer",
                "version":        "3.0",
                "data_source":    "MNRE ALMM",
                "total_modules":  int(len(self._loader.modules)),
                "technologies":   techs,
            },
            "efficiency_stats":       eff_stats.to_dict(orient="records"),
            "manufacturer_breakdown": mfr.to_dict(orient="records"),
            "forecasts":              forecasts,
        }

    def export_json(self, path: str):
        data = self.to_dict()
        with open(path, "w") as f:
            json.dump(data, f, indent=2, default=str)
        print(f"\n  ✅ Exported → {path}  ({len(data['efficiency_stats'])} technologies)")


# ──────────────────────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────────────────────

def run(
    modules_path: str = "C:/FOAI_novatra/data/almm_modules_clean.csv",
    summary_path: str = "C:/FOAI_novatra/data/almm_summary_clean.csv",
    export_path:  str = "C:/FOAI_novatra/data/technology_trends.json",
) -> Dict:
    """
    Default paths match config.py. Override by passing arguments directly,
    or call via: python engines/tech_trend_analysis.py (uses config.py).
    """

    loader     = ALMMLoader(modules_path, summary_path)
    profiler   = TechnologyProfiler(loader)
    forecaster = TrendForecaster(profiler)
    report     = TrendReport(profiler, forecaster, loader)

    report.print_efficiency_stats()
    report.print_manufacturer_breakdown()
    report.print_forecasts()
    report.export_json(export_path)

    return report.to_dict()


if __name__ == "__main__":
    import config
    run(
        modules_path=str(config.ALMM_MODULES_CSV),
        summary_path=str(config.ALMM_SUMMARY_CSV),
        export_path=str(config.TECHNOLOGY_TRENDS_JSON),
    )