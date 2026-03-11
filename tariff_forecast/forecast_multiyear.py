"""
forecast_multiyear.py
=====================
Generates a 15-year tariff forecast (2026-2040) for every Indian state
using three scenarios: Pessimistic, Base, and Optimistic.

How it works:
  Year 1 (2026) : Two-stage ML pipeline prediction (Stage 1 + Stage 2)
  Year 2+ (2027-2040) : CAGR compounded from the 2026 ML prediction
                         using cluster-specific scenario rates

Scenario CAGR rates are derived from 2012-2025 historical data per cluster:
  Cluster A (high growth): pessimistic=3.0%  base=7.5%  optimistic=11.0%
  Cluster B (moderate)   : pessimistic=2.5%  base=5.0%  optimistic=7.5%
  Cluster C (steady)     : pessimistic=1.5%  base=3.0%  optimistic=5.5%
  Cluster D (frozen)     : pessimistic=0.5%  base=1.5%  optimistic=3.5%

Output files:
  forecast_multiyear_wide.csv  — one row per state, one col per year/scenario
  forecast_multiyear_long.csv  — one row per (state, year, scenario) — DSS-friendly

Run AFTER train_model.py AND train_magnitude_model.py:
    python ml_models/forecast_multiyear.py

Requires:
    C:/FOAI_novatra/models/hike_classifier.pkl
    C:/FOAI_novatra/models/magnitude_model.pkl
    C:/FOAI_novatra/data/tariff_data_cleaned_1_.csv
    C:/FOAI_novatra/data/2023_data.csv
    C:/FOAI_novatra/data/2024_data.csv
    C:/FOAI_novatra/data/2025_data.csv
"""

import pandas as pd
import numpy as np
import pickle
import warnings
warnings.filterwarnings('ignore')

# ── Paths ──────────────────────────────────────────────────────────────────────
DATA_DIR  = 'C:/FOAI_novatra/data'
MODEL_DIR = 'C:/FOAI_novatra/models'

# ── Config ─────────────────────────────────────────────────────────────────────
BASE_YEAR        = 2025          # last known actual tariff year
FORECAST_YEARS   = 15            # how many years ahead to forecast
S2_CONFIDENCE_THR = 0.45         # Stage 2 runs if prob > this OR hard rule fired

# Scenario CAGR rates per cluster (grounded in 2012-2025 historical data)
# Pessimistic = roughly p25 of cluster CAGR distribution
# Base        = roughly median
# Optimistic  = roughly p75 + upside buffer
SCENARIO_CAGR = {
    'A': {'pessimistic': 3.0, 'base': 7.5, 'optimistic': 11.0},
    'B': {'pessimistic': 2.5, 'base': 5.0, 'optimistic':  7.5},
    'C': {'pessimistic': 1.5, 'base': 3.0, 'optimistic':  5.5},
    'D': {'pessimistic': 0.5, 'base': 1.5, 'optimistic':  3.5},
}

ACTUALS_FILES = {
    2023: f'{DATA_DIR}/2023_data.csv',
    2024: f'{DATA_DIR}/2024_data.csv',
    2025: f'{DATA_DIR}/2025_data.csv',
}

# ── Load models ────────────────────────────────────────────────────────────────
print("=" * 60)
print("LOADING MODELS")
print("=" * 60)

with open(f'{MODEL_DIR}/hike_classifier.pkl', 'rb') as f:
    s1 = pickle.load(f)

with open(f'{MODEL_DIR}/magnitude_model.pkl', 'rb') as f:
    s2 = pickle.load(f)

classifier      = s1['model']
mag_model       = s2['model']
FEATURES        = s1['features']
THRESHOLD       = s1['threshold']
YSLH_THR        = s1['yslh_threshold']
CLUSTER_MAP     = s1['cluster_map']
CLUSTER_ORDINAL = s1['cluster_ordinal']
STATE_CODES     = s1['state_code_map']

