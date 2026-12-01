#!/usr/bin/env python3
"""
Synthetic Baseline Dataset Generator for Initial ML Development & Testing.

IMPORTANT SCIENTIFIC DISCLAIMER:
  This script generates SYNTHETIC (simulated) machine temperature and vibration
  time-series data. It MUST NOT be represented as real industrial machine data.
  Every generated row carries `data_source = "SYNTHETIC_SIMULATED_NOT_REAL"`.
  Real-world accuracy requires collecting labeled ESP32 sensor runs via
  ml/data_collector.py and retraining with ml/train_models.py.
"""

import argparse
import os
import numpy as np
import pandas as pd


def generate_synthetic_timeseries(
    duration_minutes: int = 120,
    sample_hz: float = 1.0,
    seed: int = 42,
) -> pd.DataFrame:
    """
    Generate synthetic 1 Hz machine thermal & vibration trajectories covering:
      - Normal steady-state operation (55-73 C, low vibration 0.02-0.06 g)
      - Ramp-up / coolant degradation heating past 80 C
      - Cooling recovery cycles
      - Anomalous mechanical vibration + thermal mismatch events
    """
    rng = np.random.default_rng(seed)
    n_steps = int(duration_minutes * 60 * sample_hz)
    dt = 1.0 / sample_hz

    temp = np.zeros(n_steps)
    vib_rms = np.zeros(n_steps)
    vib_peak = np.zeros(n_steps)
    gyro_rms = np.zeros(n_steps)
    labels = []

    t_curr = 58.0
    ambient = 28.0
    coolant_eff = 0.065
    heat_load = 2.4

    for i in range(n_steps):
        # Cycle operating regimes smoothly
        phase = (i // 300) % 6  # Changes every 5 minutes at 1 Hz
        is_anomaly = 0

        if phase in (0, 1):
            # Normal operation
            coolant_eff = 0.065
            heat_load = 2.4
            base_vib = 0.035 + 0.008 * np.sin(0.05 * i)
            label = 'NORMAL'
        elif phase == 2:
            # Gradual heating (warning -> critical)
            coolant_eff = 0.028
            heat_load = 2.6
            base_vib = 0.065
            label = 'WARNING' if t_curr < 80.0 else 'CRITICAL'
        elif phase == 3:
            # Cooling recovery
            coolant_eff = 0.090
            heat_load = 1.5
            base_vib = 0.040
            label = 'NORMAL' if t_curr < 75.0 else 'WARNING'
        elif phase == 4:
            # Mechanical vibration anomaly (bearing looseness / imbalance)
            coolant_eff = 0.055
            heat_load = 2.6
            base_vib = 0.28 + rng.uniform(0.0, 0.12)
            is_anomaly = 1
            label = 'ANOMALOUS'
        else:
            # Normal steady state
            coolant_eff = 0.065
            heat_load = 2.2
            base_vib = 0.032
            label = 'NORMAL'

        # First-order thermal balance ODE + sensor noise
        dT = ((heat_load - coolant_eff * (t_curr - ambient)) / 2.2) * dt
        t_curr = float(np.clip(t_curr + dT + rng.normal(0.0, 0.04), 25.0, 105.0))

        v_rms = float(max(0.002, base_vib + rng.normal(0.0, 0.006)))
        v_peak = float(v_rms * rng.uniform(2.1, 3.2))
        g_rms = float(max(0.1, v_rms * 25.0 + rng.normal(0.0, 0.15)))

        temp[i] = t_curr
        vib_rms[i] = v_rms
        vib_peak[i] = v_peak
        gyro_rms[i] = g_rms
        labels.append(1 if (is_anomaly or label in ('CRITICAL', 'ANOMALOUS')) else 0)

    df = pd.DataFrame({
        'elapsed_sec': np.arange(n_steps) * dt,
        'temp_c': np.round(temp, 3),
        'vib_rms_g': np.round(vib_rms, 5),
        'vib_peak_g': np.round(vib_peak, 5),
        'gyro_rms_dps': np.round(gyro_rms, 3),
        'is_abnormal': labels,
        'data_source': 'SYNTHETIC_SIMULATED_NOT_REAL',
    })
    return df


def main():
    parser = argparse.ArgumentParser(description='Generate synthetic baseline dataset')
    parser.add_argument(
        '--out',
        default=os.path.join(os.path.dirname(__file__), 'datasets', 'synthetic_baseline_data.csv'),
        help='Output CSV path',
    )
    parser.add_argument('--minutes', type=int, default=120, help='Simulated duration in minutes')
    args = parser.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    df = generate_synthetic_timeseries(duration_minutes=args.minutes)
    df.to_csv(args.out, index=False)
    print(f'[SYNTHETIC DATA] Wrote {len(df)} rows to {args.out}')
    print('NOTE: Data is synthetic/simulated for initial prototyping, NOT real machine data.')


if __name__ == '__main__':
    main()
