"""Unit tests for Stage 6: Vibration monitoring and ML pipeline."""

import os
import tempfile

import pytest
import rclpy
from std_msgs.msg import Float32MultiArray

from machine_temperature_monitor.ml_prediction_node import classify_machine_health
from machine_temperature_monitor.vibration_monitor import (
    VibrationMonitor,
    classify_vibration,
)


@pytest.fixture(scope='module')
def rclpy_init():
    rclpy.init()
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_vibration_classification():
    assert classify_vibration(0.03, 0.08) == 'NORMAL'
    assert classify_vibration(0.18, 0.30) == 'WARNING'
    assert classify_vibration(0.40, 0.50) == 'CRITICAL'
    assert classify_vibration(0.10, 0.80) == 'CRITICAL'


def test_vibration_monitor_window_stats(rclpy_init):
    node = VibrationMonitor()
    for rms, peak, gyro in [(0.04, 0.09, 1.0), (0.06, 0.12, 1.4)]:
        msg = Float32MultiArray()
        msg.data = [rms, peak, gyro]
        node.on_features(msg)

    assert node.vib_status == 'NORMAL'
    stats = node.compute_window_stats()
    assert abs(stats['rolling_mean_g'] - 0.05) < 1e-5
    assert abs(stats['rolling_peak_g'] - 0.12) < 1e-5
    assert stats['crest_factor'] > 2.0

    # Inject abnormal vibration
    high_msg = Float32MultiArray()
    high_msg.data = [0.22, 0.45, 5.5]
    node.on_features(high_msg)
    assert node.vib_status == 'WARNING'

    node.destroy_node()


def test_machine_health_classification():
    assert classify_machine_health(70.0, 'NORMAL', 'NORMAL', 71.0, False) == 'NORMAL'
    assert classify_machine_health(76.0, 'NORMAL', 'NORMAL', 76.5, False) == 'WARNING'
    assert classify_machine_health(72.0, 'NORMAL', 'WARNING', 73.0, False) == 'WARNING'
    assert classify_machine_health(72.0, 'NORMAL', 'NORMAL', 81.0, False) == 'WARNING'
    assert classify_machine_health(72.0, 'NORMAL', 'NORMAL', 73.0, True) == 'ANOMALOUS'
    assert classify_machine_health(80.5, 'ALARM', 'NORMAL', 81.0, True) == 'CRITICAL'
    assert classify_machine_health(70.0, 'STALE', 'NORMAL', None, False) == 'CRITICAL'


def test_synthetic_data_and_model_training():
    import sys
    pkg_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    if pkg_root not in sys.path:
        sys.path.insert(0, pkg_root)

    from ml.generate_synthetic_data import generate_synthetic_timeseries
    from ml.train_models import train_all_models

    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = os.path.join(tmpdir, 'synth.csv')
        model_dir = os.path.join(tmpdir, 'models')

        df = generate_synthetic_timeseries(duration_minutes=15, sample_hz=1.0, seed=7)
        assert len(df) == 900
        assert (df['data_source'] == 'SYNTHETIC_SIMULATED_NOT_REAL').all()
        df.to_csv(csv_path, index=False)

        metadata, meta_path = train_all_models(
            dataset_path=csv_path,
            model_dir=model_dir,
            data_source_label='SYNTHETIC_BASELINE',
        )
        assert metadata['data_source'] == 'SYNTHETIC_BASELINE'
        assert os.path.exists(meta_path)
        assert os.path.exists(os.path.join(model_dir, 'anomaly_model.joblib'))
        assert os.path.exists(os.path.join(model_dir, 'temp_predictor.joblib'))
