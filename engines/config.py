"""
config.py
─────────
Central configuration for the Novatra Solar DSS.

All file paths and shared constants live here.
Every module imports from this file — nothing is hardcoded elsewhere.

To run on a different machine: change ROOT only.
"""

from pathlib import Path

# ── Root ───────────────────────────────────────────────────────
ROOT = Path("C:/FOAI_novatra")

# ── Directories ────────────────────────────────────────────────
DATA_DIR   = ROOT / "data"
MODEL_DIR  = ROOT / "models"
ENGINE_DIR = ROOT / "engines"

# ── Input data files ───────────────────────────────────────────
TARIFF_CLEANED_CSV  = DATA_DIR / "tariff_data_cleaned_1_.csv"
ACTUALS_2023_CSV    = DATA_DIR / "2023_data.csv"
ACTUALS_2024_CSV    = DATA_DIR / "2024_data.csv"
ACTUALS_2025_CSV    = DATA_DIR / "2025_data.csv"
ALMM_MODULES_CSV    = DATA_DIR / "almm_modules_clean.csv"
ALMM_SUMMARY_CSV    = DATA_DIR / "almm_summary_clean.csv"

# ── Model files ────────────────────────────────────────────────
HIKE_CLASSIFIER_PKL = MODEL_DIR / "hike_classifier.pkl"
MAGNITUDE_MODEL_PKL = MODEL_DIR / "magnitude_model.pkl"

# ── Output / intermediate files ────────────────────────────────
TECHNOLOGY_TRENDS_JSON    = DATA_DIR / "technology_trends.json"
FORECAST_WIDE_CSV         = DATA_DIR / "forecast_multiyear_wide.csv"
FORECAST_LONG_CSV         = DATA_DIR / "forecast_multiyear_long.csv"
CLUSTER_CAGR_JSON         = DATA_DIR / "cluster_cagr_rates.json"
SYSTEM_SIZING_OUTPUT_JSON = DATA_DIR / "system_sizing_output.json"
ROI_OUTPUT_JSON           = DATA_DIR / "roi_output.json"

# ── Shared constants ───────────────────────────────────────────
BASE_YEAR        = 2025   # last known actual tariff year
FORECAST_YEARS   = 15     # ML model horizon
ANALYSIS_YEARS   = 25     # full panel lifetime for ROI

DSS_OUTPUT_JSON = DATA_DIR / "dss_output.json"