print(f"Stage 1 : RandomForest  (threshold={THRESHOLD}, yslh_rule>={YSLH_THR})")
print(f"Stage 2 : {s2['model_type']}  (confidence thr={S2_CONFIDENCE_THR})")
print(f"Forecast horizon : {BASE_YEAR} → {BASE_YEAR + FORECAST_YEARS}  ({FORECAST_YEARS} years)")

# ── Helper: build feature rows ─────────────────────────────────────────────────
def build_feature_rows(history_df, predict_year):
    df = history_df.copy()
    df = df.sort_values(['state', 'report_year']).reset_index(drop=True)

    df['lag_1']      = df.groupby('state')['tariff_paise_per_kwh'].shift(1)
    df['yoy_change'] = df.groupby('state')['tariff_paise_per_kwh'].diff()

    def yslh(group):
        result, count = [], 0
        for i, row in group.iterrows():
            if pd.isna(row['yoy_change']):
                result.append(np.nan)
            elif row['yoy_change'] > 0:
                result.append(0); count = 0
            else:
                count += 1; result.append(count)
        return pd.Series(result, index=group.index)

    df['years_since_last_hike'] = (
        df.groupby('state', group_keys=False).apply(yslh)
    )
    df['state_cluster']   = df['state'].map(CLUSTER_MAP)
    df['cluster_encoded'] = df['state_cluster'].map(CLUSTER_ORDINAL)

    code_map = dict(STATE_CODES)
    max_code = max(code_map.values())
    for s in df['state'].unique():
        if s not in code_map:
            max_code += 1
            code_map[s] = max_code
    df['state_encoded'] = df['state'].map(code_map)

    return df[df['report_year'] == predict_year].dropna(
        subset=['lag_1', 'years_since_last_hike'])

# ── Build full history ─────────────────────────────────────────────────────────
cleaned = pd.read_csv(f'{DATA_DIR}/tariff_data_cleaned_1_.csv')
cleaned = cleaned[cleaned['report_year'] >= 2012]

dnh = cleaned[cleaned['state'] == 'Dadra & Nagar Haveli'].copy()
dd  = cleaned[cleaned['state'] == 'Daman & Diu'].copy()
merged_proxy = dnh.copy()
merged_proxy['state'] = 'Dadra & Nagar Haveli and Daman & Diu'
merged_proxy['tariff_paise_per_kwh'] = (
    (dnh['tariff_paise_per_kwh'].values + dd['tariff_paise_per_kwh'].values) / 2
).round(0)
ladakh_proxy = cleaned[cleaned['state'] == 'Jammu & Kashmir'].copy()
ladakh_proxy['state'] = 'Ladakh'
cleaned_trimmed = cleaned[~cleaned['state'].isin(
    ['Dadra & Nagar Haveli', 'Daman & Diu'])].copy()
history = pd.concat([cleaned_trimmed, ladakh_proxy, merged_proxy], ignore_index=True)

for yr in sorted(ACTUALS_FILES.keys()):
    if yr <= BASE_YEAR:
        actuals = pd.read_csv(ACTUALS_FILES[yr])
        history = pd.concat([history, actuals], ignore_index=True)
        print(f"Appended {yr} actuals ({len(actuals)} rows)")

# ── Step 1: ML prediction for Year 1 (2026) ───────────────────────────────────
print("\n" + "=" * 60)
print(f"STEP 1: ML PIPELINE FORECAST FOR {BASE_YEAR + 1}")
print("=" * 60)

rows      = build_feature_rows(history, BASE_YEAR)
X         = rows[FEATURES]
yslh_vals = rows['years_since_last_hike'].values

s1_probs  = classifier.predict_proba(X)[:, 1]
hard_rule = (yslh_vals >= YSLH_THR).astype(int)
s1_pred   = np.maximum((s1_probs >= THRESHOLD).astype(int), hard_rule)

current_tariff = rows['tariff_paise_per_kwh'].values.copy().astype(float)
s2_pred        = current_tariff.copy()

