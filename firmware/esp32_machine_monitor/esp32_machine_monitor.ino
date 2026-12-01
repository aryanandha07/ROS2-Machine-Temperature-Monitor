/*
 * AI-Based Industrial Machine Temperature & Vibration Monitor — ESP32 Firmware
 *
 * Target Hardware: ESP32 DevKit V1
 * Sensors:
 *   - MAX6675 + K-Type Thermocouple (SPI bit-banged: SCK=18, CS=5, SO=19)
 *   - MPU6050 6-Axis IMU (I2C: SDA=21, SCL=22)
 * Actuators / Inputs:
 *   - Green LED:  GPIO 25 (with 220-330 ohm resistor)
 *   - Yellow LED: GPIO 26 (with 220-330 ohm resistor)
 *   - Red LED:    GPIO 27 (with 220-330 ohm resistor)
 *   - Buzzer:     GPIO 14 (via NPN transistor driver + 1k base resistor)
 *   - Reset Btn:  GPIO 13 (active-LOW with internal INPUT_PULLUP)
 *
 * Communication:
 *   - USB Serial @ 115200 baud using JSON Lines (JSONL)
 *   - Telemetry frame emitted at 10 Hz (100 ms)
 *   - MAX6675 sampled at 4 Hz (250 ms) to respect 220 ms max ADC conversion time
 *   - MPU6050 sampled at 50 Hz (20 ms) for RMS & peak vibration features
 *   - Local safety failsafe activates if no ROS 2 heartbeat/cmd arrives within 3.0 s
 */

#include <Arduino.h>
#include <Wire.h>
#include <math.h>
#include <string.h>
#include <stdio.h>

// ===================== Pin Definitions =====================
static const int PIN_MAX_SCK   = 18;
static const int PIN_MAX_CS    = 5;
static const int PIN_MAX_SO    = 19;

static const int PIN_MPU_SDA   = 21;
static const int PIN_MPU_SCL   = 22;

static const int PIN_LED_GREEN = 25;
static const int PIN_LED_YELLOW= 26;
static const int PIN_LED_RED   = 27;
static const int PIN_BUZZER    = 14;
static const int PIN_BTN_RESET = 13;

// ===================== Constants & Timing ==================
static const uint32_t SERIAL_BAUD          = 115200;
static const uint32_t TELEMETRY_PERIOD_MS  = 100;   // 10 Hz ROS 2 telemetry
static const uint32_t MAX6675_PERIOD_MS    = 250;   // >= 220 ms per MAX6675 datasheet
static const uint32_t MPU_SAMPLE_PERIOD_MS = 20;    // 50 Hz vibration sampling
static const uint32_t COMM_TIMEOUT_MS      = 3000;  // 3.0 s ROS link loss failsafe
static const uint32_t DEBOUNCE_MS          = 50;    // Button debounce
static const float    LOCAL_HIGH_TEMP_C    = 80.0f; // Local failsafe high threshold
static const float    LOCAL_LOW_TEMP_C     = 75.0f; // Local failsafe clear threshold

// MPU6050 Register Map
static const uint8_t MPU_ADDR         = 0x68;
static const uint8_t MPU_REG_CONFIG   = 0x1A;
static const uint8_t MPU_REG_GYRO_CFG = 0x1B;
static const uint8_t MPU_REG_ACC_CFG  = 0x1C;
static const uint8_t MPU_REG_ACCEL_X  = 0x3B;
static const uint8_t MPU_REG_PWR_MGMT = 0x6B;
static const uint8_t MPU_REG_WHO_AM_I = 0x75;

// ===================== Sensor & Comms State ================
uint32_t seqNum = 0;

// Temperature (MAX6675)
float    latestTempC   = 0.0f;
bool     tcOk          = false;
const char* tcErr      = "not_read";
uint32_t lastMaxReadMs = 0;

