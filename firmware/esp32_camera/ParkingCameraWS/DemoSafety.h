#pragma once
#include <Preferences.h>
#include "src/OneWire/OneWire.h"
#include "src/DallasTemperature/DallasTemperature.h"
#include "esp_timer.h"
#include "SafetyLogic.h"
#include "BoardHardware.h"

portMUX_TYPE safetyMux = portMUX_INITIALIZER_UNLOCKED;
SafetySettings safetySettings;
struct SafetyReading {
  uint16_t mq2 = 0;
  float temperature = 0;
  uint32_t uptime = 0, sequence = 0;
  uint8_t floatLevel = 1, gate = 0, angle = 0; // gate: unknown/closing/closed/raising/raised/fault
  bool temperatureValid = false, floatReady = false, floatWet = false;
  bool warm = true, alarm = false, flood = false, test = false, floodTest = false;
  bool buzzer = false, silenced = false, lcd = false, servo = false;
} safetyReading;
uint8_t safetyCommand = 0;
bool safetyApplied = false, safetyRejected = false;
String safetyRequest, safetyVersion;
char safetyBootId[17];
bool safetyTaskReady = false;
ParkingLcd parkingLcd;

bool validSafetySettings(const SafetySettings &s) {
  return s.mq2Threshold >= 100 && s.mq2Threshold <= 2400 && s.hysteresis >= 20 && s.hysteresis <= 500
    && s.hysteresis < s.mq2Threshold && isfinite(s.temperatureThreshold) && isfinite(s.temperatureHysteresis)
    && s.temperatureThreshold >= 30 && s.temperatureThreshold <= 100
    && s.temperatureHysteresis >= 1 && s.temperatureHysteresis <= 20
    && s.warmupSeconds >= 30 && s.warmupSeconds <= 3600 && s.triggerMs >= 1000 && s.triggerMs <= 30000
    && s.clearMs >= 3000 && s.clearMs <= 120000 && s.floatWetLevel <= 1
    && s.floatDebounceMs >= 200 && s.floatDebounceMs <= 5000 && s.floatClearMs >= 1000 && s.floatClearMs <= 30000
    && s.servoTravelMs >= 500 && s.servoTravelMs <= 10000
    && s.servoClosedAngle <= 180 && s.servoRaisedAngle <= 180 && s.servoClosedAngle != s.servoRaisedAngle;
}

void loadSafetySettings() {
  safetySettings.floatWetLevel = WATER_DEFAULT_WET_LEVEL;
  Preferences p;
  if (!p.begin("parking-safety", true)) return;
  SafetySettings next;
  next.mq2Threshold = p.getUShort("mq2", 1500); next.hysteresis = p.getUShort("hysteresis", 150);
  next.warmupSeconds = p.getUInt("warmup", 120); next.triggerMs = p.getUInt("trigger", 3000);
  next.clearMs = p.getUInt("clear", 10000); next.temperatureThreshold = p.getFloat("temp", 60);
  next.temperatureHysteresis = p.getFloat("temp_hyst", 5); next.floatWetLevel = p.getUChar("wet_level", WATER_DEFAULT_WET_LEVEL);
  next.floatDebounceMs = p.getUInt("float_db", 1000); next.floatClearMs = p.getUInt("float_clear", 3000);
  next.servoClosedAngle = p.getUChar("gate_closed", 10); next.servoRaisedAngle = p.getUChar("gate_raised", 100);
  next.servoTravelMs = p.getUInt("gate_ms", 2000);
  if (validSafetySettings(next)) { safetySettings = next; safetyVersion = p.getString("version", ""); }
  p.end();
}