send_to_s2 = ((s1_probs >= S2_CONFIDENCE_THR) | (hard_rule == 1)) & (s1_pred == 1)
if send_to_s2.sum() > 0:
    X_hike = rows.loc[rows.index[send_to_s2], FEATURES]
    s2_pred[send_to_s2] = mag_model.predict(X_hike)

# Never predict lower than current
s2_pred = np.maximum(s2_pred, current_tariff)

# Build base state table
state_df = rows[['state', 'state_cluster']].copy().reset_index(drop=True)
state_df[f'{BASE_YEAR}_actual_paise']    = current_tariff.round(0).astype(int)
state_df[f'{BASE_YEAR + 1}_ml_paise']   = s2_pred.round(0).astype(int)
state_df['hike_probability']            = s1_probs.round(3)
state_df['hike_predicted']              = s1_pred
state_df['hard_rule_fired']             = hard_rule

print(f"  States predicted to hike in {BASE_YEAR+1}: {s1_pred.sum()}")
print(f"  Stage 2 ran for              : {send_to_s2.sum()} states")

# ── Step 2: CAGR compound for years 2027-2040 ─────────────────────────────────
print("\n" + "=" * 60)
print(f"STEP 2: CAGR SCENARIOS FOR {BASE_YEAR + 2} TO {BASE_YEAR + FORECAST_YEARS}")
print("=" * 60)

forecast_years = list(range(BASE_YEAR + 1, BASE_YEAR + FORECAST_YEARS + 1))
scenarios      = ['pessimistic', 'base', 'optimistic']

# Build wide results table
results = state_df.copy()

for scenario in scenarios:
    for i, yr in enumerate(forecast_years):
        col = f'{yr}_{scenario}_paise'
        if i == 0:
            # Year 1: use ML prediction as starting point for all scenarios
            results[col] = results[f'{BASE_YEAR + 1}_ml_paise']
        else:
            prev_col = f'{forecast_years[i-1]}_{scenario}_paise'
            # Compound from previous year using cluster CAGR
            growth = results['state_cluster'].map(
                lambda c: SCENARIO_CAGR.get(c, SCENARIO_CAGR['C'])[scenario] / 100
            )
            results[col] = (results[prev_col] * (1 + growth)).round(0).astype(int)

# Also add rupees columns for convenience
for scenario in scenarios:
    for yr in forecast_years:
        p_col = f'{yr}_{scenario}_paise'
        r_col = f'{yr}_{scenario}_rs_kwh'
        results[r_col] = (results[p_col] / 100).round(2)

print(f"  Scenarios : {scenarios}")
print(f"  Years     : {forecast_years[0]} – {forecast_years[-1]}")

# ── Print summary table ────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("FORECAST SUMMARY (Base scenario, paise/kWh)")
print("=" * 60)

# Show key years: 2025 actual, 2026, 2028, 2030, 2035, 2040
key_years   = [BASE_YEAR] + [y for y in [2026, 2028, 2030, 2035, 2040] if y in forecast_years]
base_cols   = [f'{BASE_YEAR}_actual_paise'] + [f'{y}_base_paise' for y in key_years[1:]]
display_df  = results[['state', 'state_cluster'] + base_cols].copy()
display_df.columns = ['State', 'Cluster', f'{BASE_YEAR}(actual)'] + [str(y) for y in key_years[1:]]
print(display_df.sort_values('Cluster').to_string(index=False))

# ── Print scenario comparison for selected states ─────────────────────────────
print("\n" + "=" * 60)
print("SCENARIO COMPARISON FOR KEY STATES (paise/kWh)")
print("=" * 60)

highlight_states = ['Maharashtra', 'Bihar', 'Gujarat', 'Delhi', 'Karnataka',
                    'Uttar Pradesh', 'Kerala', 'Rajasthan']

