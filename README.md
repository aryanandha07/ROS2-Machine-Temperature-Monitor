# AI-Based Industrial Machine Temperature Monitoring & Predictive Maintenance System
### *ESP32 Hardware + ROS 2 Humble DDS + Machine Learning + Real-Time Streamlit Dashboard*

[![ROS 2](https://img.shields.io/badge/ROS%202-Humble%20Hawksbill-22314E?logo=ros)](https://docs.ros.org/en/humble/)
[![OS](https://img.shields.io/badge/OS-Ubuntu%2022.04%20LTS-E95420?logo=ubuntu)](https://releases.ubuntu.com/22.04/)
[![Python](https://img.shields.io/badge/Python-3.10-3776AB?logo=python)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

---

## 1. Project Overview

This project upgrades the ROS 2 Humble `machine_temperature_monitor` prototype into a hardware-integrated, AI-powered industrial machine monitoring and predictive maintenance pipeline designed within an approximate ₹2,000 hardware budget while preserving all original threshold, hysteresis, stale-data, and reset functionality.

### Key Capabilities
- **Hardware Acquisition (ESP32 DevKit V1):**
  - **MAX6675 + K-Type Thermocouple:** Surface temperature sensing (`0°C–1024°C`) with open-thermocouple fault detection.
  - **MPU6050 6-Axis IMU:** `50 Hz` accelerometer/gyroscope sampling producing tilt-independent RMS and peak vibration features.
  - **Local Indicators & Interlock:** Green/Yellow/Red LEDs, transistor-driven active buzzer, debounced hardware reset button (`GPIO 13`), and USB serial link-loss failsafe.
- **Preserved Core Temperature Monitor (`temperature_monitor`):**
  - Exponential Moving Average (EMA) filtering ($\alpha = 0.2$ default, $\alpha = 1.0$ deterministic test mode).
  - Dual-threshold hysteresis (`high = 80.0 °C`, `low = 75.0 °C`).
  - `1.0 s` stale-sensor watchdog (`NORMAL` / `ALARM` / `STALE`) and safe `/machine/reset` service.
  - Simulation mode (`temperature_sensor`) preserved for pre-hardware demonstration and testing.
- **Vibration & Machine Learning (`vibration_monitor` + `ml_prediction_node`):**
  - Rolling RMS/peak/crest-factor vibration monitoring.
  - **Isolation Forest** anomaly detection using combined temperature + vibration features.
  - **Random Forest Regressor** temperature forecasting (`+1 min`, `+3 min`, `+5 min` ahead).
  - Combined threshold + ML health classification: `NORMAL`, `WARNING`, `CRITICAL`, `ANOMALOUS`.
- **Real-Time Industrial Dashboard (Streamlit + Plotly):**
  - Dark SCADA interface with 6 sections (`Overview`, `Live Monitoring`, `Machine Learning`, `Alarm Management`, `Analytics`, `Communication Monitoring`) backed exclusively by live ROS 2 data via SQLite WAL (`dashboard_bridge`).

---

## 2. Architecture & Documentation Links

- **Hardware Wiring, Electrical Safety & Serial JSONL Protocol:** [`docs/ARCHITECTURE_AND_WIRING.md`](docs/ARCHITECTURE_AND_WIRING.md)
- **ROS 2 DDS QoS Policies, RTI Connext DDS & micro-ROS Extensibility:** [`docs/DDS_AND_QOS.md`](docs/DDS_AND_QOS.md)
- **ESP32 Firmware & Bench-Test Guide:** [`firmware/esp32_machine_monitor/README.md`](firmware/esp32_machine_monitor/README.md)
- **ML Provenance, Real-Data Collector & Limitations:** [`ml/README.md`](ml/README.md)

```mermaid
flowchart LR
    ESP["ESP32 DevKit V1\nMAX6675 + MPU6050 + LEDs/Buzzer"] <-->|"USB Serial JSONL\n115200 baud"| BRIDGE["esp32_serial_bridge"]
    SIM["temperature_sensor\n(Simulation Mode)"] -.->|"/machine/temperature\n/machine/vibration"| TMON

    BRIDGE -->|"/machine/temperature (BEST_EFFORT)"| TMON["temperature_monitor\n(EMA + Hysteresis + Stale)"]
    BRIDGE -->|"/machine/vibration (BEST_EFFORT)"| VMON["vibration_monitor"]

    TMON -->|"/machine/alarm & /machine/status (RELIABLE)"| ACT["actuator_controller"]
    TMON -->|"/machine/filtered_temperature"| ML["ml_prediction_node\n(IsolationForest + RandomForest)"]
    VMON -->|"/machine/vibration_summary"| ML

    ACT -->|"/esp32/cmd_json & /machine/fan_status"| BRIDGE
    ML -->|"/machine/anomaly & /machine/predicted_temperature"| DBB["dashboard_bridge\n(SQLite WAL)"]
    TMON & VMON & BRIDGE & ACT --> DBB
    DBB <--> UI["Streamlit + Plotly\nIndustrial Dashboard"]
```

---

## 3. ROS 2 Nodes & Topics

### Nodes
| Node | Executable | Purpose |
|---|---|---|
| `esp32_serial_bridge` | `esp32_serial_bridge` | Parses/validates ESP32 JSONL telemetry, publishes temp/IMU/health, forwards actuator commands |
| `temperature_sensor` | `temperature_sensor` | Preserved simulated sensor (`deterministic` / `physics` + optional simulated vibration) |
| `temperature_monitor` | `temperature_monitor` | Preserved EMA filter, `80°C`/`75°C` hysteresis, `1.0s` stale watchdog, `/machine/reset` |
| `vibration_monitor` | `vibration_monitor` | Rolling RMS, peak, crest factor, gyro RMS, abnormal vibration alerts |
| `ml_prediction_node` | `ml_prediction_node` | Isolation Forest anomaly detection + Random Forest 1–5 min forecast + health class |
| `actuator_controller` | `actuator_controller` | Maps health/alarm/stale states to LED, buzzer, and `/machine/fan_status` commands |
| `dashboard_bridge` | `dashboard_bridge` | Persists real-time ROS 2 telemetry/events to SQLite WAL and handles UI reset commands |
| `ml_data_collector` | `ml_data_collector` | Records real labeled ESP32 sensor runs to CSV for model retraining |
| `evidence_logger` | `evidence_logger` | Generates timestamped CSV runs and matplotlib verification plots |

### Core Topics
| Topic | Type | QoS Profile |
|---|---|---|
| `/machine/temperature` | `sensor_msgs/msg/Temperature` | `BEST_EFFORT`, depth `5`, deadline `250ms` |
| `/machine/filtered_temperature` | `sensor_msgs/msg/Temperature` | `BEST_EFFORT`, depth `5`, deadline `250ms` |
| `/machine/vibration` | `sensor_msgs/msg/Imu` | `BEST_EFFORT`, depth `10`, deadline `250ms` |
| `/machine/vibration_features` | `std_msgs/msg/Float32MultiArray` | `BEST_EFFORT`, depth `10`, deadline `250ms` |
| `/machine/status` | `std_msgs/msg/String` | `RELIABLE`, `TRANSIENT_LOCAL`, depth `10` |
| `/machine/alarm` | `std_msgs/msg/Bool` | `RELIABLE`, `TRANSIENT_LOCAL`, depth `10` |
| `/machine/anomaly` | `std_msgs/msg/String` (JSON) | `RELIABLE`, `TRANSIENT_LOCAL`, depth `10` |
| `/machine/predicted_temperature` | `std_msgs/msg/Float32MultiArray` | `RELIABLE`, `VOLATILE`, depth `10` |
| `/machine/fan_status` | `std_msgs/msg/Bool` | `RELIABLE`, `TRANSIENT_LOCAL`, depth `10` |
| `/machine/sensor_health` | `diagnostic_msgs/msg/DiagnosticArray` | `RELIABLE`, `VOLATILE`, depth `10` |

---

## 4. Build, ML Setup & Execution (Ubuntu 22.04 + ROS 2 Humble)

### 1. Install Dependencies & Generate Initial Synthetic Baseline Models
```bash
cd ~/ros2_ws/src/machine_temperature_monitor
pip3 install -r requirements.txt

# Generate clearly labeled synthetic baseline dataset and train initial models
python3 ml/generate_synthetic_data.py --minutes 120
python3 ml/train_models.py --source SYNTHETIC_BASELINE
```

### 2. Build ROS 2 Package
```bash
cd ~/ros2_ws
source /opt/ros/humble/setup.bash
colcon build --packages-select machine_temperature_monitor --symlink-install
source install/setup.bash
```

### 3. Run in Simulation Mode (Pre-Hardware Demonstration)
```bash
ros2 launch machine_temperature_monitor simulation_system.launch.py
```
Then open the Streamlit dashboard URL printed in the terminal (usually `http://localhost:8501`).

### 4. Run with Physical ESP32 Hardware
1. Flash `firmware/esp32_machine_monitor/esp32_machine_monitor.ino` using Arduino IDE or `arduino-cli` (see [`firmware/esp32_machine_monitor/README.md`](firmware/esp32_machine_monitor/README.md)).
2. Ensure serial permission: `sudo usermod -aG dialout $USER` (re-login once).
3. Launch the full hardware pipeline + dashboard:
```bash
ros2 launch machine_temperature_monitor hardware_system.launch.py serial_port:=/dev/ttyUSB0
```

### 5. Collect Real ESP32 Machine Data & Retrain Models
```bash
ros2 run machine_temperature_monitor ml_data_collector --ros-args -p operating_label:=NORMAL
# After collecting real runs:
python3 ml/train_models.py --dataset ml/datasets/real_machine_data_<timestamp>.csv --source REAL_ESP32_DATA
```

---

## 5. Testing & Validation

### Run Automated Unit & Component Tests
```bash
cd ~/ros2_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest src/machine_temperature_monitor/test/ -k "not copyright and not flake8 and not pep257" -v
```

### Run End-to-End Integration Validation (Simulation Mode)
Terminal 1:
```bash
ros2 launch machine_temperature_monitor simulation_system.launch.py launch_dashboard:=false
```
Terminal 2 (or with `temperature_sensor` stopped so `full_system_validator` drives `/machine/temperature` cleanly):
```bash
ros2 run machine_temperature_monitor full_system_test
```

### Preserved Deterministic Threshold Verification Matrix ($\alpha = 1.0$)
| Test ID | Condition | Expected Result |
|:---:|---|---|
| **T01** | $74.0^\circ\text{C}$ | `NORMAL`, `alarm=False` |
| **T02** | $80.0^\circ\text{C}$ | `ALARM`, `alarm=True` |
| **T03** | $77.0^\circ\text{C}$ after alarm | `ALARM`, `alarm=True` (hysteresis hold) |
| **T04** | `/machine/reset` at $77.0^\circ\text{C}$ | `success=False` (rejected) |
| **T05** | $74.0^\circ\text{C}$ then `/machine/reset` | `success=True`, `NORMAL` |
| **T06** | Sensor / thermocouple disconnect $> 1.0\text{ s}$ | `STALE`, reset rejected |
| **T07** | Invalid parameter (`high=70 <= low=75`, `alpha<=0`) | Rejected by `validate_parameters` |
http://localhost:8501/
---

## 6. Academic Context & Team Credits

**Institution:** Indian Institute of Information Technology, Design and Manufacturing (IIITDM), Jabalpur  
**Program:** B.Tech Smart Manufacturing  
**Faculty Evaluator:** Prof. Sunil Aggarwal  
**Team:** Aryanandha (`24BSM013`), Spoorthy (`24BSM002`), Devanshu Verma (`24BSM019`)
