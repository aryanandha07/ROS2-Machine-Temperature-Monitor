# Stage 3: ESP32 Firmware Build & Hardware Verification Guide

## 1. Zero External Library Dependencies
[`esp32_machine_monitor.ino`](esp32_machine_monitor.ino) uses only standard ESP32 Arduino core headers (`Arduino.h`, `Wire.h`), direct MAX6675 SPI timing (`>= 250 ms` conversion guard), direct MPU6050 I2C registers (`0x68`), and fixed-buffer JSON Lines parsing (zero dynamic `String` heap fragmentation).

---

## 2. Flashing the Firmware

### Option A: Arduino IDE
1. Install **ESP32 Board Support** (`esp32 by Espressif Systems` via Boards Manager).
2. Open `firmware/esp32_machine_monitor/esp32_machine_monitor.ino`.
3. Select **Board:** `DOIT ESP32 DEVKIT V1` (or `ESP32 Dev Module`).
4. Select your USB COM port (Windows `COMx`) or Linux/WSL port (`/dev/ttyUSB0`).
5. Click **Upload** (`115200` baud Serial Monitor).

### Option B: `arduino-cli` (Linux / Windows)
```bash
arduino-cli core update-index
arduino-cli core install esp32:esp32
arduino-cli compile --fqbn esp32:esp32:esp32doit-devkit-v1 firmware/esp32_machine_monitor
arduino-cli upload -p /dev/ttyUSB0 --fqbn esp32:esp32:esp32doit-devkit-v1 firmware/esp32_machine_monitor
```
*(Replace `/dev/ttyUSB0` with `COM3` etc. on Windows.)*

---

## 3. Standalone Bench Tests (Before ROS 2 Integration)

Open the Arduino Serial Monitor at **115200 baud** with **Newline (`\n`)** line ending:

1. **Boot & 10 Hz Telemetry:**
   - Observe `{"type":"boot","fw":"esp32_machine_monitor_v1.0","baud":115200}` followed by 10 lines/second of `{"type":"telemetry",...}`.
   - Verify `"tc_ok":true` and reasonable room temperature in `"temp_c"`.
   - Verify `"mpu_ok":true`, `az_g` near `1.0` (when resting flat), and `vib_rms_g` increasing when you tap the breadboard/motor.
2. **Thermocouple Disconnection Test:**
   - Unplug one lead of the K-type thermocouple from the MAX6675 screw terminal.
   - Verify `"tc_ok":false,"tc_err":"thermocouple_open"` appears immediately and the Red LED illuminates in local failsafe mode. Reconnect and confirm `"tc_ok":true` recovers.
3. **Command & Actuator Test:**
   - Send in Serial Monitor:
     ```json
     {"type":"cmd","led_g":false,"led_y":false,"led_r":true,"buzzer":true,"ack_reset":false}
     ```
   - Confirm Red LED + active buzzer turn ON and `"comm_ok":true` appears in telemetry.
   - Send:
     ```json
     {"type":"cmd","led_g":true,"led_y":false,"led_r":false,"buzzer":false,"ack_reset":false}
     ```
   - Confirm Green LED turns ON and Red LED + buzzer turn OFF.
   - Wait >3 seconds without sending commands and confirm `{"type":"warn","msg":"ros2_comm_timeout_failsafe"}` and Yellow LED 2 Hz blink.
4. **Reset Push Button Test:**
   - Press the push button on GPIO 13 and confirm `"btn_reset":true` appears in the next telemetry line.