// Vibration (MPU6050)
bool     mpuOk         = false;
bool     gravInit      = false;
float    gravX = 0.0f, gravY = 0.0f, gravZ = 1.0f;
float    lastAx = 0.0f, lastAy = 0.0f, lastAz = 0.0f;
float    lastGx = 0.0f, lastGy = 0.0f, lastGz = 0.0f;
double   sumDynSq      = 0.0;
double   sumGyroSq     = 0.0;
float    peakDynG      = 0.0f;
uint16_t vibSamples    = 0;
uint32_t lastMpuReadMs = 0;
uint32_t lastMpuRetryMs= 0;

// Command / Actuator state (ROS-driven when commOk == true)
bool     commOk        = false;
uint32_t lastCmdRxMs   = 0;
bool     cmdLedGreen   = false;
bool     cmdLedYellow  = true;   // Yellow ON until ROS 2 connects
bool     cmdLedRed     = false;
bool     cmdBuzzer     = false;
bool     localAlarm    = false;

// Reset button debounce & edge latch
int      btnLastRaw    = HIGH;
int      btnStable     = HIGH;
uint32_t btnLastEdgeMs = 0;
bool     btnResetLatched = false;

// Scheduling & Serial RX buffer
uint32_t lastTelemetryMs = 0;
char     rxBuf[256];
size_t   rxIdx = 0;
bool     rxOverflow = false;

// ===================== MAX6675 Driver ======================
void initMax6675() {
  pinMode(PIN_MAX_CS, OUTPUT);
  pinMode(PIN_MAX_SCK, OUTPUT);
  pinMode(PIN_MAX_SO, INPUT);

  digitalWrite(PIN_MAX_CS, HIGH);
  digitalWrite(PIN_MAX_SCK, LOW);
}

void readMax6675() {
  uint16_t raw = 0;

  digitalWrite(PIN_MAX_CS, LOW);
  delayMicroseconds(2);

  for (int i = 15; i >= 0; --i) {
    digitalWrite(PIN_MAX_SCK, LOW);
    delayMicroseconds(2);
    if (digitalRead(PIN_MAX_SO)) {
      raw |= (1U << i);
    }
    digitalWrite(PIN_MAX_SCK, HIGH);
    delayMicroseconds(2);
  }
  digitalWrite(PIN_MAX_SCK, LOW);
  digitalWrite(PIN_MAX_CS, HIGH);

  if (raw == 0xFFFF) {
    tcOk = false;
    tcErr = "spi_no_module";
    return;
  }
  if (raw == 0x0000) {
    tcOk = false;
    tcErr = "spi_zero_fault";
    return;
  }
  // Bit D2 (0x0004) = 1 indicates open thermocouple
  if (raw & 0x0004) {
    tcOk = false;
    tcErr = "thermocouple_open";
    return;
  }

  uint16_t counts = (raw >> 3) & 0x0FFF;
  float tempC = counts * 0.25f;

  if (!isfinite(tempC) || tempC < -10.0f || tempC > 1050.0f) {
    tcOk = false;
    tcErr = "out_of_range";
    return;
  }

  latestTempC = tempC;
  tcOk = true;
  tcErr = "";
}

// ===================== MPU6050 Driver ======================
bool writeMpuReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return (Wire.endTransmission() == 0);
}

bool readMpuReg(uint8_t reg, uint8_t* outVal) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom(MPU_ADDR, (uint8_t)1, (uint8_t)true) != 1) {
    return false;
  }
  *outVal = Wire.read();
  return true;
}

bool initMpu6050() {
  uint8_t whoAmI = 0;
  if (!readMpuReg(MPU_REG_WHO_AM_I, &whoAmI)) {
    mpuOk = false;
    return false;
  }
  if (whoAmI != 0x68) {
    // Log warning JSON event so user can diagnose clone ID or wiring
    Serial.printf("{\"type\":\"warn\",\"msg\":\"unexpected_mpu_whoami_0x%02X\"}\n", whoAmI);
  }
  bool ok = true;
  ok &= writeMpuReg(MPU_REG_PWR_MGMT, 0x00); // Wake up
  ok &= writeMpuReg(MPU_REG_CONFIG,   0x03); // ~44 Hz DLPF
  ok &= writeMpuReg(MPU_REG_GYRO_CFG, 0x00); // +/- 250 dps
  ok &= writeMpuReg(MPU_REG_ACC_CFG,  0x00); // +/- 2g
  mpuOk = ok;
  return ok;
}

