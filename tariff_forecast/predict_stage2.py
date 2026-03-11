"""
predict_stage2.py
=================
Runs the full two-stage pipeline to forecast 2026 tariffs for every state.

Stage 1 : Will this state hike in 2026? (hike classifier)
Stage 2 : If yes, what will the new tariff be? (magnitude model)

Output  : A table + CSV with predicted 2026 tariff, confidence band,
          and DSS-ready columns for the solar payback calculator.

Run AFTER train_model.py AND train_magnitude_model.py:
    python ml_models/predict_stage2.py

Edit PREDICT_FROM_YEAR to change the forecast horizon.
PREDICT_FROM_YEAR = 2025  →  forecasts 2026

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
# Change this to forecast a different year
PREDICT_FROM_YEAR = 2025   # uses 2025 tariffs as input → predicts 2026

# Actuals files to build up history
ACTUALS_FILES = {
    2023: f'{DATA_DIR}/2023_data.csv',
    2024: f'{DATA_DIR}/2024_data.csv',
    2025: f'{DATA_DIR}/2025_data.csv',
}

# Stage 2 confidence threshold:
# Only run Stage 2 if hike_probability > this OR hard rule fired.
# Below this, we carry forward current tariff (too uncertain to predict magnitude).
S2_CONFIDENCE_THR = 0.45

# Uncertainty bands: based on observed MAE in test years
# Cluster A/B: higher volatility states → wider band
# Cluster C/D: lower volatility states → narrower band
BAND_CONFIG = {
    'A': {'low_pct': 0.04, 'high_pct': 0.18},   # ±4% to +18% range
    'B': {'low_pct': 0.03, 'high_pct': 0.15},
    'C': {'low_pct': 0.02, 'high_pct': 0.10},
    'D': {'low_pct': 0.01, 'high_pct': 0.08},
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

print(f"Stage 1 : RandomForest hike classifier  (threshold={THRESHOLD}, yslh_rule>={YSLH_THR})")
print(f"Stage 2 : {s2['model_type']} magnitude model  (S2 confidence thr={S2_CONFIDENCE_THR})")
print(f"Forecast: {PREDICT_FROM_YEAR} → {PREDICT_FROM_YEAR + 1}")

# ── Helper: build feature rows from history ────────────────────────────────────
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

# Entity proxies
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
    if yr <= PREDICT_FROM_YEAR:
        actuals = pd.read_csv(ACTUALS_FILES[yr])
        history = pd.concat([history, actuals], ignore_index=True)
        print(f"Appended {yr} actuals ({len(actuals)} rows)")

# ── Build input rows ───────────────────────────────────────────────────────────
rows = build_feature_rows(history, PREDICT_FROM_YEAR)
X    = rows[FEATURES]
yslh_vals = rows['years_since_last_hike'].values

# ── Stage 1: hike or no hike ───────────────────────────────────────────────────
s1_probs  = classifier.predict_proba(X)[:, 1]
hard_rule = (yslh_vals >= YSLH_THR).astype(int)
s1_pred   = np.maximum((s1_probs >= THRESHOLD).astype(int), hard_rule)

# ── Stage 2: predicted tariff magnitude ───────────────────────────────────────
# Default: carry forward current tariff (no change)
current_tariff = rows['tariff_paise_per_kwh'].values.copy().astype(float)
s2_pred = current_tariff.copy()

# Only run Stage 2 for confident hike predictions
send_to_s2 = ((s1_probs >= S2_CONFIDENCE_THR) | (hard_rule == 1)) & (s1_pred == 1)

if send_to_s2.sum() > 0:
    X_hike = rows.loc[rows.index[send_to_s2], FEATURES]
    s2_pred[send_to_s2] = mag_model.predict(X_hike)

# Ensure predicted tariff is never lower than current (model predicts hike, not cut)
s2_pred = np.maximum(s2_pred, current_tariff)

# ── Build uncertainty bands ────────────────────────────────────────────────────
# For hike states: band = [predicted * (1 - low_pct), predicted * (1 + high_pct)]
# For no-hike states: band = [current * 0.98, current * 1.05] (slight chance of small hike)
# For hard-rule states: wider band (more uncertain)

clusters = rows['state_cluster'].values
low_bounds  = np.zeros(len(rows))
high_bounds = np.zeros(len(rows))

for i in range(len(rows)):
    cluster = clusters[i] if isinstance(clusters[i], str) else 'C'
    cfg = BAND_CONFIG.get(cluster, BAND_CONFIG['C'])
    pred = s2_pred[i]
    curr = current_tariff[i]

    if s1_pred[i] == 1:
        # Hike predicted
        if hard_rule[i] == 1 and s1_probs[i] < THRESHOLD:
            # Hard rule only (model was uncertain) → wider band
            low_bounds[i]  = round(curr * 1.00)           # at minimum, stays flat
            high_bounds[i] = round(curr * (1 + cfg['high_pct'] * 1.5))
        elif send_to_s2[i]:
            # High confidence, Stage 2 ran
            low_bounds[i]  = round(pred * (1 - cfg['low_pct']))
            high_bounds[i] = round(pred * (1 + cfg['high_pct']))
        else:
            # Stage 1 predicted hike but Stage 2 didn't run (borderline)
            low_bounds[i]  = round(curr * 1.00)
            high_bounds[i] = round(curr * (1 + cfg['high_pct']))
    else:
        # No hike predicted
        low_bounds[i]  = round(curr * 0.97)
        high_bounds[i] = round(curr * 1.04)

# ── Confidence label ───────────────────────────────────────────────────────────
def confidence_label(prob, hard, sent, cluster):
    if hard == 1 and prob < 0.4:
        return 'Low (long freeze — hike overdue but uncertain when)'
    elif prob >= 0.65 and sent:
        return 'High'
    elif prob >= 0.50 or (hard == 1):
        return 'Medium'
    else:
        return 'Low'

confidence = [
    confidence_label(s1_probs[i], hard_rule[i], send_to_s2[i], clusters[i])
    for i in range(len(rows))
]

# ── Hike reason ────────────────────────────────────────────────────────────────
def hike_reason(prob, hard, yslh, pred, curr):
    if pred == 0:
        return 'No hike expected'
    if hard == 1 and prob < THRESHOLD:
        return f'Hard rule: frozen {int(yslh)} year(s) — hike overdue'
    if prob >= 0.65:
        return 'Model: high hike probability'
    return 'Model: moderate hike probability'

reasons = [
    hike_reason(s1_probs[i], hard_rule[i], yslh_vals[i], s1_pred[i], current_tariff[i])
    for i in range(len(rows))
]

# ── Assemble results table ─────────────────────────────────────────────────────
results = rows[['state', 'state_cluster', 'tariff_paise_per_kwh',
                'years_since_last_hike']].copy().reset_index(drop=True)

results.rename(columns={'tariff_paise_per_kwh': f'tariff_{PREDICT_FROM_YEAR}_paise'}, inplace=True)

results[f'predicted_{PREDICT_FROM_YEAR+1}_paise'] = s2_pred.round(0).astype(int)
results['low_estimate_paise']                      = low_bounds.astype(int)
results['high_estimate_paise']                     = high_bounds.astype(int)
results['hike_predicted']                          = s1_pred
results['hike_probability']                        = s1_probs.round(3)
results['hard_rule_fired']                         = hard_rule
results['sent_to_stage2']                          = send_to_s2.astype(int)
results['confidence']                              = confidence
results['reason']                                  = reasons

# DSS-friendly columns: tariff in rupees/kWh as well
results[f'tariff_{PREDICT_FROM_YEAR}_rs_kwh']       = (results[f'tariff_{PREDICT_FROM_YEAR}_paise'] / 100).round(2)
results[f'predicted_{PREDICT_FROM_YEAR+1}_rs_kwh']  = (results[f'predicted_{PREDICT_FROM_YEAR+1}_paise'] / 100).round(2)
results['low_estimate_rs_kwh']                       = (results['low_estimate_paise'] / 100).round(2)
results['high_estimate_rs_kwh']                      = (results['high_estimate_paise'] / 100).round(2)

results = results.sort_values('hike_probability', ascending=False).reset_index(drop=True)

# ── Print results ──────────────────────────────────────────────────────────────
PRED_COL = f'predicted_{PREDICT_FROM_YEAR+1}_paise'
CURR_COL = f'tariff_{PREDICT_FROM_YEAR}_paise'

print("\n" + "=" * 60)
print(f"FULL PIPELINE FORECAST: {PREDICT_FROM_YEAR} → {PREDICT_FROM_YEAR + 1}")
print("=" * 60)

display = results[[
    'state', 'state_cluster',
    CURR_COL, PRED_COL,
    'low_estimate_paise', 'high_estimate_paise',
    'hike_probability', 'confidence', 'reason'
]].copy()

print(display.to_string(index=False))

# ── Summary ────────────────────────────────────────────────────────────────────
n_hike    = int(results['hike_predicted'].sum())
n_no_hike = len(results) - n_hike
n_hard    = int(results['hard_rule_fired'].sum())
n_s2      = int(results['sent_to_stage2'].sum())

print("\n" + "=" * 60)
print("SUMMARY")
print("=" * 60)
print(f"  States predicted to hike       : {n_hike}")
print(f"  States predicted no hike       : {n_no_hike}")
print(f"  Triggered by hard rule (freeze): {n_hard}")
print(f"  Stage 2 ran (magnitude model)  : {n_s2}")

print("\n--- Hike states (sorted by predicted change) ---")
hike_only = results[results['hike_predicted'] == 1].copy()
hike_only['predicted_change'] = hike_only[PRED_COL] - hike_only[CURR_COL]
hike_only['predicted_change_pct'] = (hike_only['predicted_change'] / hike_only[CURR_COL] * 100).round(1)

print(hike_only[[
    'state', CURR_COL, PRED_COL,
    'predicted_change', 'predicted_change_pct',
    'low_estimate_paise', 'high_estimate_paise', 'confidence'
]].sort_values('predicted_change', ascending=False).to_string(index=False))

print("\n--- No-hike states ---")
no_hike = results[results['hike_predicted'] == 0][[
    'state', CURR_COL, 'hike_probability', 'years_since_last_hike'
]]
print(no_hike.to_string(index=False))

# ── Save ───────────────────────────────────────────────────────────────────────
out_path = f'{DATA_DIR}/forecast_{PREDICT_FROM_YEAR+1}_full.csv'
results.to_csv(out_path, index=False)
print(f"\n✓ Full forecast saved to: {out_path}")
print("\nDone.")