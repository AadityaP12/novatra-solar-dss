"""
train_model.py
==============
Trains the Stage 1 hike classifier on 2013-2021 data.
Runs walk-forward validation on 2019, 2020, 2021.
Saves the trained model and config to disk.

Run:
    python train_model.py

Outputs:
    C:/FOAI_novatra/models/hike_classifier.pkl
    C:/FOAI_novatra/models/model_config.pkl
"""

import pandas as pd
import numpy as np
import pickle
import os
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score, confusion_matrix
import warnings
warnings.filterwarnings('ignore')

# ── Paths ─────────────────────────────────────────────────────────────
DATA_DIR   = 'C:/FOAI_novatra/data'
MODEL_DIR  = 'C:/FOAI_novatra/models'
TRAIN_FILE = f'{DATA_DIR}/tariff_model_ready_v2.csv'

os.makedirs(MODEL_DIR, exist_ok=True)

# ── Config ────────────────────────────────────────────────────────────
FEATURES       = ['lag_1', 'yoy_change', 'years_since_last_hike',
                  'state_encoded', 'cluster_encoded']
TARGET         = 'target_hike'
YSLH_THRESHOLD = 4    # hard rule: frozen >= 4 years → always predict hike

CLUSTER_MAP = {
    'Bihar':'A','Himachal Pradesh':'A','Jharkhand':'A',
    'Karnataka':'A','Puducherry':'A','Uttar Pradesh':'A',
    'Andaman & Nicobar Island':'B','Assam':'B','Dadra & Nagar Haveli':'B',
    'Goa':'B','Kerala':'B','Lakshadweep':'B','Maharashtra':'B',
    'Manipur':'B','Meghalaya':'B','Nagaland':'B','Rajasthan':'B','Uttarakhand':'B',
    'Andhra Pradesh':'C','Chandigarh':'C','Chhattisgarh':'C','Daman & Diu':'C',
    'Jammu & Kashmir':'C','Madhya Pradesh':'C','Mizoram':'C',
    'Odisha':'C','Punjab':'C','West Bengal':'C',
    'Arunachal Pradesh':'D','Delhi':'D','Gujarat':'D','Haryana':'D',
    'Sikkim':'D','Tamil Nadu':'D','Telangana':'D','Tripura':'D',
    'Dadra & Nagar Haveli and Daman & Diu':'B',
    'Ladakh':'C',
}
CLUSTER_ORDINAL = {'A':3, 'B':2, 'C':1, 'D':0}

# ── Load training data ────────────────────────────────────────────────
print("=" * 60)
print("LOADING TRAINING DATA")
print("=" * 60)

train_df = pd.read_csv(TRAIN_FILE)
X        = train_df[FEATURES]
y        = train_df[TARGET]

print(f"Rows          : {len(train_df)}")
print(f"Years         : {sorted(train_df['report_year'].unique())}")
print(f"Hike rate     : {y.mean():.1%}")
print(f"Features      : {FEATURES}")

# ── Walk-forward validation ───────────────────────────────────────────
print("\n" + "=" * 60)
print("WALK-FORWARD VALIDATION (2019, 2020, 2021)")
print("=" * 60)
print("Logic: train on everything up to year t, predict year t+1\n")

walk_results = []

for val_year in [2019, 2020, 2021]:
    train_mask = train_df['report_year'] < val_year
    val_mask   = train_df['report_year'] == val_year

    X_tr = train_df.loc[train_mask, FEATURES]
    y_tr = train_df.loc[train_mask, TARGET]
    X_vl = train_df.loc[val_mask,   FEATURES]
    y_vl = train_df.loc[val_mask,   TARGET]

    rf_wf = RandomForestClassifier(n_estimators=200, max_depth=4,
                                    min_samples_leaf=3, random_state=42)
    rf_wf.fit(X_tr, y_tr)
    rf_preds = rf_wf.predict(X_vl)
    rf_acc   = accuracy_score(y_vl, rf_preds)
    rf_auc   = roc_auc_score(y_vl, rf_wf.predict_proba(X_vl)[:,1])

    lr_wf = LogisticRegression(max_iter=500, random_state=42)
    lr_wf.fit(X_tr, y_tr)
    lr_preds = lr_wf.predict(X_vl)
    lr_acc   = accuracy_score(y_vl, lr_preds)
    lr_auc   = roc_auc_score(y_vl, lr_wf.predict_proba(X_vl)[:,1])

    naive_acc = accuracy_score(y_vl, np.zeros(len(y_vl)))

    walk_results.append({
        'val_year':   val_year,
        'train_rows': int(train_mask.sum()),
        'RF_acc':     round(rf_acc, 3),
        'RF_AUC':     round(rf_auc, 3),
        'LR_acc':     round(lr_acc, 3),
        'LR_AUC':     round(lr_auc, 3),
        'naive_acc':  round(naive_acc, 3),
    })

    print(f"Val {val_year} | train_rows={train_mask.sum()} | val_rows={val_mask.sum()}")
    print(f"  RandomForest   : acc={rf_acc:.3f}  AUC={rf_auc:.3f}")
    print(f"  LogisticReg    : acc={lr_acc:.3f}  AUC={lr_auc:.3f}")
    print(f"  Naive (no hike): acc={naive_acc:.3f}\n")

