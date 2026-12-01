"""Shared ROS 2 DDS QoS profiles for sensor telemetry, state, and commands."""

from rclpy.duration import Duration
from rclpy.qos import (
    DurabilityPolicy,
    HistoryPolicy,
    QoSProfile,
    ReliabilityPolicy,
)


def sensor_data_qos(depth: int = 5, deadline_ms: int = 0) -> QoSProfile:
    """
    Best-effort QoS with small queue depth for high-rate sensor streams.

    - Set `deadline_ms=250` on publishers that guarantee >= 4-10 Hz output.
    - Leave `deadline_ms=0` (infinite) on subscribers so they remain compatible
      with both deadline-annotated publishers and standard/CLI publishers.
    """
    profile = QoSProfile(
        reliability=ReliabilityPolicy.BEST_EFFORT,
        durability=DurabilityPolicy.VOLATILE,
        history=HistoryPolicy.KEEP_LAST,
        depth=depth,
    )
    if deadline_ms > 0:
        profile.deadline = Duration(seconds=0, nanoseconds=deadline_ms * 1_000_000)
    return profile


def reliable_state_qos(
    depth: int = 10,
    transient_local: bool = True,
    deadline_ms: int = 0,
) -> QoSProfile:
    """
    Reliable QoS for alarms, machine status, ML outputs, and actuator states.

    TRANSIENT_LOCAL ensures late-joining subscribers (e.g. dashboard_bridge)
    receive the last published alarm/status sample immediately.
    """
    durability = (
        DurabilityPolicy.TRANSIENT_LOCAL
        if transient_local
        else DurabilityPolicy.VOLATILE
    )
    profile = QoSProfile(
        reliability=ReliabilityPolicy.RELIABLE,
        durability=durability,
        history=HistoryPolicy.KEEP_LAST,
        depth=depth,
    )
    if deadline_ms > 0:
        profile.deadline = Duration(seconds=0, nanoseconds=deadline_ms * 1_000_000)
    return profile


def command_qos(depth: int = 10) -> QoSProfile:
    """Reliable volatile QoS for actuator and serial command streams."""
    return QoSProfile(
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.VOLATILE,
        history=HistoryPolicy.KEEP_LAST,
        depth=depth,
    )