void configureSafety(JsonDocument &message) {
  String version = message["version"] | "";
  if (version.length() != 32 || version == safetyVersion) return;
  JsonObject c = message["settings"];
  SafetySettings next;
  next.mq2Threshold = c["mq2_threshold_mv"] | 1500; next.hysteresis = c["hysteresis_mv"] | 150;
  next.warmupSeconds = c["warmup_seconds"] | 120;
  next.triggerMs = (c["trigger_seconds"] | 3U) * 1000; next.clearMs = (c["clear_seconds"] | 10U) * 1000;
  next.temperatureThreshold = c["temperature_threshold_c"] | 60.0f;
  next.temperatureHysteresis = c["temperature_hysteresis_c"] | 5.0f;
  next.floatWetLevel = c["float_wet_level"] | WATER_DEFAULT_WET_LEVEL;
  next.floatDebounceMs = c["float_debounce_ms"] | 1000U; next.floatClearMs = c["float_clear_ms"] | 3000U;
  next.servoClosedAngle = c["servo_closed_angle"] | 10; next.servoRaisedAngle = c["servo_raised_angle"] | 100;
  next.servoTravelMs = c["servo_travel_ms"] | 2000U;
  if (!validSafetySettings(next)) return;
  portENTER_CRITICAL(&safetyMux); safetySettings = next; portEXIT_CRITICAL(&safetyMux);
  safetyVersion = version;
  Preferences p;
  if (p.begin("parking-safety", false)) {
    p.putUShort("mq2", next.mq2Threshold); p.putUShort("hysteresis", next.hysteresis);
    p.putUInt("warmup", next.warmupSeconds); p.putUInt("trigger", next.triggerMs); p.putUInt("clear", next.clearMs);
    p.putFloat("temp", next.temperatureThreshold); p.putFloat("temp_hyst", next.temperatureHysteresis);
    p.putUChar("wet_level", next.floatWetLevel); p.putUInt("float_db", next.floatDebounceMs);
    p.putUInt("float_clear", next.floatClearMs); p.putUChar("gate_closed", next.servoClosedAngle);
    p.putUChar("gate_raised", next.servoRaisedAngle); p.putUInt("gate_ms", next.servoTravelMs);
    p.putString("version", version); p.end();
  }
  Serial.println("Fire, float and servo settings applied; local NVS save attempted.");
}

void safetyTask(void *) {
  SafetyLogic logic;
  OneWire oneWire(DS18B20_PIN);
  DallasTemperature thermometer(&oneWire);
  thermometer.begin(); thermometer.setResolution(12); thermometer.setWaitForConversion(false);
  Serial.printf("DS18B20 GPIO%d: %u device(s), bundled OneWire S3 pin fix.\n", DS18B20_PIN, thermometer.getDeviceCount());
  thermometer.requestTemperatures();
  bool converting = true, temperatureValid = false, servoHealthy = setupGateServo();
  uint32_t conversionAt = millis(), lastTemperatureAt = 0, lastProbe = millis(), lastSample = millis() - 500;
  uint16_t mq2 = 0;
  float temperature = 0;
  int previousAngle = -1;
  for (;;) {
    uint32_t now = millis();
    SafetySettings c; uint8_t command;
    portENTER_CRITICAL(&safetyMux); c = safetySettings; command = safetyCommand; safetyCommand = 0; portEXIT_CRITICAL(&safetyMux);
    bool rawWet = digitalRead(FLOAT_PIN) == c.floatWetLevel;
    if (command == 1) logic.test(now);
    if (command == 2) logic.silence(now);
    if (command == 3) logic.resume();
    if (command == 4) logic.testFlood(now);
    // Read/sample before processing reset so a wet edge cannot be lowered using old data.
    if (converting && now - conversionAt >= 750) {
      float value = thermometer.getTempCByIndex(0);
      temperatureValid = isfinite(value) && value != DEVICE_DISCONNECTED_C && value >= -55 && value <= 125;
      if (temperatureValid) { temperature = value; lastTemperatureAt = now; }
      converting = false;
    }
    if (!converting && now - conversionAt >= 1000) {
      if (!temperatureValid && now - lastProbe >= 5000) {
        thermometer.begin(); thermometer.setResolution(12); thermometer.setWaitForConversion(false); lastProbe = now;
        Serial.printf("DS18B20 recheck GPIO%d: %u device(s).\n", DS18B20_PIN, thermometer.getDeviceCount());
      }
      thermometer.requestTemperatures(); conversionAt = now; converting = true;
    }
    if (temperatureValid && now - lastTemperatureAt > 3000) temperatureValid = false;
    if (now - lastSample >= 500) {
      lastSample = now;
      uint32_t sum = 0;
      for (int i = 0; i < 8; ++i) {
        int32_t value = analogReadMilliVolts(MQ2_ADC_PIN); sum += constrain(value, 0, 3300);
      }
      mq2 = sum / 8;
    }
    uint32_t uptime = esp_timer_get_time() / 1000000ULL;
    logic.sample(now, mq2, temperature, temperatureValid, uptime >= c.warmupSeconds, rawWet, c);
    bool rejected = command == 5 && !logic.resetGate(rawWet);
    if (command == 5 && !rejected) logic.sample(now, mq2, temperature, temperatureValid, uptime >= c.warmupSeconds, rawWet, c);
    if (servoHealthy && logic.gateInitialized && previousAngle != logic.gateAngle) {
      servoHealthy = writeGateServo(logic.gateAngle); previousAngle = logic.gateAngle;
    }
    bool buzzer = LOCAL_BUZZER_ENABLED && logic.audible(now, servoHealthy);
    if (LOCAL_BUZZER_ENABLED) digitalWrite(BUZZER_PIN, buzzer ? HIGH : LOW);
    uint8_t gate = !servoHealthy ? 5 : !logic.gateInitialized ? 0
      : logic.gateRaised ? (logic.gateMoving ? 3 : 4) : (logic.gateMoving ? 1 : 2);
    portENTER_CRITICAL(&safetyMux);
    safetyReading.mq2 = mq2; safetyReading.temperature = temperature; safetyReading.temperatureValid = temperatureValid;
    safetyReading.uptime = uptime; safetyReading.sequence = logic.sequence;
    safetyReading.floatLevel = rawWet ? c.floatWetLevel : 1-c.floatWetLevel;
    safetyReading.floatReady = logic.floatReady; safetyReading.floatWet = logic.floatWet;
    safetyReading.gate = gate; safetyReading.angle = logic.gateAngle; safetyReading.servo = servoHealthy;
    safetyReading.warm = uptime < c.warmupSeconds;
    safetyReading.alarm = logic.sensorAlarm; safetyReading.flood = logic.floodAlarm;
    safetyReading.test = logic.testing; safetyReading.floodTest = logic.floodTesting;
    safetyReading.buzzer = buzzer; safetyReading.silenced = logic.silencing;
    if (command) { safetyApplied = true; safetyRejected = rejected; }
    portEXIT_CRITICAL(&safetyMux);
    vTaskDelay(pdMS_TO_TICKS(25));
  }
}

