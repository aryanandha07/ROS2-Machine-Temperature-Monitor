#!/usr/bin/env bash
set -e

cd ~/ros2_ws
source /opt/ros/humble/setup.bash
source install/setup.bash

echo "=== 1. Running Unit & Component Tests ==="
python3 -m pytest \
  src/machine_temperature_monitor/test/test_acceptance_criteria.py \
  src/machine_temperature_monitor/test/test_stage4_serial_and_actuator.py \
  src/machine_temperature_monitor/test/test_stage6_vibration_and_ml.py \
  src/machine_temperature_monitor/test/test_stage7_dashboard_and_system.py -v

echo ""
echo "=== 2. Starting Simulation Stack & Running Live Integration Test ==="
ros2 launch machine_temperature_monitor simulation_system.launch.py \
  launch_dashboard:=false enable_logger:=false >/tmp/sim_launch.log 2>&1 &
LPID=$!

cleanup() {
  kill -INT "$LPID" 2>/dev/null || true
  sleep 2
  kill -KILL "$LPID" 2>/dev/null || true
}
trap cleanup EXIT

sleep 4
ros2 run machine_temperature_monitor full_system_test
echo "=== Simulation Launch Warnings/Errors (if any) ==="
grep -E "WARN|ERROR" /tmp/sim_launch.log || echo "Zero WARN/ERROR lines in launch log!"
