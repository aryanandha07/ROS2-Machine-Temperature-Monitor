# Hardware Wiring, Electrical Safety & System Architecture

## 1. Hardware Bill of Materials (Budget Target: ₹2,000)

| Component | Qty | Approx. Cost (INR) | Purpose |
|---|---:|---:|---|
| ESP32 DevKit V1 (30-pin / 38-pin) | 1 | ₹380 – ₹450 | Primary microcontroller, USB serial telemetry & actuator control |
| MAX6675 Module + K-Type Thermocouple Probe | 1 | ₹250 – ₹380 | Machine surface temperature measurement (0°C to 1024°C, 0.25°C resolution) |
| MPU6050 (GY-521) 6-Axis IMU | 1 | ₹130 – ₹180 | 3-axis accelerometer & gyroscope for machine vibration monitoring |
| Green, Yellow, Red 5mm LEDs + 3× 220 Ω–330 Ω Resistors | 1 set | ₹20 – ₹30 | Visual machine state indicators (NORMAL / WARNING / CRITICAL) |
| Active Buzzer + NPN Transistor (`2N2222` or `BC547`) + 1 kΩ Resistor + `1N4148` Diode | 1 set | ₹40 – ₹60 | Transistor-buffered audible alarm driver |
| Momentary Tactile Push Button | 1 | ₹10 – ₹15 | Hardware alarm reset input (`INPUT_PULLUP`, active-LOW) |
| 830-Point Breadboard + Jumper Wires | 1 set | ₹180 – ₹250 | Prototyping connections |
| **Estimated Total** | | **₹1,010 – ₹1,365** | Within the ₹2,000 hardware budget |

---

## 2. ESP32 Pin Assignment Table

### MAX6675 Thermocouple Module (SPI Read)
| MAX6675 Pin | ESP32 Pin | Notes |
|---|---|---|
| `VCC` | `3V3` | Use 3.3V if supported by module (standard MAX6675 supports 3.0V–5.5V) |
| `GND` | `GND` | Common ground |
| `SCK` | `GPIO 18` | Clock output from ESP32 |
| `CS` | `GPIO 5` | Chip select (active LOW) |
| `SO` | `GPIO 19` | Serial data output to ESP32 (3.3V safe when module powered at 3.3V) |

### MPU6050 Accelerometer & Gyroscope (I2C)
| MPU6050 Pin | ESP32 Pin | Notes |
|---|---|---|
| `VCC` | `3V3` | 3.3V supply |
| `GND` | `GND` | Common ground |
| `SDA` | `GPIO 21` | I2C Data |
| `SCL` | `GPIO 22` | I2C Clock |

### Indicators, Buzzer & Reset Button
| Peripheral | ESP32 Pin | Series / Driver Circuitry |
|---|---|---|
| Green LED (+) | `GPIO 25` | `GPIO 25 -> 220 Ω / 330 Ω -> LED Anode -> LED Cathode -> GND` |
| Yellow LED (+) | `GPIO 26` | `GPIO 26 -> 220 Ω / 330 Ω -> LED Anode -> LED Cathode -> GND` |
| Red LED (+) | `GPIO 27` | `GPIO 27 -> 220 Ω / 330 Ω -> LED Anode -> LED Cathode -> GND` |
| Active Buzzer | `GPIO 14` | `GPIO 14 -> 1 kΩ -> NPN Base (2N2222/BC547)`; `Emitter -> GND`; `Collector -> Buzzer(-)`; `Buzzer(+) -> VIN (5V) or 3V3` with optional `1N4148` flyback diode across buzzer |
| Reset Button | `GPIO 13` | `GPIO 13 -> Push Button -> GND` (uses ESP32 internal `INPUT_PULLUP`, active-LOW) |

---

## 3. Electrical Safety Checklist (Verify Before Powering)

1. **No Direct 5V Signals on ESP32 GPIO:** ESP32 GPIOs are **3.3V logic only** (not 5V tolerant). Powering MAX6675 from `3V3` keeps `SO` (GPIO 19) at 3.3V. If your specific MAX6675 breakout fails to operate at 3.3V and must use 5V (`VIN`), add a resistive voltage divider (`1 kΩ` series + `2 kΩ` to GND) on `SO` before GPIO 19.
2. **GY-521 (MPU6050) Supply Check:** Many GY-521 modules include an onboard 3.3V LDO regulator (`KB33`). Power `VCC` from `3V3` first and verify I2C `WHO_AM_I` (`0x68`). Only use `VIN` (5V) if you confirm with a multimeter that the board's SDA/SCL pull-up resistors connect to the 3.3V regulator output rather than the 5V `VCC` pin.
3. **Never Drive Buzzer Directly from GPIO 14:** Active buzzers can draw 25–40 mA and produce inductive flyback spikes. Always buffer GPIO 14 with an NPN transistor (`2N2222`/`BC547`) and `1 kΩ` base resistor.
4. **Always Use Current-Limiting Resistors on LEDs:** `220 Ω` to `330 Ω` limits per-pin LED current to ~4–7 mA, safely below ESP32's 12 mA recommended continuous pin limit.
5. **Common Ground:** Ensure ESP32 `GND`, MAX6675 `GND`, MPU6050 `GND`, LED cathodes, button return, and transistor emitter share a common ground rail on the breadboard.

---

## 4. Serial Communication Protocol (JSON Lines @ 115200 baud)

### ESP32 → Laptop (`10 Hz`, newline-delimited JSON)
```json
{"type":"telemetry","seq":101,"ts_ms":10100,"temp_c":28.50,"tc_ok":true,"tc_err":"","mpu_ok":true,"ax_g":0.012,"ay_g":-0.005,"az_g":0.998,"vib_rms_g":0.014,"vib_peak_g":0.031,"gyro_rms_dps":0.74,"btn_reset":false,"comm_ok":true}
```
- `tc_ok`: `false` if MAX6675 bit `D2 == 1` (open thermocouple) or SPI bus reads `0xFFFF`.
- `mpu_ok`: `false` if MPU6050 fails `WHO_AM_I` check or I2C read times out.
- `vib_rms_g` & `vib_peak_g`: Computed over a 50 Hz accelerometer window after removing slow gravity baseline (tilt-independent dynamic vibration).
- `btn_reset`: `true` on debounced rising-edge button press (latch cleared once transmitted).

### Laptop → ESP32 (On state change + `1 Hz` heartbeat)
```json
{"type":"cmd","seq":12,"state":"NORMAL","alarm":false,"led_g":true,"led_y":false,"led_r":false,"buzzer":false,"ack_reset":false}
```
- **Communication-Loss Failsafe:** If ESP32 receives no valid `cmd` packet for `> 3000 ms`, `comm_ok` drops to `false`, Yellow LED blinks at 2 Hz to signal link loss, and ESP32 falls back to local safety thresholds (`>= 80.0 °C` alarm, `< 75.0 °C` reset via GPIO 13 button).