const char *gateLabel(uint8_t gate) {
  const char *labels[] = {"unknown", "closing", "closed_assumed", "raising", "raised_assumed", "fault"};
  return labels[gate <= 5 ? gate : 0];
}

void lcdTask(void *) {
  bool initialized = false;
  uint32_t retryAt = millis() - 5000;
  for (;;) {
    if (!parkingLcd.ready && millis() - retryAt >= 5000) {
      retryAt = millis(); initialized = parkingLcd.begin();
      if (initialized) Serial.printf("LCD 16x2 online at 0x%02x, SDA%u/SCL%u.\n", parkingLcd.address, parkingLcd.sdaPin, parkingLcd.sclPin);
    }
    SafetyReading r;
    portENTER_CRITICAL(&safetyMux); r = safetyReading; portEXIT_CRITICAL(&safetyMux);
    char line1[24], line2[24];
    const char *state = r.alarm ? (r.flood ? "FIRE + FLOOD" : "FIRE ALERT")
      : r.test ? "FIRE TEST" : r.floodTest ? "FLOOD TEST" : r.flood ? "FLOOD ALERT"
      : !r.temperatureValid ? "TEMP SENSOR ERR" : r.warm ? "MQ2 WARMUP" : "PARKING MONITOR";
    snprintf(line1, sizeof(line1), "%s", state);
    if ((r.alarm || r.test || r.flood) && (millis()/2000)%2) {
      snprintf(line2, sizeof(line2), "%s%s", r.gate == 4 ? "GATE UP* " : r.gate == 3 ? "GATE RAISING " : "GATE CHECK ", r.silenced ? "MUTE" : "");
    } else if (r.temperatureValid) {
      snprintf(line2, sizeof(line2), "T:%4.1f M:%4u", r.temperature, r.mq2);
    } else snprintf(line2, sizeof(line2), "T:ERR M:%4u", r.mq2);
    if (parkingLcd.ready) { parkingLcd.line(0, line1); parkingLcd.line(1, line2); }
    portENTER_CRITICAL(&safetyMux); safetyReading.lcd = parkingLcd.ready; portEXIT_CRITICAL(&safetyMux);
    vTaskDelay(pdMS_TO_TICKS(500));
  }
}

void setupSafety() {
  if (LOCAL_BUZZER_ENABLED) { digitalWrite(BUZZER_PIN, LOW); pinMode(BUZZER_PIN, OUTPUT); }
  else pinMode(BUZZER_PIN, INPUT); // Module must be physically disconnected.
  pinMode(MQ2_ADC_PIN, INPUT); pinMode(FLOAT_PIN, WATER_RED_DIRECT_DEMO ? INPUT : INPUT_PULLUP);
  Serial.printf("Water GPIO42: %s; digital HIGH/LOW only, no analog level measurement.\n",
                WATER_RED_DIRECT_DEMO ? "red-probe direct demo, internal pull-up OFF" : "two-wire float, internal pull-up ON");
  analogReadResolution(12); analogSetPinAttenuation(MQ2_ADC_PIN, ADC_11db);
  loadSafetySettings();
  snprintf(safetyBootId, sizeof(safetyBootId), "%08lx%08lx", static_cast<unsigned long>(esp_random()), static_cast<unsigned long>(esp_random()));
  safetyTaskReady = xTaskCreatePinnedToCore(safetyTask, "parking-safety", 6144, nullptr, 2, nullptr, 1) == pdPASS;
  bool lcdTaskReady = !LOCAL_LCD_ENABLED || xTaskCreatePinnedToCore(lcdTask, "parking-lcd", 4096, nullptr, 1, nullptr, 1) == pdPASS;
  Serial.println(safetyTaskReady ? "PCB v2.1.1: MQ2/DS18B20/water/servo monitoring started; alarms sent through backend Telegram." : "ERROR: safety task could not start.");
  if (!LOCAL_BUZZER_ENABLED) Serial.println("Local buzzer disabled: GPIO40 is input; disconnect buzzer module.");
  if (!LOCAL_LCD_ENABLED) Serial.println("Local LCD disabled: no I2C initialization or LCD task.");
  if (!lcdTaskReady) Serial.println("ERROR: LCD task could not start.");
}

