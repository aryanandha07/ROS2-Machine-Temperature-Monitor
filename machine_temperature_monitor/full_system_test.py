#!/usr/bin/env python3
"""
End-to-End Integration Validation Runner (Stage 9).

Run alongside the running ROS 2 nodes (e.g. temperature_monitor,
vibration_monitor, ml_prediction_node, actuator_controller, dashboard_bridge)
to validate all 12 system requirements in simulation before/after hardware assembly.
"""

import json
import os
import sqlite3
import time

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Temperature
from std_msgs.msg import Bool, Float32MultiArray, String
from std_srvs.srv import SetBool, Trigger

from machine_temperature_monitor.qos_profiles import (
    reliable_state_qos,
    sensor_data_qos,
)


class FullSystemValidator(Node):
    """Publishes controlled test stimuli and verifies downstream node outputs."""

    def __init__(self):
        super().__init__('full_system_validator')

        default_db = os.path.join(
            os.path.expanduser('~'), '.ros2_machine_monitor', 'machine_telemetry.db'
        )
        self.declare_parameter('db_path', default_db)
        self.db_path = str(self.get_parameter('db_path').value)

        self.temp_pub = self.create_publisher(
            Temperature, '/machine/temperature', sensor_data_qos(depth=5)
        )
        self.vib_feat_pub = self.create_publisher(
            Float32MultiArray, '/machine/vibration_features', sensor_data_qos(depth=10)
        )
        self.reset_cli = self.create_client(Trigger, '/machine/reset')
        self.sim_conn_cli = self.create_client(SetBool, '/sensor/set_connected')

        self.status = None
        self.alarm = None
        self.fan_status = None
        self.vib_alert = None
        self.anomaly_data = None
        self.pred_data = None

        self.create_subscription(
            String, '/machine/status', lambda m: setattr(self, 'status', m.data),
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            Bool, '/machine/alarm', lambda m: setattr(self, 'alarm', m.data),
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            Bool, '/machine/fan_status', lambda m: setattr(self, 'fan_status', m.data),
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            Bool, '/machine/vibration_alert', lambda m: setattr(self, 'vib_alert', m.data),
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            String, '/machine/anomaly', self._on_anomaly,
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            Float32MultiArray, '/machine/predicted_temperature',
            lambda m: setattr(self, 'pred_data', list(m.data)),
            reliable_state_qos(depth=10, transient_local=False),
        )
        self.results = []

    def _on_anomaly(self, msg: String) -> None:
        try:
            self.anomaly_data = json.loads(msg.data)
        except json.JSONDecodeError:
            pass

    def stream(self, temp_c: float, vib_rms: float, vib_peak: float, duration_s: float = 1.5):
        end_t = time.monotonic() + duration_s
        while time.monotonic() < end_t:
            now_ros = self.get_clock().now().to_msg()
            t = Temperature()
            t.header.stamp = now_ros
            t.temperature = float(temp_c)
            self.temp_pub.publish(t)

            v = Float32MultiArray()
            v.data = [float(vib_rms), float(vib_peak), float(vib_rms * 25.0)]
            self.vib_feat_pub.publish(v)
            rclpy.spin_once(self, timeout_sec=0.1)

    def call_reset(self):
        if not self.reset_cli.wait_for_service(timeout_sec=3.0):
            return False, 'unavailable'
        fut = self.reset_cli.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, fut, timeout_sec=3.0)
        if fut.done() and fut.result() is not None:
            return fut.result().success, fut.result().message
        return False, 'timeout'

    def record(self, name: str, passed: bool, detail: str):
        self.results.append((name, passed, detail))
        tag = 'PASS' if passed else 'FAIL'
        self.get_logger().info(f'[{tag}] {name}: {detail}')

    def run(self):
        time.sleep(1.0)
        # Pause simulated sensor if active so validator has exclusive control
        if self.sim_conn_cli.wait_for_service(timeout_sec=1.0):
            fut = self.sim_conn_cli.call_async(SetBool.Request(data=False))
            rclpy.spin_until_future_complete(self, fut, timeout_sec=2.0)

        # 1. Normal temperature & normal vibration
        self.stream(70.0, 0.03, 0.07, duration_s=2.5)
        self.record('Normal operation', self.status == 'NORMAL' and self.alarm is False,
                    f'status={self.status}, alarm={self.alarm}')

        # 2. Warning band (77 C before alarm)
        self.stream(77.0, 0.04, 0.09, duration_s=2.5)
        hc = self.anomaly_data.get('health_class') if self.anomaly_data else None
        self.record('Warning threshold', self.status == 'NORMAL' and hc in ('WARNING', 'ANOMALOUS'),
                    f'status={self.status}, health_class={hc}')

        # 3. Critical threshold (82 C)
        self.stream(82.0, 0.04, 0.09, duration_s=3.0)
        self.record('Critical threshold', self.status == 'ALARM' and self.alarm is True,
                    f'status={self.status}, alarm={self.alarm}, fan={self.fan_status}')

        # 4. Hysteresis hold (77 C after alarm)
        self.stream(77.0, 0.04, 0.09, duration_s=3.0)
        self.record('Alarm hysteresis hold', self.status == 'ALARM' and self.alarm is True,
                    f'status={self.status}, alarm={self.alarm}')

        # 5. Reset rejected at 77 C
        ok_fail, msg_fail = self.call_reset()
        self.record('Reset rejected >=75C', ok_fail is False, f'success={ok_fail} ({msg_fail})')

        # 6. Cooling below 75 C & safe reset accepted
        self.stream(72.0, 0.03, 0.07, duration_s=3.5)
        ok_pass, msg_pass = self.call_reset()
        self.record('Reset accepted <75C', ok_pass is True and self.status == 'NORMAL',
                    f'success={ok_pass}, status={self.status}')

        # 7. Abnormal vibration + ML anomaly detection
        self.stream(72.0, 0.38, 0.85, duration_s=2.5)
        is_anom = self.anomaly_data.get('is_anomaly') if self.anomaly_data else None
        self.record('Abnormal vibration alert', self.vib_alert is True,
                    f'vib_alert={self.vib_alert}')
        self.record('ML anomaly / prediction output',
                    self.anomaly_data is not None and self.pred_data is not None and len(self.pred_data) >= 3,
                    f'is_anomaly={is_anom}, pred={self.pred_data}')

        # 8. Stale sensor detection (>1.0 s pause)
        stale_deadline = time.monotonic() + 2.5
        while time.monotonic() < stale_deadline and self.status != 'STALE':
            rclpy.spin_once(self, timeout_sec=0.1)
        self.record('Stale sensor detection', self.status == 'STALE', f'status={self.status}')

        # 9. Dashboard SQLite DB check
        db_ok = False
        db_detail = f'db not found at {self.db_path}'
        if os.path.exists(self.db_path):
            conn = sqlite3.connect(self.db_path)
            cnt = conn.execute('SELECT COUNT(*) FROM telemetry').fetchone()[0]
            conn.close()
            db_ok = cnt > 0
            db_detail = f'telemetry_rows={cnt}'
        self.record('Dashboard bridge DB', db_ok, db_detail)

        passed_n = sum(1 for _, ok, _ in self.results if ok)
        print(f'\n=== FULL SYSTEM VALIDATION: {passed_n}/{len(self.results)} PASSED ===')
        return passed_n == len(self.results)


def main(args=None):
    import sys
    rclpy.init(args=args)
    node = FullSystemValidator()
    all_passed = False
    try:
        all_passed = node.run()
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    if not all_passed:
        sys.exit(1)


if __name__ == '__main__':
    main()