void sampleMpu6050() {
  if (!mpuOk) {
    return;
  }

  Wire.beginTransmission(MPU_ADDR);
  Wire.write(MPU_REG_ACCEL_X);
  if (Wire.endTransmission(false) != 0) {
    mpuOk = false;
    return;
  }

  uint8_t received = Wire.requestFrom(MPU_ADDR, (uint8_t)14, (uint8_t)true);
  if (received != 14) {
    mpuOk = false;
    return;
  }

  int16_t rawAx = (int16_t)((Wire.read() << 8) | Wire.read());
  int16_t rawAy = (int16_t)((Wire.read() << 8) | Wire.read());
  int16_t rawAz = (int16_t)((Wire.read() << 8) | Wire.read());
  /* int16_t rawTemp = */ (void)((Wire.read() << 8) | Wire.read());
  int16_t rawGx = (int16_t)((Wire.read() << 8) | Wire.read());
  int16_t rawGy = (int16_t)((Wire.read() << 8) | Wire.read());
  int16_t rawGz = (int16_t)((Wire.read() << 8) | Wire.read());

  float ax = rawAx / 16384.0f;
  float ay = rawAy / 16384.0f;
  float az = rawAz / 16384.0f;
  float gx = rawGx / 131.0f;
  float gy = rawGy / 131.0f;
  float gz = rawGz / 131.0f;

  lastAx = ax; lastAy = ay; lastAz = az;
  lastGx = gx; lastGy = gy; lastGz = gz;

  // Tilt-independent slow gravity baseline (~0.5 s LPF at 50 Hz)
  if (!gravInit) {
    gravX = ax;
    gravY = ay;
    gravZ = az;
    gravInit = true;
  } else {
    const float alphaG = 0.04f;
    gravX = alphaG * ax + (1.0f - alphaG) * gravX;
    gravY = alphaG * ay + (1.0f - alphaG) * gravY;
    gravZ = alphaG * az + (1.0f - alphaG) * gravZ;
  }

  float dx = ax - gravX;
  float dy = ay - gravY;
  float dz = az - gravZ;

  float dynMag = sqrtf(dx * dx + dy * dy + dz * dz);
  float gyroMag = sqrtf(gx * gx + gy * gy + gz * gz);

  sumDynSq += (double)dynMag * (double)dynMag;
  sumGyroSq += (double)gyroMag * (double)gyroMag;
  if (dynMag > peakDynG) {
    peakDynG = dynMag;
  }
  vibSamples++;
}

// ===================== Reset Button & Actuators ============
void pollResetButton(uint32_t nowMs) {
  int raw = digitalRead(PIN_BTN_RESET);
  if (raw != btnLastRaw) {
    btnLastEdgeMs = nowMs;
    btnLastRaw = raw;
  }
  if ((nowMs - btnLastEdgeMs) >= DEBOUNCE_MS && raw != btnStable) {
    btnStable = raw;
    if (btnStable == LOW) {
      btnResetLatched = true;
      // Also evaluate local failsafe reset if comm is lost
      if (!commOk && tcOk && latestTempC < LOCAL_LOW_TEMP_C) {
        localAlarm = false;
      }
    }
  }
}

void updateActuators(uint32_t nowMs) {
  if (commOk) {
    digitalWrite(PIN_LED_GREEN,  cmdLedGreen  ? HIGH : LOW);
    digitalWrite(PIN_LED_YELLOW, cmdLedYellow ? HIGH : LOW);
    digitalWrite(PIN_LED_RED,    cmdLedRed    ? HIGH : LOW);
    digitalWrite(PIN_BUZZER,     cmdBuzzer    ? HIGH : LOW);
  } else {
    // Local failsafe when USB/ROS 2 communication is absent or lost
    if (tcOk && latestTempC >= LOCAL_HIGH_TEMP_C) {
      localAlarm = true;
    } else if (tcOk && latestTempC < LOCAL_LOW_TEMP_C) {
      localAlarm = false;
    }

    bool blinkYellow = ((nowMs / 250) % 2) == 0; // 2 Hz link-lost indication
    digitalWrite(PIN_LED_GREEN,  (!localAlarm && tcOk) ? HIGH : LOW);
    digitalWrite(PIN_LED_YELLOW, blinkYellow ? HIGH : LOW);
    digitalWrite(PIN_LED_RED,    (localAlarm || !tcOk) ? HIGH : LOW);
    digitalWrite(PIN_BUZZER,     localAlarm ? HIGH : LOW);
  }
}