void queueSafetyCommand(JsonDocument &message) {
  String request = message["request_id"] | "";
  const char *action = message["action"] | "";
  uint8_t command = strcmp(action,"test_alarm") == 0 ? 1 : strcmp(action,"silence") == 0 ? 2
    : strcmp(action,"resume") == 0 ? 3 : strcmp(action,"test_flood") == 0 ? 4 : strcmp(action,"reset_gate") == 0 ? 5 : 0;
  if (!safetyTaskReady || !command || request.length() != 32 || safetyRequest.length()) return;
  safetyRequest = request;
  portENTER_CRITICAL(&safetyMux); safetyApplied = false; safetyRejected = false; safetyCommand = command; portEXIT_CRITICAL(&safetyMux);
}

void sendSafetyTelemetry() {
  static uint32_t lastSent = 0, previousSequence = UINT32_MAX;
  static uint8_t previousGate = 255;
  static bool previousAlarm = false, previousFlood = false, previousTest = false, previousFloodTest = false;
  SafetyReading r; bool applied, rejected;
  portENTER_CRITICAL(&safetyMux); r = safetyReading; applied = safetyApplied; rejected = safetyRejected; portEXIT_CRITICAL(&safetyMux);
  if (applied && safetyRequest.length()) {
    JsonDocument ack; ack["type"] = "command_ack"; ack["request_id"] = safetyRequest;
    ack["status"] = rejected ? "rejected" : "applied";
    if (rejected) ack["reason"] = "Float is wet, unsettled, or the flood clear hold is still active";
    String text; serializeJson(ack,text);
    if (webSocket.sendTXT(text)) { safetyRequest = ""; portENTER_CRITICAL(&safetyMux); safetyApplied = false; portEXIT_CRITICAL(&safetyMux); }
  }
  if (millis() - lastSent < 5000 && r.alarm == previousAlarm && r.flood == previousFlood
      && r.test == previousTest && r.floodTest == previousFloodTest && r.gate == previousGate && r.sequence == previousSequence) return;
  lastSent = millis(); previousAlarm = r.alarm; previousFlood = r.flood; previousTest = r.test;
  previousFloodTest = r.floodTest; previousGate = r.gate; previousSequence = r.sequence;
  JsonDocument report;
  report["type"] = "telemetry"; report["config_version"] = safetyVersion; report["hardware_profile"] = "pcb-v2.1.1-float";
  report["uptime_seconds"] = r.uptime; report["mq2_mv"] = r.mq2;
  if (r.temperatureValid) report["temperature_c"] = r.temperature; else report["temperature_c"] = nullptr;
  report["temperature_valid"] = r.temperatureValid; report["float_level"] = r.floatLevel;
  report["float_ready"] = r.floatReady; report["float_wet"] = r.floatWet;
  report["flood_alarm"] = r.flood; report["flood_test"] = r.floodTest;
  report["gate_state"] = gateLabel(r.gate); report["gate_angle"] = r.angle;
  report["servo_ok"] = r.servo;
  if (LOCAL_LCD_ENABLED) report["lcd_ok"] = r.lcd; else report["lcd_ok"] = nullptr;
  if (serverSupportsOutputFlags) {
    report["lcd_enabled"] = LOCAL_LCD_ENABLED;
    report["buzzer_enabled"] = LOCAL_BUZZER_ENABLED;
  }
  report["warming_up"] = r.warm; report["sensor_alarm"] = r.alarm; report["test_alarm"] = r.test;
  report["buzzer_on"] = r.buzzer; report["silenced"] = r.silenced;
  report["alarm_id"] = String(safetyBootId) + "-" + r.sequence;
  report["rssi"] = WiFi.RSSI(); report["free_heap"] = ESP.getFreeHeap();
  String text; serializeJson(report, text); webSocket.sendTXT(text);
}