for state in highlight_states:
    row = results[results['state'] == state]
    if len(row) == 0:
        continue
    row = row.iloc[0]
    cluster = row['state_cluster']
    actual  = int(row[f'{BASE_YEAR}_actual_paise'])

    print(f"\n  {state} (Cluster {cluster}) — {BASE_YEAR} actual: {actual} p/kWh")
    print(f"  {'Year':<8} {'Pessimistic':>14} {'Base':>10} {'Optimistic':>12}  (p/kWh)")
    print(f"  {'-'*50}")
    for yr in [BASE_YEAR+1, BASE_YEAR+3, BASE_YEAR+5, BASE_YEAR+10, BASE_YEAR+15]:
        if yr not in forecast_years:
            continue
        p = int(row[f'{yr}_pessimistic_paise'])
        b = int(row[f'{yr}_base_paise'])
        o = int(row[f'{yr}_optimistic_paise'])
        print(f"  {yr:<8} {p:>14} {b:>10} {o:>12}")

# ── CAGR rates reminder ────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("SCENARIO CAGR RATES USED (per cluster)")
print("=" * 60)
print(f"  {'Cluster':<10} {'Pessimistic':>14} {'Base':>10} {'Optimistic':>12}")
print(f"  {'-'*50}")
for cluster in ['A', 'B', 'C', 'D']:
    rates = SCENARIO_CAGR[cluster]
    print(f"  {cluster:<10} {rates['pessimistic']:>13.1f}% {rates['base']:>9.1f}% {rates['optimistic']:>11.1f}%")
print("\n  Rates derived from 2012-2025 per-cluster CAGR distribution.")
print("  A=high growth, B=moderate, C=steady, D=frozen/slow.")

# ── Build long format for DSS ──────────────────────────────────────────────────
long_rows = []
for _, row in results.iterrows():
    actual_2025 = row[f'{BASE_YEAR}_actual_paise']
    for yr in forecast_years:
        for scenario in scenarios:
            long_rows.append({
                'state':              row['state'],
                'state_cluster':      row['state_cluster'],
                'forecast_year':      yr,
                'scenario':           scenario,
                'tariff_paise':       int(row[f'{yr}_{scenario}_paise']),
                'tariff_rs_kwh':      round(row[f'{yr}_{scenario}_rs_kwh'], 2),
                'base_year_paise':    int(actual_2025),
                'cumulative_change_pct': round(
                    (row[f'{yr}_{scenario}_paise'] / actual_2025 - 1) * 100, 1
                ),
            })

long_df = pd.DataFrame(long_rows)

# ── Save outputs ───────────────────────────────────────────────────────────────
wide_path = f'{DATA_DIR}/forecast_multiyear_wide.csv'
long_path = f'{DATA_DIR}/forecast_multiyear_long.csv'

# Wide: drop the rupee columns to keep it clean, keep paise only
paise_cols = ['state', 'state_cluster',
              f'{BASE_YEAR}_actual_paise', f'{BASE_YEAR+1}_ml_paise',
              'hike_probability', 'hike_predicted', 'hard_rule_fired']
for scenario in scenarios:
    for yr in forecast_years:
        paise_cols.append(f'{yr}_{scenario}_paise')

results[paise_cols].to_csv(wide_path, index=False)
long_df.to_csv(long_path, index=False)

# ── Export SCENARIO_CAGR for downstream modules (roi_calculator.py) ───────────
# roi_calculator.py needs the CAGR rates to extend the tariff forecast from
# year 15 to year 25. It reads this file rather than hardcoding the rates.
import json

cagr_path = f'{DATA_DIR}/cluster_cagr_rates.json'
cagr_export = {
    "description": "Scenario CAGR rates per state cluster. Used by roi_calculator.py to extend tariff forecast from year 15 to year 25.",
    "clusters": SCENARIO_CAGR,
    "units": "percent per year (divide by 100 before compounding)",
}
with open(cagr_path, 'w') as f:
    json.dump(cagr_export, f, indent=2)

print(f"\n✓ Wide format saved : {wide_path}  ({len(results)} states × {len(forecast_years)*3} scenario-year cols)")
print(f"✓ Long format saved : {long_path}  ({len(long_df)} rows — {len(results)} states × {len(forecast_years)} years × 3 scenarios)")
print(f"✓ CAGR rates saved  : {cagr_path}")
print("\nDone.")