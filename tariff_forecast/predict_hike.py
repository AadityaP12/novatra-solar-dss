"""
predict.py
==========
Loads the saved hike classifier and predicts whether each state
will hike its tariff in the next year.

Run AFTER train_model.py:
    python predict.py

Edit PREDICT_FROM_YEAR below to control which year you are predicting from.
Example: PREDICT_FROM_YEAR = 2025 → predicts 2026 hikes using 2025 tariffs as input.

Requires:
    C:/FOAI_novatra/models/hike_classifier.pkl
    C:/FOAI_novatra/data/tariff_data_cleaned_1_.csv
    + any actuals CSVs needed to build up to PREDICT_FROM_YEAR
"""

import pandas as pd
import numpy as np
import pickle
import warnings
warnings.filterwarnings('ignore')

# ── Paths ─────────────────────────────────────────────────────────────
DATA_DIR  = 'C:/FOAI_novatra/data'
MODEL_DIR = 'C:/FOAI_novatra/models'

# ── Config: set which year to predict FROM ────────────────────────────
# e.g. PREDICT_FROM_YEAR = 2025 → output is "will each state hike in 2026?"
PREDICT_FROM_YEAR = 2025

# All actuals available beyond the cleaned training file
ACTUALS_FILES = {
    2023: f'{DATA_DIR}/2023_data.csv',
    2024: f'{DATA_DIR}/2024_data.csv',
    2025: f'{DATA_DIR}/2025_data.csv',
}

# ── Load model bundle ─────────────────────────────────────────────────
print("=" * 60)
print("LOADING SAVED MODEL")
print("=" * 60)

with open(f'{MODEL_DIR}/hike_classifier.pkl', 'rb') as f:
    bundle = pickle.load(f)

model           = bundle['model']
FEATURES        = bundle['features']
THRESHOLD       = bundle['threshold']
YSLH_THRESHOLD  = bundle['yslh_threshold']
CLUSTER_MAP     = bundle['cluster_map']
CLUSTER_ORDINAL = bundle['cluster_ordinal']
state_code_map  = bundle['state_code_map']

print(f"Threshold      : {THRESHOLD}")
print(f"YSLH threshold : {YSLH_THRESHOLD}")
print(f"Predicting     : {PREDICT_FROM_YEAR + 1} hikes (using {PREDICT_FROM_YEAR} as input)")

# ── Helper: build feature rows ────────────────────────────────────────
def build_feature_rows(history_df, predict_year):
    df = history_df.copy()
    df = df.sort_values(['state', 'report_year']).reset_index(drop=True)

    df['lag_1']       = df.groupby('state')['tariff_paise_per_kwh'].shift(1)
    df['yoy_change']  = df.groupby('state')['tariff_paise_per_kwh'].diff()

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

    code_map = dict(state_code_map)
    max_code = max(code_map.values())
    for s in df['state'].unique():
        if s not in code_map:
            max_code += 1
            code_map[s] = max_code
    df['state_encoded'] = df['state'].map(code_map)

    return df[df['report_year'] == predict_year].dropna(
        subset=['lag_1', 'years_since_last_hike'])

# ── Build full history up to PREDICT_FROM_YEAR ────────────────────────
cleaned = pd.read_csv(f'{DATA_DIR}/tariff_data_cleaned_1_.csv')
cleaned = cleaned[cleaned['report_year'] >= 2012]

# Entity changes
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

# Append actuals up to PREDICT_FROM_YEAR
for yr in sorted(ACTUALS_FILES.keys()):
    if yr <= PREDICT_FROM_YEAR:
        actuals = pd.read_csv(ACTUALS_FILES[yr])
        history = pd.concat([history, actuals], ignore_index=True)
        print(f"Appended {yr} actuals ({len(actuals)} rows)")

# ── Build input rows and predict ─────────────────────────────────────
rows = build_feature_rows(history, PREDICT_FROM_YEAR)
X    = rows[FEATURES]
yslh = rows['years_since_last_hike'].values

probs      = model.predict_proba(X)[:,1]
model_pred = (probs >= THRESHOLD).astype(int)
hard_rule  = (yslh >= YSLH_THRESHOLD).astype(int)
final_pred = np.maximum(model_pred, hard_rule)

# ── Build output table ────────────────────────────────────────────────
results = rows[['state', 'state_cluster', 'tariff_paise_per_kwh',
                'years_since_last_hike']].copy()
results['hike_probability'] = probs.round(3)
results['hard_rule_fired']  = hard_rule
results['hike_predicted']   = final_pred
results['prediction']       = results['hike_predicted'].map(
    {1: f'HIKE expected in {PREDICT_FROM_YEAR+1}',
     0: f'No hike expected in {PREDICT_FROM_YEAR+1}'})

results = results.sort_values('hike_probability', ascending=False).reset_index(drop=True)

# ── Print ─────────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print(f"PREDICTIONS FOR {PREDICT_FROM_YEAR + 1}")
print(f"(based on {PREDICT_FROM_YEAR} tariff data as input)")
print("=" * 60)
print(results.to_string(index=False))

n_hike    = results['hike_predicted'].sum()
n_no_hike = len(results) - n_hike
hard_fired = results['hard_rule_fired'].sum()

print(f"\nSummary:")
print(f"  States predicted to hike    : {n_hike}")
print(f"  States predicted no hike    : {n_no_hike}")
print(f"  Of which triggered hard rule: {hard_fired} "
      f"(frozen >= {YSLH_THRESHOLD} years)")

# ── Save output ───────────────────────────────────────────────────────
out_path = f'{DATA_DIR}/predictions_{PREDICT_FROM_YEAR+1}_hike.csv'
results.to_csv(out_path, index=False)
print(f"\n✓ Saved: {out_path}")
print("\nDone.")