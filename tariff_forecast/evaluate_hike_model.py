"""
evaluate.py
===========
Loads the saved hike classifier and evaluates it against
2023, 2024, and 2025 actuals.

Run AFTER train_model.py:
    python evaluate.py

Requires:
    C:/FOAI_novatra/models/hike_classifier.pkl
    C:/FOAI_novatra/data/tariff_data_cleaned_1_.csv
    C:/FOAI_novatra/data/2023_data.csv
    C:/FOAI_novatra/data/2024_data.csv
    C:/FOAI_novatra/data/2025_data.csv
"""

import pandas as pd
import numpy as np
import pickle
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score
import warnings
warnings.filterwarnings('ignore')

# ── Paths ─────────────────────────────────────────────────────────────
DATA_DIR  = 'C:/FOAI_novatra/data'
MODEL_DIR = 'C:/FOAI_novatra/models'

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
print(f"Trained on     : {bundle['train_years']}")

# ── Helper: build feature rows from history ───────────────────────────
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

    # State encoding — use training map, assign new codes for unseen states
    code_map  = dict(state_code_map)
    max_code  = max(code_map.values())
    for s in df['state'].unique():
        if s not in code_map:
            max_code += 1
            code_map[s] = max_code
    df['state_encoded'] = df['state'].map(code_map)

    return df[df['report_year'] == predict_year].dropna(
        subset=['lag_1', 'years_since_last_hike'])

# ── Helper: predict with threshold + hard rule ────────────────────────
def predict_with_rules(X, yslh_values):
    probs      = model.predict_proba(X)[:,1]
    model_pred = (probs >= THRESHOLD).astype(int)
    hard_rule  = (yslh_values >= YSLH_THRESHOLD).astype(int)
    final_pred = np.maximum(model_pred, hard_rule)
    return probs, final_pred

# ── Helper: print evaluation ──────────────────────────────────────────
def print_evaluation(y_true, y_pred, label):
    cm           = confusion_matrix(y_true, y_pred)
    acc          = accuracy_score(y_true, y_pred)
    missed_hikes = cm[1][0]
    false_alarms = cm[0][1]
    print(f"\n{label}")
    print(f"  Accuracy     : {acc:.3f}  ({int(acc*len(y_true))}/{len(y_true)})")
    print(f"  Missed hikes : {missed_hikes}  ← dangerous for DSS")
    print(f"  False alarms : {false_alarms}  ← less harmful")
    print(f"\n  Confusion matrix:")
    print(f"                   Predicted No Hike   Predicted Hike")
    print(f"  Actual No Hike   {cm[0][0]:<20}{cm[0][1]}")
    print(f"  Actual Hike      {cm[1][0]:<20}{cm[1][1]}")
    print(f"\n  Classification report:")
    print(classification_report(y_true, y_pred,
                                 target_names=['No Hike', 'Hike'], digits=3))

# ── Load data ─────────────────────────────────────────────────────────
cleaned  = pd.read_csv(f'{DATA_DIR}/tariff_data_cleaned_1_.csv')
cleaned  = cleaned[cleaned['report_year'] >= 2012]
data2023 = pd.read_csv(f'{DATA_DIR}/2023_data.csv')
data2024 = pd.read_csv(f'{DATA_DIR}/2024_data.csv')
data2025 = pd.read_csv(f'{DATA_DIR}/2025_data.csv')

# Handle entity changes: drop old DNH/DD, add merged proxy + Ladakh proxy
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
    [cleaned_trimmed, ladakh_proxy, merged_proxy], ignore_index=True
)

# ── Evaluate each test year ───────────────────────────────────────────
summary = []

for predict_year, actual_data, history in [
    (2022, data2023, history_base),
    (2023, data2024, pd.concat([history_base, data2023], ignore_index=True)),
    (2024, data2025, pd.concat([history_base, data2023, data2024], ignore_index=True)),
]:
    actual_year = predict_year + 1

    print("\n" + "=" * 60)
    print(f"EVALUATING {actual_year} (input: {predict_year} data)")
    print("=" * 60)

    rows = build_feature_rows(history, predict_year)
    X    = rows[FEATURES]
    yslh = rows['years_since_last_hike'].values

    # Merge with actuals
    eval_df = rows[['state', 'state_cluster', 'tariff_paise_per_kwh',
                    'years_since_last_hike']].merge(
        actual_data[['state', 'tariff_paise_per_kwh']].rename(
            columns={'tariff_paise_per_kwh': f'actual_{actual_year}'}),
        on='state'
    )
    eval_df['actual_hike'] = (
        eval_df[f'actual_{actual_year}'] > eval_df['tariff_paise_per_kwh']
    ).astype(int)

    probs, preds         = predict_with_rules(X, yslh)
    eval_df['hike_prob'] = probs.round(3)
    eval_df['hike_pred'] = preds
    eval_df['hard_rule'] = (yslh >= YSLH_THRESHOLD).astype(int)
    eval_df['correct']   = (preds == eval_df['actual_hike']).astype(int)

    # Per-state table
    print(eval_df[['state', 'state_cluster', 'tariff_paise_per_kwh',
                   f'actual_{actual_year}', 'actual_hike', 'hike_prob',
                   'years_since_last_hike', 'hard_rule',
                   'hike_pred', 'correct']].sort_values(
                   'hike_prob', ascending=False).to_string(index=False))

    naive_acc = accuracy_score(eval_df['actual_hike'], np.zeros(len(eval_df)))
    print(f"\nNaive baseline (always no hike): {naive_acc:.3f}")
    print_evaluation(eval_df['actual_hike'], preds, f"Model (threshold={THRESHOLD}, hard rule yslh>={YSLH_THRESHOLD})")

    cm = confusion_matrix(eval_df['actual_hike'], preds)
    summary.append({
        'year':         actual_year,
        'naive_acc':    round(naive_acc, 3),
        'model_acc':    round(accuracy_score(eval_df['actual_hike'], preds), 3),
        'missed_hikes': cm[1][0],
        'false_alarms': cm[0][1],
    })

    # Show misclassified states
    wrong = eval_df[eval_df['correct'] == 0][
        ['state', 'state_cluster', 'actual_hike',
         'hike_pred', 'hike_prob', 'years_since_last_hike']]
    if len(wrong):
        print(f"\nMisclassified states ({len(wrong)}):")
        print(wrong.sort_values('hike_prob', ascending=False).to_string(index=False))

# ── Final summary ─────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("SUMMARY ACROSS ALL TEST YEARS")
print("=" * 60)
print(f"\n{'Year':>6} {'Naive':>8} {'Model':>8} {'Missed':>8} {'Alarms':>8}")
print("-" * 46)
for r in summary:
    beat = "✓" if r['model_acc'] > r['naive_acc'] else "✗"
    print(f"{r['year']:>6} {r['naive_acc']:>8.3f} {r['model_acc']:>8.3f} "
          f"{r['missed_hikes']:>8} {r['false_alarms']:>8}  {beat}")

print("\nDone. Run predict.py to forecast future years.")