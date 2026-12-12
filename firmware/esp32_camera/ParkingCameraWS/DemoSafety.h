#pragma once
#include <Preferences.h>
#include "esp_timer.h"
#include "SafetyLogic.h"

// ADC1 pins, unused by the existing S3-EYE camera mapping. AO needs a 1:1 divider.
constexpr int MQ2_ADC_PIN = 1, MQ135_ADC_PIN = 2, BUZZER_PIN = 21;
constexpr bool freeCameraPin(int pin) {
  return pin != CAM_SDA && pin != CAM_SCL && pin != CAM_XCLK && pin != CAM_PCLK
    && pin != CAM_VSYNC && pin != CAM_HREF && pin != CAM_PWDN && pin != CAM_RESET
    && pin != CAM_D0 && pin != CAM_D1 && pin != CAM_D2 && pin != CAM_D3
    && pin != CAM_D4 && pin != CAM_D5 && pin != CAM_D6 && pin != CAM_D7;
}
static_assert(freeCameraPin(MQ2_ADC_PIN) && freeCameraPin(MQ135_ADC_PIN) && freeCameraPin(BUZZER_PIN), "Sensor/buzzer GPIO conflicts with camera. Change DemoSafety.h wiring first.");
portMUX_TYPE safetyMux = portMUX_INITIALIZER_UNLOCKED;
SafetySettings safetySettings;
struct SafetyReading {
  uint16_t mq2 = 0, mq135 = 0;
  uint32_t uptime = 0, sequence = 0;
  bool warm = true, alarm = false, test = false, buzzer = false, silenced = false;
} safetyReading;
uint8_t safetyCommand = 0;
bool safetyApplied = false;
String safetyRequest;
String safetyVersion;
char safetyBootId[17];
bool safetyTaskReady = false;

void loadSafetySettings() {
  Preferences preferences;
  if (!preferences.begin("parking-safety", true)) return;
  safetySettings.mq2Threshold = preferences.getUShort("mq2", 1500);
  safetySettings.mq135Threshold = preferences.getUShort("mq135", 1500);
  safetySettings.hysteresis = preferences.getUShort("hysteresis", 150);
  safetySettings.warmupSeconds = preferences.getUInt("warmup", 120);
  safetySettings.triggerMs = preferences.getUInt("trigger", 3000);
  safetySettings.clearMs = preferences.getUInt("clear", 10000);
  safetyVersion = preferences.getString("version", "");
  preferences.end();
}

void configureSafety(JsonDocument &message) {
  String version = message["version"] | "";
  if (version.length() != 32 || version == safetyVersion) return;
  JsonObject c = message["settings"];
  SafetySettings next;
  next.mq2Threshold = c["mq2_threshold_mv"] | 1500;
  next.mq135Threshold = c["mq135_threshold_mv"] | 1500;
  next.hysteresis = c["hysteresis_mv"] | 150;
  next.warmupSeconds = c["warmup_seconds"] | 120;
  next.triggerMs = (c["trigger_seconds"] | 3U) * 1000;
  next.clearMs = (c["clear_seconds"] | 10U) * 1000;
  if (next.mq2Threshold < 100 || next.mq2Threshold > 2400 || next.mq135Threshold < 100 || next.mq135Threshold > 2400
      || next.hysteresis < 20 || next.hysteresis > 500 || next.hysteresis >= min(next.mq2Threshold, next.mq135Threshold)
      || next.warmupSeconds < 30 || next.warmupSeconds > 3600 || next.triggerMs < 1000 || next.triggerMs > 30000
      || next.clearMs < 3000 || next.clearMs > 120000) return;
  portENTER_CRITICAL(&safetyMux); safetySettings = next; portEXIT_CRITICAL(&safetyMux);
  safetyVersion = version;
  Preferences p;
  if (p.begin("parking-safety", false)) {
    p.putUShort("mq2", next.mq2Threshold); p.putUShort("mq135", next.mq135Threshold);
    p.putUShort("hysteresis", next.hysteresis); p.putUInt("warmup", next.warmupSeconds);
    p.putUInt("trigger", next.triggerMs); p.putUInt("clear", next.clearMs);
    p.putString("version", version); p.end();
  }
  Serial.println("Safety thresholds updated and saved locally.");
}

