#!/usr/bin/env python3
"""
Real Machine Data Collection Pipeline (ROS 2 Node).

Records live ESP32 / ROS 2 sensor streams at 1 Hz into ml/datasets/ with
explicit `data_source = "REAL_MACHINE_RECORDING"` and optional operator label
so the Isolation Forest and Random Forest models can be retrained on actual
industrial machine readings.
"""

import csv
from datetime import datetime
import os
import time
from typing import Optional

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Temperature
from std_msgs.msg import Bool, Float32MultiArray, String

from machine_temperature_monitor.qos_profiles import (
    reliable_state_qos,
    sensor_data_qos,
)


class RealDataCollector(Node):
    """Logs 1 Hz synchronized temperature & vibration records for ML retraining."""

    def __init__(self):
        super().__init__('ml_data_collector')

        default_dir = os.path.join(os.getcwd(), 'ml', 'datasets')
        self.declare_parameter('output_dir', default_dir)
        self.declare_parameter('operating_label', 'NORMAL')
        self.declare_parameter('sample_period_s', 1.0)

        self.output_dir = str(self.get_parameter('output_dir').value)
        self.operating_label = str(self.get_parameter('operating_label').value)
        self.sample_period_s = float(self.get_parameter('sample_period_s').value)

        os.makedirs(self.output_dir, exist_ok=True)
        ts_str = datetime.now().strftime('%Y%m%d_%H%M%S')
        self.csv_path = os.path.join(
            self.output_dir, f'real_machine_data_{ts_str}.csv'
        )

        self.csv_file = open(self.csv_path, 'w', newline='', encoding='utf-8')
        self.writer = csv.writer(self.csv_file)
        self.writer.writerow([
            'timestamp_iso',
            'elapsed_sec',
            'temp_c',
            'raw_temp_c',
            'vib_rms_g',
            'vib_peak_g',
            'gyro_rms_dps',
            'status',
            'alarm_active',
            'operating_label',
            'is_abnormal',
            'data_source',
        ])
        self.csv_file.flush()

        self.start_monotonic = time.monotonic()
        self.raw_temp: Optional[float] = None
        self.filt_temp: Optional[float] = None
        self.vib_rms_g: float = 0.0
        self.vib_peak_g: float = 0.0
        self.gyro_rms_dps: float = 0.0
        self.status: str = 'STALE'
        self.alarm_active: bool = False
        self.rows_written = 0

        self.create_subscription(
            Temperature, '/machine/temperature', self._on_raw_temp,
            sensor_data_qos(depth=5),
        )
        self.create_subscription(
            Temperature, '/machine/filtered_temperature', self._on_filt_temp,
            sensor_data_qos(depth=5),
        )
        self.create_subscription(
            Float32MultiArray, '/machine/vibration_features', self._on_vib,
            sensor_data_qos(depth=10),
        )
        self.create_subscription(
            String, '/machine/status', self._on_status,
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            Bool, '/machine/alarm', self._on_alarm,
            reliable_state_qos(depth=10, transient_local=True),
        )

        self.timer = self.create_timer(self.sample_period_s, self._write_row)
        self.get_logger().info(f'Real ML Data Collector logging to {self.csv_path}')

    def _on_raw_temp(self, msg: Temperature) -> None:
        self.raw_temp = float(msg.temperature)

    def _on_filt_temp(self, msg: Temperature) -> None:
        self.filt_temp = float(msg.temperature)

    def _on_vib(self, msg: Float32MultiArray) -> None:
        if len(msg.data) >= 2:
            self.vib_rms_g = float(msg.data[0])
            self.vib_peak_g = float(msg.data[1])
            self.gyro_rms_dps = float(msg.data[2]) if len(msg.data) > 2 else 0.0

    def _on_status(self, msg: String) -> None:
        self.status = str(msg.data)

    def _on_alarm(self, msg: Bool) -> None:
        self.alarm_active = bool(msg.data)

    def _write_row(self) -> None:
        temp_val = self.filt_temp if self.filt_temp is not None else self.raw_temp
        if temp_val is None or self.status == 'STALE':
            return

        label = str(self.get_parameter('operating_label').value)
        is_abn = 1 if (self.alarm_active or label in ('FAULT', 'ANOMALOUS', 'CRITICAL')) else 0
        elapsed = time.monotonic() - self.start_monotonic

        self.writer.writerow([
            datetime.now().isoformat(),
            f'{elapsed:.3f}',
            f'{temp_val:.3f}',
            f'{self.raw_temp:.3f}' if self.raw_temp is not None else '',
            f'{self.vib_rms_g:.5f}',
            f'{self.vib_peak_g:.5f}',
            f'{self.gyro_rms_dps:.3f}',
            self.status,
            int(self.alarm_active),
            label,
            is_abn,
            'REAL_MACHINE_RECORDING',
        ])
        self.csv_file.flush()
        self.rows_written += 1

    def destroy_node(self) -> bool:
        if not self.csv_file.closed:
            self.csv_file.close()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = RealDataCollector()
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
