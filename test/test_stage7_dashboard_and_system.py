"""Unit tests for Stage 7: DashboardBridge SQLite WAL persistence & UI command flow."""

import json
import os
import sqlite3
import tempfile

import pytest
import rclpy
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from sensor_msgs.msg import Temperature
from std_msgs.msg import Bool, String

from machine_temperature_monitor.dashboard_bridge import DashboardBridge


@pytest.fixture(scope='module')
def rclpy_init():
    rclpy.init()
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_dashboard_bridge_persists_real_telemetry_and_events(rclpy_init):
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, 'test_telemetry.db')
        node = DashboardBridge(db_path=db_path)

        # Feed real ROS 2 message objects (no hardcoded UI values)
        raw_msg = Temperature()
        raw_msg.temperature = 78.5
        node.on_raw_temp(raw_msg)

        filt_msg = Temperature()
        filt_msg.temperature = 77.8
        node.on_filt_temp(filt_msg)

        st_msg = String()
        st_msg.data = 'ALARM'
        node.on_status(st_msg)

        al_msg = Bool()
        al_msg.data = True
        node.on_alarm(al_msg)

        vib_msg = String()
        vib_msg.data = json.dumps({
            'vib_rms_g': 0.21,
            'vib_peak_g': 0.44,
            'gyro_rms_dps': 3.2,
            'crest_factor': 2.1,
            'vib_status': 'WARNING',
        })
        node.on_vib_summary(vib_msg)

        ml_msg = String()
        ml_msg.data = json.dumps({
            'is_anomaly': True,
            'anomaly_score': -0.12,
            'health_class': 'CRITICAL',
            'pred_1min_c': 79.4,
            'pred_3min_c': 81.2,
            'pred_5min_c': 82.5,
            'model_ready': True,
            'model_source': 'SYNTHETIC_BASELINE',
            'disclaimer': 'Synthetic baseline test',
        })
        node.on_anomaly(ml_msg)

        diag_arr = DiagnosticArray()
        diag = DiagnosticStatus()
        diag.message = 'Thermocouple fault'
        diag.values = [
            KeyValue(key='serial_open', value='True'),
            KeyValue(key='comm_alive', value='True'),
            KeyValue(key='tc_ok', value='False'),
            KeyValue(key='tc_err', value='thermocouple_open'),
            KeyValue(key='mpu_ok', value='True'),
            KeyValue(key='rx_valid_count', value='42'),
            KeyValue(key='rx_invalid_count', value='0'),
            KeyValue(key='last_rx_age_s', value='0.10'),
        ]
        diag_arr.status.append(diag)
        node.on_sensor_health(diag_arr)

        node.persist_tick()
        node.destroy_node()

        # Verify SQLite contents directly
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        live = dict(conn.execute('SELECT * FROM live_state WHERE id = 1').fetchone())
        comms = dict(conn.execute('SELECT * FROM comms_state WHERE id = 1').fetchone())
        hist_count = conn.execute('SELECT COUNT(*) FROM telemetry').fetchone()[0]
        events_count = conn.execute('SELECT COUNT(*) FROM events').fetchone()[0]
        conn.close()

        assert abs(live['raw_temp_c'] - 78.5) < 1e-4
        assert abs(live['filtered_temp_c'] - 77.8) < 1e-4
        assert live['machine_status'] == 'ALARM'
        assert live['alarm_active'] == 1
        assert live['health_class'] == 'CRITICAL'
        assert live['is_anomaly'] == 1
        assert abs(live['pred_1min_c'] - 79.4) < 1e-3
        assert comms['serial_open'] == 1
        assert comms['tc_ok'] == 0
        assert comms['tc_err'] == 'thermocouple_open'
        assert hist_count == 1
        assert events_count >= 2  # SYSTEM init + ALARM status + ML_HEALTH CRITICAL
