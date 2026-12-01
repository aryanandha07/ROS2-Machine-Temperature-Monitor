#!/usr/bin/env python3
"""
Train Isolation Forest (Anomaly Detection) and Random Forest Regressor
(1-5 Minute Temperature Prediction) using scikit-learn.

Supports training on either:
  - The clearly labeled synthetic baseline dataset (for initial testing)
  - Real collected ESP32 machine data CSVs recorded via ml/data_collector.py
"""

import argparse
from datetime import datetime, timezone
import json
import os
from typing import Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


ANOMALY_FEATURES = [
    'temp_c',
    'dT_dt_10s',
    'temp_std_30s',
    'vib_rms_g',
    'vib_peak_g',
    'vib_std_10s',
    'gyro_rms_dps',
]

PREDICTOR_FEATURES = [
    'temp_c',
    'temp_lag_10s',
    'temp_lag_30s',
    'temp_lag_60s',
    'dT_dt_10s',
    'dT_dt_30s',
    'temp_mean_30s',
    'temp_std_30s',
    'vib_rms_g',
]


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Engineer rolling and lag features assuming uniform 1 Hz sampling
    (or resampled to 1 Hz).
    """
    work = df.copy().sort_values('elapsed_sec').reset_index(drop=True)

    work['temp_lag_10s'] = work['temp_c'].shift(10).bfill()
    work['temp_lag_30s'] = work['temp_c'].shift(30).bfill()
    work['temp_lag_60s'] = work['temp_c'].shift(60).bfill()

    work['dT_dt_10s'] = (work['temp_c'] - work['temp_lag_10s']) / 10.0
    work['dT_dt_30s'] = (work['temp_c'] - work['temp_lag_30s']) / 30.0

    work['temp_mean_30s'] = work['temp_c'].rolling(window=30, min_periods=1).mean()
    work['temp_std_30s'] = work['temp_c'].rolling(window=30, min_periods=1).std().fillna(0.0)
    work['vib_std_10s'] = work['vib_rms_g'].rolling(window=10, min_periods=1).std().fillna(0.0)

    # Prediction targets: +1 min (60s), +3 min (180s), +5 min (300s)
    work['target_1m'] = work['temp_c'].shift(-60)
    work['target_3m'] = work['temp_c'].shift(-180)
    work['target_5m'] = work['temp_c'].shift(-300)

    return work


def train_all_models(
    dataset_path: str,
    model_dir: str,
    data_source_label: str = 'SYNTHETIC_BASELINE',
) -> Tuple[dict, str]:
    raw_df = pd.read_csv(dataset_path)
    feat_df = engineer_features(raw_df)

    # 1. Train Isolation Forest on normal baseline rows if 'is_abnormal' exists
    if 'is_abnormal' in feat_df.columns:
        normal_df = feat_df[feat_df['is_abnormal'] == 0]
        if len(normal_df) < 50:
            normal_df = feat_df
    else:
        normal_df = feat_df

    X_anom = normal_df[ANOMALY_FEATURES].to_numpy(dtype=float)
    anomaly_pipeline = Pipeline([
        ('scaler', StandardScaler()),
        ('model', IsolationForest(
            n_estimators=150,
            contamination=0.015,
            random_state=42,
        )),
    ])
    anomaly_pipeline.fit(X_anom)

    # 2. Train Multi-Output Random Forest Regressor for 1, 3, 5 minute ahead prediction
    reg_df = feat_df.dropna(subset=['target_1m', 'target_3m', 'target_5m']).reset_index(drop=True)
    X_reg = reg_df[PREDICTOR_FEATURES].to_numpy(dtype=float)
    y_reg = reg_df[['target_1m', 'target_3m', 'target_5m']].to_numpy(dtype=float)

    # Time-ordered split (no shuffling to avoid temporal leakage)
    split_idx = int(len(X_reg) * 0.8)
    X_train, X_test = X_reg[:split_idx], X_reg[split_idx:]
    y_train, y_test = y_reg[:split_idx], y_reg[split_idx:]

    reg_pipeline = Pipeline([
        ('scaler', StandardScaler()),
        ('model', RandomForestRegressor(
            n_estimators=100,
            max_depth=12,
            min_samples_leaf=4,
            random_state=42,
            n_jobs=-1,
        )),
    ])
    reg_pipeline.fit(X_train, y_train)
    y_pred = reg_pipeline.predict(X_test)

    mae_1m = float(mean_absolute_error(y_test[:, 0], y_pred[:, 0]))
    mae_3m = float(mean_absolute_error(y_test[:, 1], y_pred[:, 1]))
    mae_5m = float(mean_absolute_error(y_test[:, 2], y_pred[:, 2]))
    rmse_1m = float(np.sqrt(mean_squared_error(y_test[:, 0], y_pred[:, 0])))

    os.makedirs(model_dir, exist_ok=True)
    anom_path = os.path.join(model_dir, 'anomaly_model.joblib')
    pred_path = os.path.join(model_dir, 'temp_predictor.joblib')
    meta_path = os.path.join(model_dir, 'model_metadata.json')

    joblib.dump(anomaly_pipeline, anom_path)
    joblib.dump(reg_pipeline, pred_path)

    metadata = {
        'trained_at_utc': datetime.now(timezone.utc).isoformat(),
        'data_source': data_source_label,
        'dataset_file': os.path.basename(dataset_path),
        'total_samples': int(len(raw_df)),
        'anomaly_features': ANOMALY_FEATURES,
        'predictor_features': PREDICTOR_FEATURES,
        'metrics': {
            'mae_1min_c': round(mae_1m, 4),
            'mae_3min_c': round(mae_3m, 4),
            'mae_5min_c': round(mae_5m, 4),
            'rmse_1min_c': round(rmse_1m, 4),
        },
        'limitations': (
            'When trained on SYNTHETIC_BASELINE data, predictions reflect simulated '
            'thermal equations and must be retrained on real ESP32 machine data '
            'before production deployment. Temperature-only signals cannot diagnose '
            'mechanical faults reliably; vibration + thermal features are analyzed together.'
        ),
    }

    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2)

    return metadata, meta_path


def main():
    base_dir = os.path.dirname(__file__)
    parser = argparse.ArgumentParser(description='Train ML anomaly & predictor models')
    parser.add_argument(
        '--dataset',
        default=os.path.join(base_dir, 'datasets', 'synthetic_baseline_data.csv'),
        help='Input CSV dataset path',
    )
    parser.add_argument(
        '--model-dir',
        default=os.path.join(base_dir, 'models'),
        help='Directory to write .joblib models',
    )
    parser.add_argument(
        '--source',
        default='SYNTHETIC_BASELINE',
        choices=['SYNTHETIC_BASELINE', 'REAL_ESP32_DATA'],
        help='Explicit training data provenance tag',
    )
    args = parser.parse_args()

    if not os.path.exists(args.dataset):
        raise FileNotFoundError(
            f'Dataset not found: {args.dataset}. Run generate_synthetic_data.py first.'
        )

    metadata, meta_path = train_all_models(
        dataset_path=args.dataset,
        model_dir=args.model_dir,
        data_source_label=args.source,
    )
    print(f'Models saved successfully. Metadata written to {meta_path}')
    print(json.dumps(metadata, indent=2))


if __name__ == '__main__':
    main()
