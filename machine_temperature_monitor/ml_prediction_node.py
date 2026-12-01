#!/usr/bin/env python3
"""
Machine Learning Anomaly Detection & Temperature Prediction Node.

Uses scikit-learn:
  - Isolation Forest: detects combined temperature + vibration anomalies.
  - Random Forest Regressor: predicts temperature 1, 3, and 5 minutes ahead
    using rolling time-window and lag features.
  - Combined Rule + ML Health Classifier:
      NORMAL | WARNING | CRITICAL | ANOMALOUS

Important:
  - Model provenance (`SYNTHETIC_BASELINE`, `REAL_ESP32_DATA`, or
    `HEURISTIC_FALLBACK`) is explicitly published in every /machine/anomaly
    message so synthetic baseline predictions are never misrepresented as real
    machine data.
"""

from collections import deque
import json
import math
import os
import time
from typing import Deque, Dict, Optional, Tuple

import joblib
import numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Temperature
from std_msgs.msg import Bool, Float32MultiArray, String

from machine_temperature_monitor.qos_profiles import (
    reliable_state_qos,
    sensor_data_qos,
)


def classify_machine_health(
    temp_c: Optional[float],
    temp_status: str,
    vib_status: str,
    pred_1min: Optional[float],
    is_anomaly: bool,
    high_threshold: float = 80.0,
    low_threshold: float = 75.0,
) -> str:
    """
    Combine deterministic safety rules and ML outputs into 4 health classes:
      CRITICAL | ANOMALOUS | WARNING | NORMAL
    """
    if temp_status in ('ALARM', 'STALE') or vib_status == 'CRITICAL':
        return 'CRITICAL'
    if temp_c is not None and temp_c >= high_threshold:
        return 'CRITICAL'
    if is_anomaly:
        return 'ANOMALOUS'
    if temp_c is not None and temp_c >= low_threshold:
        return 'WARNING'
    if pred_1min is not None and pred_1min >= high_threshold:
        return 'WARNING'
    if vib_status == 'WARNING':
        return 'WARNING'
    return 'NORMAL'


