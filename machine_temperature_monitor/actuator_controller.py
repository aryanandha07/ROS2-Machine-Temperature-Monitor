#!/usr/bin/env python3
"""
Actuator Controller Node for Machine LEDs, Active Buzzer, and Cooling Fan Status.

Subscribes to /machine/alarm, /machine/status, /machine/anomaly, and
/machine/vibration_alert, computes deterministic LED/buzzer/fan states,
publishes /machine/fan_status, and sends JSONL commands to esp32_serial_bridge
via /esp32/cmd_json.
"""

import json
from typing import Dict

import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool, String

from machine_temperature_monitor.qos_profiles import (
    command_qos,
    reliable_state_qos,
)


def compute_actuator_state(
    machine_status: str,
    alarm_active: bool,
    health_class: str = 'NORMAL',
    vibration_alert: bool = False,
    buzz_on_stale: bool = False,
) -> Dict[str, object]:
    """
    Pure state mapper for LEDs, active buzzer, and cooling fan.

    Priority order:
      1. ALARM / CRITICAL -> Red LED + Buzzer + Fan ON
      2. STALE (sensor failure) -> Red + Yellow LEDs (optional buzzer) + Fan ON fail-safe
      3. WARNING / ANOMALOUS / vibration_alert -> Yellow LED + Fan ON, Buzzer OFF
      4. NORMAL -> Green LED only, Fan OFF, Buzzer OFF
    """
    if alarm_active or machine_status == 'ALARM' or health_class == 'CRITICAL':
        return {
            'state': 'CRITICAL',
            'led_g': False,
            'led_y': False,
            'led_r': True,
            'buzzer': True,
            'fan': True,
        }

    if machine_status == 'STALE':
        return {
            'state': 'STALE',
            'led_g': False,
            'led_y': True,
            'led_r': True,
            'buzzer': bool(buzz_on_stale),
            'fan': True,
        }

    if health_class in ('WARNING', 'ANOMALOUS') or vibration_alert:
        return {
            'state': health_class if health_class in ('WARNING', 'ANOMALOUS') else 'WARNING',
            'led_g': False,
            'led_y': True,
            'led_r': False,
            'buzzer': False,
            'fan': True,
        }

    return {
        'state': 'NORMAL',
        'led_g': True,
        'led_y': False,
        'led_r': False,
        'buzzer': False,
        'fan': False,
    }


class ActuatorController(Node):
    """Drives ESP32 visual/audible alerts and cooling fan status."""

    def __init__(self):
        super().__init__('actuator_controller')

        self.declare_parameter('buzz_on_stale', False)
        self.buzz_on_stale = bool(self.get_parameter('buzz_on_stale').value)

        self.alarm_active = False
        self.machine_status = 'STALE'
        self.health_class = 'NORMAL'
        self.vibration_alert = False
        self.last_published_cmd: Dict[str, object] = {}

        # Subscriptions
        self.create_subscription(
            Bool,
            '/machine/alarm',
            self.on_alarm,
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            String,
            '/machine/status',
            self.on_status,
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            String,
            '/machine/anomaly',
            self.on_anomaly,
            reliable_state_qos(depth=10, transient_local=True),
        )
        self.create_subscription(
            Bool,
            '/machine/vibration_alert',
            self.on_vibration_alert,
            reliable_state_qos(depth=10, transient_local=True),
        )

        # Publishers
        self.cmd_pub = self.create_publisher(
            String,
            '/esp32/cmd_json',
            command_qos(depth=10),
        )
        self.fan_pub = self.create_publisher(
            Bool,
            '/machine/fan_status',
            reliable_state_qos(depth=10, transient_local=True),
        )

        # Periodic 1 Hz sync ensures ESP32 receives fresh state if it reboots
        self.sync_timer = self.create_timer(1.0, self.publish_actuators)
        self.get_logger().info('Actuator Controller started')

    def on_alarm(self, msg: Bool) -> None:
        self.alarm_active = bool(msg.data)
        self.publish_actuators()

    def on_status(self, msg: String) -> None:
        self.machine_status = str(msg.data)
        self.publish_actuators()

    def on_anomaly(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
            if isinstance(data, dict) and 'health_class' in data:
                self.health_class = str(data['health_class'])
                self.publish_actuators()
        except json.JSONDecodeError:
            pass

    def on_vibration_alert(self, msg: Bool) -> None:
        self.vibration_alert = bool(msg.data)
        self.publish_actuators()

    def publish_actuators(self) -> None:
        state = compute_actuator_state(
            machine_status=self.machine_status,
            alarm_active=self.alarm_active,
            health_class=self.health_class,
            vibration_alert=self.vibration_alert,
            buzz_on_stale=self.buzz_on_stale,
        )

        fan_msg = Bool()
        fan_msg.data = bool(state['fan'])
        self.fan_pub.publish(fan_msg)

        cmd_payload = {
            'type': 'cmd',
            'state': state['state'],
            'led_g': state['led_g'],
            'led_y': state['led_y'],
            'led_r': state['led_r'],
            'buzzer': state['buzzer'],
            'fan': state['fan'],
            'ack_reset': False,
        }

        if cmd_payload != self.last_published_cmd:
            self.get_logger().info(
                f'Actuator state -> {state["state"]} | '
                f'LED(G={state["led_g"]},Y={state["led_y"]},R={state["led_r"]}) | '
                f'Buzzer={state["buzzer"]} | Fan={state["fan"]}'
            )
            self.last_published_cmd = dict(cmd_payload)

        cmd_msg = String()
        cmd_msg.data = json.dumps(cmd_payload)
        self.cmd_pub.publish(cmd_msg)


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = ActuatorController()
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