// ===================== JSON Command Parser =================
bool extractJsonBool(const char* json, const char* key, bool* outVal) {
  char pattern[40];
  snprintf(pattern, sizeof(pattern), "\"%s\"", key);
  const char* p = strstr(json, pattern);
  if (!p) return false;
  p = strchr(p + strlen(pattern), ':');
  if (!p) return false;
  p++;
  while (*p == ' ' || *p == '\t') p++;
  if (strncmp(p, "true", 4) == 0) {
    *outVal = true;
    return true;
  }
  if (strncmp(p, "false", 5) == 0) {
    *outVal = false;
    return true;
  }
  return false;
}

void handleCommandLine(const char* line) {
  size_t len = strlen(line);
  if (len < 2 || line[0] != '{' || line[len - 1] != '}') {
    Serial.println("{\"type\":\"error\",\"err\":\"invalid_json_framing\"}");
    return;
  }

  if (strstr(line, "\"type\":\"cmd\"") == nullptr &&
      strstr(line, "\"type\": \"cmd\"") == nullptr &&
      strstr(line, "\"type\":\"ping\"") == nullptr &&
      strstr(line, "\"type\": \"ping\"") == nullptr) {
    Serial.println("{\"type\":\"error\",\"err\":\"unknown_cmd_type\"}");
    return;
  }

  lastCmdRxMs = millis();
  commOk = true;

  bool val = false;
  if (extractJsonBool(line, "led_g", &val))  cmdLedGreen  = val;
  if (extractJsonBool(line, "led_y", &val))  cmdLedYellow = val;
  if (extractJsonBool(line, "led_r", &val))  cmdLedRed    = val;
  if (extractJsonBool(line, "buzzer", &val)) cmdBuzzer    = val;
  if (extractJsonBool(line, "ack_reset", &val) && val) {
    btnResetLatched = false;
  }
}

void processSerialInput() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      if (rxOverflow) {
        rxOverflow = false;
        rxIdx = 0;
        Serial.println("{\"type\":\"error\",\"err\":\"rx_buffer_overflow\"}");
        continue;
      }
      if (rxIdx > 0) {
        rxBuf[rxIdx] = '\0';
        // Trim trailing whitespace
        while (rxIdx > 0 && (rxBuf[rxIdx - 1] == ' ' || rxBuf[rxIdx - 1] == '\t')) {
          rxBuf[--rxIdx] = '\0';
        }
        if (rxIdx > 0) {
          handleCommandLine(rxBuf);
        }
        rxIdx = 0;
      }
    } else {
      if (rxIdx < sizeof(rxBuf) - 1) {
        rxBuf[rxIdx++] = c;
      } else {
        rxOverflow = true;
      }
    }
  }
}