class MlPredictionNode(Node):
    """Runs real-time Isolation Forest anomaly detection and Random Forest forecasting."""

    def __init__(self):
        super().__init__('ml_prediction_node')

        default_model_dir = os.path.join(os.getcwd(), 'ml', 'models')
        self.declare_parameter('model_dir', default_model_dir)
        self.declare_parameter('high_threshold', 80.0)
        self.declare_parameter('low_threshold', 75.0)
        self.declare_parameter('prediction_rate_hz', 1.0)
        self.declare_parameter('history_seconds', 120)

        self.model_dir = str(self.get_parameter('model_dir').value)
        self.high_threshold = float(self.get_parameter('high_threshold').value)
        self.low_threshold = float(self.get_parameter('low_threshold').value)
        self.prediction_rate_hz = float(self.get_parameter('prediction_rate_hz').value)
        self.history_seconds = max(60, int(self.get_parameter('history_seconds').value))

        # 1 Hz downsampled rolling history for lag features (t-10s, t-30s, t-60s)
        self.temp_history: Deque[float] = deque(maxlen=self.history_seconds)
        self.vib_history: Deque[float] = deque(maxlen=self.history_seconds)

        # Latest sensor observations
        self.latest_temp: Optional[float] = None
        self.temp_status: str = 'STALE'
        self.vib_rms_g: float = 0.0
        self.vib_peak_g: float = 0.0
        self.gyro_rms_dps: float = 0.0
        self.vib_status: str = 'STALE'

        # Models & metadata
        self.anomaly_model = None
        self.temp_predictor = None
        self.model_metadata: Dict[str, object] = {}
        self.model_source: str = 'HEURISTIC_FALLBACK'
        self._anomaly_streak: int = 0
        self._load_models()

        # Subscriptions
        self.create_subscription(
            Temperature,
            '/machine/filtered_temperature',
            self.on_filtered_temp,
            sensor_data_qos(depth=5, deadline_ms=0),
        )
        self.create_subscription(
            String,
            '/machine/status',
            self.on_temp_status,
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            String,
            '/machine/vibration_summary',
            self.on_vib_summary,
            reliable_state_qos(depth=10, transient_local=True),
        )

        # Publishers
        self.anomaly_pub = self.create_publisher(
            String,
            '/machine/anomaly',
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.pred_pub = self.create_publisher(
            Float32MultiArray,
            '/machine/predicted_temperature',
            reliable_state_qos(depth=10, transient_local=False),
        )

        period = 1.0 / max(0.2, self.prediction_rate_hz)
        self.timer = self.create_timer(period, self.run_inference)
        self.get_logger().info(
            f'ML Prediction Node active (model_source={self.model_source}, '
            f'models_loaded={self.anomaly_model is not None})'
        )

    def _resolve_model_dir(self, configured_dir: str) -> str:
        if os.path.isabs(configured_dir) and os.path.exists(configured_dir):
            return configured_dir
        candidates = [
            os.path.abspath(configured_dir),
            os.path.expanduser(os.path.join('~', 'ros2_ws', 'src', 'machine_temperature_monitor', 'ml', 'models')),
        ]
        try:
            from ament_index_python.packages import get_package_share_directory
            candidates.append(
                os.path.join(get_package_share_directory('machine_temperature_monitor'), 'ml', 'models')
            )
        except Exception:
            pass
        for cand in candidates:
            if os.path.exists(os.path.join(cand, 'anomaly_model.joblib')):
                return cand
        return configured_dir

    def _load_models(self) -> None:
        resolved_dir = self._resolve_model_dir(self.model_dir)
        self.model_dir = resolved_dir
        anom_path = os.path.join(resolved_dir, 'anomaly_model.joblib')
        pred_path = os.path.join(resolved_dir, 'temp_predictor.joblib')
        meta_path = os.path.join(resolved_dir, 'model_metadata.json')

        if os.path.exists(anom_path) and os.path.exists(pred_path):
            try:
                self.anomaly_model = joblib.load(anom_path)
                self.temp_predictor = joblib.load(pred_path)
                if os.path.exists(meta_path):
                    with open(meta_path, 'r', encoding='utf-8') as f:
                        self.model_metadata = json.load(f)
                    self.model_source = str(
                        self.model_metadata.get('data_source', 'SYNTHETIC_BASELINE')
                    )
                else:
                    self.model_source = 'TRAINED_UNSPECIFIED'
                return
            except Exception as exc:
                self.get_logger().error(f'Failed loading ML artifacts: {exc}')

        self.get_logger().warn(
            f'Trained ML models not found in {self.model_dir}. Using heuristic fallback '
            'until ml/train_models.py is executed.'
        )
        self.model_source = 'HEURISTIC_FALLBACK'

    def on_filtered_temp(self, msg: Temperature) -> None:
        val = float(msg.temperature)
        if math.isfinite(val):
            self.latest_temp = val

    def on_temp_status(self, msg: String) -> None:
        self.temp_status = str(msg.data)

    def on_vib_summary(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        self.vib_status = str(data.get('vib_status', 'STALE'))
        self.vib_rms_g = float(data.get('vib_rms_g', 0.0))
        self.vib_peak_g = float(data.get('vib_peak_g', 0.0))
        self.gyro_rms_dps = float(data.get('gyro_rms_dps', 0.0))

    def _build_features(self) -> Tuple[np.ndarray, np.ndarray, float]:
        """Compute lagged and rolling features from 1 Hz history buffers."""
        temps = list(self.temp_history)
        vibs = list(self.vib_history)

        temp_now = temps[-1]
        temp_lag_10 = temps[-11] if len(temps) > 10 else temps[0]
        temp_lag_30 = temps[-31] if len(temps) > 30 else temps[0]
        temp_lag_60 = temps[-61] if len(temps) > 60 else temps[0]

        dt_10 = max(1.0, float(min(10, len(temps) - 1)))
        dt_30 = max(1.0, float(min(30, len(temps) - 1)))
        dT_dt_10s = (temp_now - temp_lag_10) / dt_10
        dT_dt_30s = (temp_now - temp_lag_30) / dt_30

        win30 = temps[-30:]
        temp_mean_30 = float(np.mean(win30))
        temp_std_30 = float(np.std(win30))

        win10_vib = vibs[-10:]
        vib_std_10 = float(np.std(win10_vib)) if win10_vib else 0.0

        # Must match ANOMALY_FEATURES in ml/train_models.py
        x_anom = np.array([[
            temp_now,
            dT_dt_10s,
            temp_std_30,
            self.vib_rms_g,
            self.vib_peak_g,
            vib_std_10,
            self.gyro_rms_dps,
        ]], dtype=float)

        # Must match PREDICTOR_FEATURES in ml/train_models.py
        x_pred = np.array([[
            temp_now,
            temp_lag_10,
            temp_lag_30,
            temp_lag_60,
            dT_dt_10s,
            dT_dt_30s,
            temp_mean_30,
            temp_std_30,
            self.vib_rms_g,
        ]], dtype=float)

        return x_anom, x_pred, dT_dt_10s

    def run_inference(self) -> None:
        if self.latest_temp is None or self.temp_status == 'STALE':
            self._publish_unavailable()
            return

        # Append 1 Hz sample into rolling buffers
        self.temp_history.append(self.latest_temp)
        self.vib_history.append(self.vib_rms_g)

        x_anom, x_pred, slope = self._build_features()

        # 1. Anomaly detection (Isolation Forest with 3-sample persistence debounce)
        if self.anomaly_model is not None:
            pred_label = int(self.anomaly_model.predict(x_anom)[0])  # 1 normal, -1 anomaly
            score = float(self.anomaly_model.decision_function(x_anom)[0])
            raw_anomaly = (pred_label == -1)
        else:
            raw_anomaly = (self.vib_rms_g >= 0.22) or (abs(slope) >= 0.35)
            score = -0.15 if raw_anomaly else 0.15

        if raw_anomaly:
            self._anomaly_streak += 1
        else:
            self._anomaly_streak = 0
        is_anomaly = self._anomaly_streak >= 3

        # 2. Temperature prediction (+1m, +3m, +5m)
        if self.temp_predictor is not None:
            preds = self.temp_predictor.predict(x_pred)[0]
            p1, p3, p5 = float(preds[0]), float(preds[1]), float(preds[2])
            model_ready = 1.0
        else:
            # Simple linear trend fallback clamped to reasonable bounds
            p1 = float(np.clip(self.latest_temp + slope * 60.0, 20.0, 120.0))
            p3 = float(np.clip(self.latest_temp + slope * 180.0, 20.0, 120.0))
            p5 = float(np.clip(self.latest_temp + slope * 300.0, 20.0, 120.0))
            model_ready = 0.0

        health_class = classify_machine_health(
            temp_c=self.latest_temp,
            temp_status=self.temp_status,
            vib_status=self.vib_status,
            pred_1min=p1,
            is_anomaly=is_anomaly,
            high_threshold=self.high_threshold,
            low_threshold=self.low_threshold,
        )

        # Publish /machine/predicted_temperature: [pred_1m, pred_3m, pred_5m, actual, ready]
        pred_msg = Float32MultiArray()
        pred_msg.data = [p1, p3, p5, float(self.latest_temp), model_ready]
        self.pred_pub.publish(pred_msg)

        # Publish /machine/anomaly (structured JSON)
        anom_payload = {
            'timestamp': time.time(),
            'is_anomaly': bool(is_anomaly),
            'anomaly_score': round(score, 4),
            'health_class': health_class,
            'pred_1min_c': round(p1, 2),
            'pred_3min_c': round(p3, 2),
            'pred_5min_c': round(p5, 2),
            'actual_temp_c': round(self.latest_temp, 2),
            'vib_rms_g': round(self.vib_rms_g, 4),
            'model_ready': bool(model_ready),
            'model_source': self.model_source,
            'history_samples': len(self.temp_history),
            'disclaimer': (
                'Synthetic baseline model — retrain on real ESP32 machine data for production.'
                if self.model_source == 'SYNTHETIC_BASELINE'
                else 'Model trained on recorded data.'
            ),
        }
        anom_msg = String()
        anom_msg.data = json.dumps(anom_payload)
        self.anomaly_pub.publish(anom_msg)

    def _publish_unavailable(self) -> None:
        health_class = 'CRITICAL' if self.temp_status == 'STALE' else 'WARNING'
        anom_payload = {
            'timestamp': time.time(),
            'is_anomaly': False,
            'anomaly_score': 0.0,
            'health_class': health_class,
            'pred_1min_c': None,
            'pred_3min_c': None,
            'pred_5min_c': None,
            'actual_temp_c': self.latest_temp,
            'vib_rms_g': round(self.vib_rms_g, 4),
            'model_ready': self.anomaly_model is not None,
            'model_source': self.model_source,
            'history_samples': len(self.temp_history),
            'disclaimer': 'Awaiting valid non-stale temperature stream.',
        }
        msg = String()
        msg.data = json.dumps(anom_payload)
        self.anomaly_pub.publish(msg)


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = MlPredictionNode()
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
