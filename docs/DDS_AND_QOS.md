# ROS 2 Humble DDS, QoS Profiles & Extensibility Architecture

## 1. DDS QoS Policy Matrix

| Topic | Message Type | Reliability | Durability | History (Depth) | Deadline | Rationale |
|---|---|---|---|---|---|---|
| `/machine/temperature` | `sensor_msgs/Temperature` | `BEST_EFFORT` | `VOLATILE` | `KEEP_LAST (5)` | `250 ms` | High-frequency telemetry should never block waiting on retransmissions of old samples. |
| `/machine/filtered_temperature` | `sensor_msgs/Temperature` | `BEST_EFFORT` | `VOLATILE` | `KEEP_LAST (5)` | `250 ms` | Real-time filtered signal stream for monitors, ML, and dashboard. |
| `/machine/vibration` | `sensor_msgs/Imu` | `BEST_EFFORT` | `VOLATILE` | `KEEP_LAST (10)` | `250 ms` | Continuous 3-axis accelerometer/gyroscope telemetry. |
| `/machine/vibration_features` | `std_msgs/Float32MultiArray` | `BEST_EFFORT` | `VOLATILE` | `KEEP_LAST (10)` | `250 ms` | Computed RMS, peak acceleration, and gyroscope RMS features. |
| `/machine/status` | `std_msgs/String` | `RELIABLE` | `TRANSIENT_LOCAL` | `KEEP_LAST (10)` | `1000 ms` | Late-joining nodes/dashboard immediately receive current machine status (`NORMAL`/`ALARM`/`STALE`). |
| `/machine/alarm` | `std_msgs/Bool` | `RELIABLE` | `TRANSIENT_LOCAL` | `KEEP_LAST (10)` | `1000 ms` | Critical safety state must be delivered reliably and retained for late joiners. |
| `/machine/anomaly` | `std_msgs/String` | `RELIABLE` | `TRANSIENT_LOCAL` | `KEEP_LAST (10)` | — | ML anomaly status, score, and health classification JSON payload. |
| `/machine/predicted_temperature` | `std_msgs/Float32MultiArray` | `RELIABLE` | `VOLATILE` | `KEEP_LAST (10)` | — | 1-min, 3-min, and 5-min Random Forest predictions. |
| `/machine/fan_status` | `std_msgs/Bool` | `RELIABLE` | `TRANSIENT_LOCAL` | `KEEP_LAST (10)` | — | Cooling / actuator state output. |
| `/machine/sensor_health` | `diagnostic_msgs/DiagnosticArray` | `RELIABLE` | `VOLATILE` | `KEEP_LAST (10)` | — | Serial link, thermocouple, IMU, and stale watchdog health diagnostics. |

---

## 2. Default DDS & RTI Connext DDS Compatibility

### Default Setup (ROS 2 Humble)
The package uses ROS 2 Humble's standard default middleware (`rmw_fastrtps_cpp` / eProsima Fast DDS, or `rmw_cyclonedds_cpp` if configured). No external proprietary DDS libraries are assumed or required.

### RTI Connext DDS Considerations for ROS 2 Humble
If RTI Connext DDS is evaluated for industrial deployment:
1. **RMW Package:** ROS 2 Humble uses `ros-humble-rmw-connextdds` (compatible with **RTI Connext DDS Professional 6.0.1**).
2. **Not Included by Default:** RTI Connext DDS is proprietary and must be downloaded and licensed separately from RTI. Do not assume it is preinstalled.
3. **Installation & Environment Setup (Ubuntu 22.04):**
   ```bash
   sudo apt update
   sudo apt install ros-humble-rmw-connextdds
   # After installing RTI Connext DDS 6.0.1 and obtaining RTI_LICENSE_FILE:
   export NDDSHOME=/opt/rti_connext_dds-6.0.1
   export RTI_LICENSE_FILE=/path/to/rti_license.dat
   source $NDDSHOME/resource/scripts/rtisetenv_x64Linux4gcc7.3.0.bash
   export RMW_IMPLEMENTATION=rmw_connextdds
   ```
4. **Portability:** All QoS profiles in `qos_profiles.py` rely exclusively on standard `rclpy.qos` primitives (`ReliabilityPolicy`, `DurabilityPolicy`, `HistoryPolicy`, `Duration`), making the nodes portable across Fast DDS, Cyclone DDS, and RTI Connext DDS.

---

## 3. Extensibility to micro-ROS and Wi-Fi

- **Current Implementation (Stage 3–4):** USB Serial (`115200` baud, JSON Lines) bridged by `esp32_serial_bridge`.
- **Decoupled Transport Layer:** `esp32_serial_bridge` separates serial framing (`SerialTransport`) from ROS 2 topic publishing. Replacing `SerialTransport` with a UDP/TCP socket transport or Wi-Fi MQTT bridge requires changing only the transport reader while keeping all downstream ROS 2 nodes (`temperature_monitor`, `vibration_monitor`, `ml_prediction_node`, `actuator_controller`, `dashboard_bridge`) untouched.
- **micro-ROS Path:** Because the ESP32 already produces exact fields matching `sensor_msgs/Temperature` and `sensor_msgs/Imu`, migrating to `micro_ros_arduino` over Wi-Fi/UDP (via `micro-ros-agent`) later eliminates `esp32_serial_bridge` completely while preserving every downstream ROS 2 topic and QoS contract.