void safetyTask(void *) {
  SafetyLogic logic;
  uint32_t lastSample = millis() - 500;
  uint16_t mq2 = 0, mq135 = 0;
  for (;;) {
    uint32_t now = millis();
    SafetySettings config;
    uint8_t command;
    portENTER_CRITICAL(&safetyMux);
    config = safetySettings; command = safetyCommand; safetyCommand = 0;
    portEXIT_CRITICAL(&safetyMux);
    if (command == 1) logic.test(now);
    if (command == 2) logic.silence(now);
    if (command == 3) logic.resume();
    uint32_t uptime = esp_timer_get_time() / 1000000ULL;
    if (now - lastSample >= 500) {
      lastSample = now;
      uint32_t sum2 = 0, sum135 = 0;
      for (int i = 0; i < 8; ++i) {
        // Core 4 returns signed millivolts; do not turn a negative read error into uint overflow.
        int32_t value2 = analogReadMilliVolts(MQ2_ADC_PIN), value135 = analogReadMilliVolts(MQ135_ADC_PIN);
        sum2 += constrain(value2, 0, 3300); sum135 += constrain(value135, 0, 3300);
      }
      mq2 = sum2 / 8; mq135 = sum135 / 8;
    }
    logic.sample(now, mq2, mq135, uptime >= config.warmupSeconds, config);
    bool buzzer = logic.audible(now);
    digitalWrite(BUZZER_PIN, buzzer ? HIGH : LOW); // Active TMB12A05 via NPN; no camera LEDC timer sharing.
    portENTER_CRITICAL(&safetyMux);
    safetyReading.mq2 = mq2; safetyReading.mq135 = mq135; safetyReading.uptime = uptime;
    safetyReading.sequence = logic.sequence; safetyReading.warm = uptime < config.warmupSeconds;
    safetyReading.alarm = logic.sensorAlarm; safetyReading.test = logic.testing;
    safetyReading.buzzer = buzzer; safetyReading.silenced = logic.silencing;
    if (command) safetyApplied = true;
    portEXIT_CRITICAL(&safetyMux);
    vTaskDelay(pdMS_TO_TICKS(25));
  }
}

void setupSafety() {
  pinMode(BUZZER_PIN, OUTPUT); digitalWrite(BUZZER_PIN, LOW);
  pinMode(MQ2_ADC_PIN, INPUT); pinMode(MQ135_ADC_PIN, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(MQ2_ADC_PIN, ADC_11db);
  analogSetPinAttenuation(MQ135_ADC_PIN, ADC_11db);
  loadSafetySettings();
  snprintf(safetyBootId, sizeof(safetyBootId), "%08lx%08lx", static_cast<unsigned long>(esp_random()), static_cast<unsigned long>(esp_random()));
  safetyTaskReady = xTaskCreatePinnedToCore(safetyTask, "parking-safety", 4096, nullptr, 2, nullptr, 1) == pdPASS;
  Serial.println(safetyTaskReady ? "MQ sensors and local buzzer started. Warm-up active." : "ERROR: safety task could not start.");
}

void queueSafetyCommand(JsonDocument &message) {
  String request = message["request_id"] | "";
  const char *action = message["action"] | "";
  uint8_t command = strcmp(action,"test_alarm") == 0 ? 1 : strcmp(action,"silence") == 0 ? 2 : strcmp(action,"resume") == 0 ? 3 : 0;
  if (!safetyTaskReady || !command || request.length() != 32 || safetyRequest.length()) return;
  safetyRequest = request;
  portENTER_CRITICAL(&safetyMux); safetyApplied = false; safetyCommand = command; portEXIT_CRITICAL(&safetyMux);
}

void sendSafetyTelemetry() {
  static uint32_t lastSent = 0;
  static bool previousAlarm = false, previousTest = false;
  SafetyReading reading;
  bool applied;
  portENTER_CRITICAL(&safetyMux); reading = safetyReading; applied = safetyApplied; portEXIT_CRITICAL(&safetyMux);
  if (applied && safetyRequest.length()) {
    JsonDocument ack; ack["type"] = "command_ack"; ack["request_id"] = safetyRequest; ack["status"] = "applied";
    String text; serializeJson(ack,text);
    if (webSocket.sendTXT(text)) { safetyRequest = ""; portENTER_CRITICAL(&safetyMux); safetyApplied = false; portEXIT_CRITICAL(&safetyMux); }
  }
  if (millis() - lastSent < 5000 && reading.alarm == previousAlarm && reading.test == previousTest) return;
  lastSent = millis(); previousAlarm = reading.alarm; previousTest = reading.test;
  JsonDocument report;
  report["type"] = "telemetry"; report["config_version"] = safetyVersion;
  report["uptime_seconds"] = reading.uptime; report["mq2_mv"] = reading.mq2; report["mq135_mv"] = reading.mq135;
  report["warming_up"] = reading.warm; report["sensor_alarm"] = reading.alarm; report["test_alarm"] = reading.test;
  report["buzzer_on"] = reading.buzzer; report["silenced"] = reading.silenced;
  report["alarm_id"] = String(safetyBootId) + "-" + reading.sequence;
  report["rssi"] = WiFi.RSSI(); report["free_heap"] = ESP.getFreeHeap();
  String text; serializeJson(report, text); webSocket.sendTXT(text);
}