print("Walk-forward summary:")
print(pd.DataFrame(walk_results).to_string(index=False))

# ── Find optimal threshold ────────────────────────────────────────────
print("\n" + "=" * 60)
print("FINDING OPTIMAL THRESHOLD")
print("=" * 60)

# Train final model on full data first to score thresholds
rf_temp = RandomForestClassifier(n_estimators=200, max_depth=4,
                                  min_samples_leaf=3, random_state=42)
rf_temp.fit(X, y)

train_yslh = train_df['years_since_last_hike'].values

print(f"\n{'Threshold':>10} {'Accuracy':>10} {'Recall':>10} {'Precision':>11} {'Missed':>8}")
print("-" * 55)

best_threshold = 0.5
best_score     = -1

for t in np.arange(0.30, 0.55, 0.05):
    probs      = rf_temp.predict_proba(X)[:,1]
    model_pred = (probs >= t).astype(int)
    hard_rule  = (train_yslh >= YSLH_THRESHOLD).astype(int)
    preds      = np.maximum(model_pred, hard_rule)

    cm     = confusion_matrix(y, preds)
    recall = cm[1][1] / (cm[1][0] + cm[1][1]) if (cm[1][0]+cm[1][1]) > 0 else 0
    prec   = cm[1][1] / (cm[0][1] + cm[1][1]) if (cm[0][1]+cm[1][1]) > 0 else 0
    acc    = accuracy_score(y, preds)
    missed = cm[1][0]
    score  = recall - max(0, 0.55 - prec) * 2

    print(f"{t:>10.2f} {acc:>10.3f} {recall:>10.3f} {prec:>11.3f} {missed:>8}")

    if score > best_score:
        best_score     = score
        best_threshold = round(t, 2)

print(f"\nSelected threshold : {best_threshold}")

# ── Train final model on full 2013-2021 ──────────────────────────────
print("\n" + "=" * 60)
print("TRAINING FINAL MODEL ON 2013-2021")
print("=" * 60)

rf_final = RandomForestClassifier(n_estimators=200, max_depth=4,
                                   min_samples_leaf=3, random_state=42)
rf_final.fit(X, y)

print("\nFeature importances:")
for feat, imp in sorted(zip(FEATURES, rf_final.feature_importances_),
                         key=lambda x: -x[1]):
    print(f"  {feat:<30} {imp:.3f}")

# ── Build state encoding map ──────────────────────────────────────────
state_code_map = (train_df[['state','state_encoded']]
                  .drop_duplicates()
                  .set_index('state')['state_encoded']
                  .to_dict())

# ── Save model and all config to disk ────────────────────────────────
model_bundle = {
    'model':            rf_final,
    'features':         FEATURES,
    'threshold':        best_threshold,
    'yslh_threshold':   YSLH_THRESHOLD,
    'cluster_map':      CLUSTER_MAP,
    'cluster_ordinal':  CLUSTER_ORDINAL,
    'state_code_map':   state_code_map,
    'train_years':      sorted(train_df['report_year'].unique().tolist()),
}

save_path = f'{MODEL_DIR}/hike_classifier.pkl'
with open(save_path, 'wb') as f:
    pickle.dump(model_bundle, f)

print(f"\n✓ Model saved to: {save_path}")
print(f"  threshold        : {best_threshold}")
print(f"  yslh_threshold   : {YSLH_THRESHOLD}")
print(f"  trained on years : {model_bundle['train_years']}")
print("\nDone. Run evaluate.py next.")
