"""
evaluate_stage2.py
==================
Evaluates the Stage 2 magnitude model against 2023, 2024, 2025 actuals.
Only evaluates on states where a hike actually occurred.

Also runs the full two-stage pipeline:
  Stage 1: Did this state hike?
  Stage 2: If yes, what is the new tariff?

Run AFTER train_model.py AND train_magnitude_model.py:
    python evaluate_stage2.py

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
from sklearn.metrics import mean_absolute_error
import warnings
warnings.filterwarnings('ignore')

# ── Paths ─────────────────────────────────────────────────────────────
DATA_DIR  = 'C:/FOAI_novatra/data'
MODEL_DIR = 'C:/FOAI_novatra/models'

# ── Load both models ──────────────────────────────────────────────────
print("=" * 60)
print("LOADING SAVED MODELS")
print("=" * 60)

with open(f'{MODEL_DIR}/hike_classifier.pkl', 'rb') as f:
    s1 = pickle.load(f)

with open(f'{MODEL_DIR}/magnitude_model.pkl', 'rb') as f:
    s2 = pickle.load(f)

classifier  = s1['model']
mag_model   = s2['model']        # LinearRegression
FEATURES    = s1['features']     # same features for both stages
THRESHOLD   = s1['threshold']
YSLH_THR    = s1['yslh_threshold']
CLUSTER_MAP = s1['cluster_map']
CLUST_ORD   = s1['cluster_ordinal']
STATE_CODES = s1['state_code_map']

# ── Option 1: confidence threshold ────────────────────────────────────
# Only send states to Stage 2 if Stage 1 hike_probability > S2_CONFIDENCE_THR
# OR if the hard rule fired (frozen states — we always trust those)
# Below this threshold: predict no change (too uncertain to run Stage 2)
S2_CONFIDENCE_THR = 0.55

print(f"Stage 1 threshold     : {THRESHOLD}")
print(f"Stage 1 YSLH rule     : >= {YSLH_THR} years → always predict hike")
print(f"Stage 2 model         : {s2['model_type']}")
print(f"Stage 2 confidence thr: {S2_CONFIDENCE_THR}  (only run S2 if prob > this OR hard rule fired)")
print(f"Stage 2 trained on    : {s2['n_hike_rows']} hike rows")

# ── Helper: build feature rows ────────────────────────────────────────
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
    df['cluster_encoded'] = df['state_cluster'].map(CLUST_ORD)

    code_map = dict(STATE_CODES)
    max_code = max(code_map.values())
    for s in df['state'].unique():
        if s not in code_map:
            max_code += 1
            code_map[s] = max_code
    df['state_encoded'] = df['state'].map(code_map)

    return df[df['report_year'] == predict_year].dropna(
        subset=['lag_1', 'years_since_last_hike'])

# ── Helper: run full two-stage pipeline ───────────────────────────────
def run_pipeline(rows, actual_col):
    X    = rows[FEATURES]
    yslh = rows['years_since_last_hike'].values

    # Stage 1: hike or not
    s1_probs  = classifier.predict_proba(X)[:,1]
    hard_rule = (yslh >= YSLH_THR).astype(int)
    s1_pred   = np.maximum(
        (s1_probs >= THRESHOLD).astype(int),
        hard_rule
    )

    # Stage 2: only run for high-confidence hike predictions
    # Rule: send to Stage 2 if prob > S2_CONFIDENCE_THR OR hard rule fired
    # This avoids running Stage 2 on borderline/uncertain states
    send_to_s2 = ((s1_probs >= S2_CONFIDENCE_THR) | (hard_rule == 1)) & (s1_pred == 1)

    # Default: predict no change for all states
    s2_pred = rows['tariff_paise_per_kwh'].values.copy().astype(float)

    # Run Stage 2 only on confident hike states
    if send_to_s2.sum() > 0:
        X_hike = rows.loc[rows.index[send_to_s2], FEATURES]
        s2_pred[send_to_s2] = mag_model.predict(X_hike)

    rows = rows.copy()
    rows['s1_hike_prob']  = s1_probs.round(3)
    rows['hard_rule']     = hard_rule
    rows['s1_pred']       = s1_pred
    rows['sent_to_s2']    = send_to_s2.astype(int)
    rows['s2_pred']       = s2_pred.round(0)
    rows['actual_tariff'] = rows[actual_col]
    rows['actual_hike']   = (rows[actual_col] > rows['tariff_paise_per_kwh']).astype(int)
    rows['error']         = (rows['s2_pred'] - rows['actual_tariff']).abs()

    return rows

# ── Load and prepare data ─────────────────────────────────────────────
cleaned  = pd.read_csv(f'{DATA_DIR}/tariff_data_cleaned_1_.csv')
cleaned  = cleaned[cleaned['report_year'] >= 2012]
data2023 = pd.read_csv(f'{DATA_DIR}/2023_data.csv')
data2024 = pd.read_csv(f'{DATA_DIR}/2024_data.csv')
data2025 = pd.read_csv(f'{DATA_DIR}/2025_data.csv')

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
history_base = pd.concat(
    [cleaned_trimmed, ladakh_proxy, merged_proxy], ignore_index=True)

# ── Evaluate all test years ───────────────────────────────────────────
summary = []

for predict_year, actual_data, history in [
    (2022, data2023, history_base),
    (2023, data2024, pd.concat([history_base, data2023], ignore_index=True)),
    (2024, data2025, pd.concat([history_base, data2023, data2024], ignore_index=True)),
]:
    actual_year = predict_year + 1
    actual_col  = f'actual_{actual_year}'

    print("\n" + "=" * 60)
    print(f"EVALUATING {actual_year} (input: {predict_year} data)")
    print("=" * 60)

    rows = build_feature_rows(history, predict_year)
    rows = rows.merge(
        actual_data[['state', 'tariff_paise_per_kwh']].rename(
            columns={'tariff_paise_per_kwh': actual_col}),
        on='state'
    )

    results = run_pipeline(rows, actual_col)

    # ── Per-state table ───────────────────────────────────────────────
    display_cols = ['state', 'state_cluster', 'tariff_paise_per_kwh',
                    actual_col, 'actual_hike', 's1_hike_prob',
                    's1_pred', 'sent_to_s2', 's2_pred', 'error']
    print(results[display_cols].sort_values(
        'error', ascending=False).to_string(index=False))

    # ── Stage 2 metrics ───────────────────────────────────────────────
    actual_hike_rows    = results[results['actual_hike'] == 1]
    sent_to_s2_rows     = results[results['sent_to_s2'] == 1]
    not_sent_rows       = results[results['sent_to_s2'] == 0]

    naive_mae_all   = mean_absolute_error(
        results['actual_tariff'], results['tariff_paise_per_kwh'])
    naive_mae_hikes = mean_absolute_error(
        actual_hike_rows['actual_tariff'], actual_hike_rows['tariff_paise_per_kwh'])

    lr_mae_all   = mean_absolute_error(results['actual_tariff'], results['s2_pred'])
    lr_mae_hikes = mean_absolute_error(
        actual_hike_rows['actual_tariff'], actual_hike_rows['s2_pred'])

    print(f"\n--- STAGE 2 METRICS ---")
    print(f"Actual hike states        : {len(actual_hike_rows)}")
    print(f"States sent to Stage 2    : {len(sent_to_s2_rows)}  (prob > {S2_CONFIDENCE_THR} OR hard rule)")
    print(f"States predicted no change: {len(not_sent_rows)}  (low confidence → carry forward)")
    print(f"\nMAE across ALL states (p/kWh):")
    print(f"  Naive (no change) : {naive_mae_all:.1f}")
    print(f"  LR pipeline       : {lr_mae_all:.1f}  {'✓ beats naive' if lr_mae_all < naive_mae_all else '✗ worse than naive'}")
    print(f"\nMAE on ACTUAL HIKE states only (p/kWh):")
    print(f"  Naive (no change) : {naive_mae_hikes:.1f}")
    print(f"  LR pipeline       : {lr_mae_hikes:.1f}  {'✓ beats naive' if lr_mae_hikes < naive_mae_hikes else '✗ worse than naive'}")

    # ── Per-cluster breakdown ─────────────────────────────────────────
    print(f"\nPer-cluster MAE (LR pipeline, all states):")
    cluster_mae = results.groupby('state_cluster').apply(
        lambda g: pd.Series({
            'n':          len(g),
            'n_hikes':    g['actual_hike'].sum(),
            'sent_to_s2': g['sent_to_s2'].sum(),
            'naive_mae':  mean_absolute_error(g['actual_tariff'], g['tariff_paise_per_kwh']),
            'lr_mae':     mean_absolute_error(g['actual_tariff'], g['s2_pred']),
        })
    ).round(1)
    print(cluster_mae)

    # ── Worst predictions ─────────────────────────────────────────────
    print(f"\nWorst predictions (highest error):")
    worst = results.nlargest(5, 'error')[
        ['state', 'state_cluster', 'tariff_paise_per_kwh',
         actual_col, 's1_pred', 'sent_to_s2', 's2_pred', 'error']]
    print(worst.to_string(index=False))

    summary.append({
        'year':             actual_year,
        'naive_mae_all':    round(naive_mae_all, 1),
        'lr_mae_all':       round(lr_mae_all, 1),
        'naive_mae_hikes':  round(naive_mae_hikes, 1),
        'lr_mae_hikes':     round(lr_mae_hikes, 1),
        'sent_to_s2':       len(sent_to_s2_rows),
    })

# ── Final summary ─────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("STAGE 2 SUMMARY")
print("=" * 60)
print(f"\n{'Year':>6} {'Naive(all)':>12} {'LR(all)':>9} "
      f"{'Naive(hikes)':>14} {'LR(hikes)':>11} {'SentToS2':>10} {'Beat Naive?':>12}")
print("-" * 78)
for r in summary:
    beat = "YES ✓" if r['lr_mae_all'] < r['naive_mae_all'] else "NO ✗"
    print(f"{r['year']:>6} {r['naive_mae_all']:>12.1f} {r['lr_mae_all']:>9.1f} "
          f"{r['naive_mae_hikes']:>14.1f} {r['lr_mae_hikes']:>11.1f} "
          f"{r['sent_to_s2']:>10} {beat:>12}")

print("\nKey:")
print("  Naive(all)   = MAE if you predict no change for every state")
print("  LR(all)      = MAE of two-stage pipeline across all states")
print("  Naive(hikes) = MAE of predicting no change on states that actually hiked")
print("  LR(hikes)    = MAE of Stage 2 on states that actually hiked")
print(f"  SentToS2     = states with prob > {S2_CONFIDENCE_THR} or hard rule fired")
print("\nDone.")