// ===================== Telemetry Emission ==================
void publishTelemetry(uint32_t nowMs) {
  float vibRmsG = 0.0f;
  float gyroRmsDps = 0.0f;
  if (vibSamples > 0) {
    vibRmsG = sqrtf((float)(sumDynSq / vibSamples));
    gyroRmsDps = sqrtf((float)(sumGyroSq / vibSamples));
  }

  char out[384];
  snprintf(
    out,
    sizeof(out),
    "{\"type\":\"telemetry\",\"seq\":%lu,\"ts_ms\":%lu,"
    "\"temp_c\":%.2f,\"tc_ok\":%s,\"tc_err\":\"%s\","
    "\"mpu_ok\":%s,\"ax_g\":%.4f,\"ay_g\":%.4f,\"az_g\":%.4f,"
    "\"gx_dps\":%.3f,\"gy_dps\":%.3f,\"gz_dps\":%.3f,"
    "\"vib_rms_g\":%.4f,\"vib_peak_g\":%.4f,\"gyro_rms_dps\":%.3f,"
    "\"btn_reset\":%s,\"comm_ok\":%s}",
    (unsigned long)(++seqNum),
    (unsigned long)nowMs,
    tcOk ? latestTempC : 0.0f,
    tcOk ? "true" : "false",
    tcErr,
    mpuOk ? "true" : "false",
    mpuOk ? lastAx : 0.0f,
    mpuOk ? lastAy : 0.0f,
    mpuOk ? lastAz : 0.0f,
    mpuOk ? lastGx : 0.0f,
    mpuOk ? lastGy : 0.0f,
    mpuOk ? lastGz : 0.0f,
    mpuOk ? vibRmsG : 0.0f,
    mpuOk ? peakDynG : 0.0f,
    mpuOk ? gyroRmsDps : 0.0f,
    btnResetLatched ? "true" : "false",
    commOk ? "true" : "false"
  );

  Serial.println(out);

  // Clear one-shot window accumulators & button latch after transmission
  sumDynSq = 0.0;
  sumGyroSq = 0.0;
  peakDynG = 0.0f;
  vibSamples = 0;
  btnResetLatched = false;
}

// ===================== Arduino Setup & Loop ================
void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(200);

  pinMode(PIN_LED_GREEN,  OUTPUT);
  pinMode(PIN_LED_YELLOW, OUTPUT);
  pinMode(PIN_LED_RED,    OUTPUT);
  pinMode(PIN_BUZZER,     OUTPUT);
  pinMode(PIN_BTN_RESET,  INPUT_PULLUP);

  digitalWrite(PIN_LED_GREEN,  LOW);
  digitalWrite(PIN_LED_YELLOW, HIGH);
  digitalWrite(PIN_LED_RED,    LOW);
  digitalWrite(PIN_BUZZER,     LOW);

  initMax6675();

  Wire.begin(PIN_MPU_SDA, PIN_MPU_SCL);
  Wire.setClock(400000);
  Wire.setTimeOut(20);
  initMpu6050();

  // Initial thermocouple read after power-up settle
  delay(250);
  readMax6675();

  Serial.println("{\"type\":\"boot\",\"fw\":\"esp32_machine_monitor_v1.0\",\"baud\":115200}");
}

void loop() {
  uint32_t nowMs = millis();

  // 1. Read incoming ROS 2 commands
  processSerialInput();

  // 2. Check USB/ROS communication timeout
  if (commOk && (nowMs - lastCmdRxMs) > COMM_TIMEOUT_MS) {
    commOk = false;
    Serial.println("{\"type\":\"warn\",\"msg\":\"ros2_comm_timeout_failsafe\"}");
  }

  // 3. Poll hardware reset button
  pollResetButton(nowMs);

  // 4. Sample MAX6675 every 250 ms (respecting 220 ms conversion time)
  if ((nowMs - lastMaxReadMs) >= MAX6675_PERIOD_MS) {
    lastMaxReadMs = nowMs;
    readMax6675();
  }

  // 5. Sample MPU6050 every 20 ms (50 Hz), retry init every 2 s if disconnected
  if (mpuOk) {
    if ((nowMs - lastMpuReadMs) >= MPU_SAMPLE_PERIOD_MS) {
      lastMpuReadMs = nowMs;
      sampleMpu6050();
    }
  } else if ((nowMs - lastMpuRetryMs) >= 2000) {
    lastMpuRetryMs = nowMs;
    gravInit = false;
    initMpu6050();
  }

  // 6. Update LEDs & Buzzer
  updateActuators(nowMs);

  // 7. Emit 10 Hz JSONL telemetry frame
  if ((nowMs - lastTelemetryMs) >= TELEMETRY_PERIOD_MS) {
    lastTelemetryMs = nowMs;
    publishTelemetry(nowMs);
  }
}
