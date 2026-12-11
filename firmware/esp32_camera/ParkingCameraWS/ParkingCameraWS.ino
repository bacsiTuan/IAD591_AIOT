/* ESP32-S3 N16R8: server command -> fresh JPEG -> same authenticated WS/WSS socket.
 * Arduino IDE: ESP32S3 Dev Module, Flash 16 MB, OPI PSRAM, USB CDC On Boot enabled.
 * Libraries: WebSockets by Markus Sattler (Links2004), ArduinoJson 7.
 * Setup, protocol and TLS: ../../../docs/camera-websocket.md
 */
#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <WebSocketsClient.h>
#include <time.h>
#include "esp_camera.h"

#if !defined(CONFIG_IDF_TARGET_ESP32S3)
#error "Select ESP32S3 Dev Module, not ESP32 Dev Module"
#endif

#if __has_include("config.h")
#include "config.h"
#else
#include "config.example.h"
#endif

WebSocketsClient webSocket;
String authHeaders;
String socketPath;
String activeRequest;
bool captureRequested = false;
bool configured = false;
bool socketStarted = false;
uint32_t lastHeartbeat = 0;
uint32_t lastWifiRetry = 0;
size_t maxImageBytes = 10U * 1024U * 1024U;

void sendDeviceMessage(const char *type, const String &requestId) {
  JsonDocument message;
  message["type"] = type;
  message["request_id"] = requestId;
  String text;
  serializeJson(message, text);
  webSocket.sendTXT(text);
}

void onSocketEvent(WStype_t type, uint8_t *payload, size_t length) {
  if (type == WStype_DISCONNECTED) {
    activeRequest = "";
    captureRequested = false;
    Serial.println("WS disconnected; retrying automatically.");
  } else if (type == WStype_CONNECTED) {
    lastHeartbeat = millis();
    Serial.println("WS connected.");
  } else if (type == WStype_TEXT) {
    JsonDocument message;
    if (deserializeJson(message, payload, length)) return;
    const char *kind = message["type"] | "";
    if (strcmp(kind, "ready") == 0) {
      maxImageBytes = message["max_image_bytes"] | maxImageBytes;
      Serial.println("Server ready. Waiting for a capture command.");
    } else if (strcmp(kind, "capture") == 0) {
      String requestId = message["request_id"] | "";
      if (requestId.length() != 32 || activeRequest.length()) return;
      activeRequest = requestId;
      captureRequested = true;  // Run camera code outside the WebSocket callback.
    } else if (strcmp(kind, "capture_result") == 0) {
      String requestId = message["request_id"] | "";
      if (requestId != activeRequest) return;
      const char *status = message["status"] | "unknown";
      Serial.printf("Capture %s: %s\n", activeRequest.c_str(), status);
      activeRequest = "";
    } else if (strcmp(kind, "processing") == 0) {
      Serial.println("JPEG received by server; AI analysis in progress.");
    }
  }
}

bool initCamera() {
  if (!psramFound()) {
    Serial.println("PSRAM missing: select OPI PSRAM for N16R8.");
    return false;
  }
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = CAM_D0; config.pin_d1 = CAM_D1;
  config.pin_d2 = CAM_D2; config.pin_d3 = CAM_D3;
  config.pin_d4 = CAM_D4; config.pin_d5 = CAM_D5;
  config.pin_d6 = CAM_D6; config.pin_d7 = CAM_D7;
  config.pin_xclk = CAM_XCLK; config.pin_pclk = CAM_PCLK;
  config.pin_vsync = CAM_VSYNC; config.pin_href = CAM_HREF;
  config.pin_sccb_sda = CAM_SDA; config.pin_sccb_scl = CAM_SCL;
  config.pin_pwdn = CAM_PWDN; config.pin_reset = CAM_RESET;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_SVGA;
  config.jpeg_quality = 12;
  config.fb_count = 1;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;
  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x; verify CAM carrier pin map and power.\n", err);
    return false;
  }
  return true;
}

void captureAndSend() {
  captureRequested = false;
  sendDeviceMessage("capture_started", activeRequest);
  // Discard the buffered frame so the uploaded image was captured after the command.
  camera_fb_t *frame = esp_camera_fb_get();
  if (frame) esp_camera_fb_return(frame);
  frame = esp_camera_fb_get();
  if (!frame || frame->format != PIXFORMAT_JPEG || frame->len > maxImageBytes) {
    if (frame) esp_camera_fb_return(frame);
    sendDeviceMessage("capture_error", activeRequest);
    Serial.println("Capture failed or JPEG exceeds server size limit.");
    // Keep activeRequest until capture_result arrives, preventing overlapping commands.
    return;
  }
  Serial.printf("Uploading JPEG: %u bytes\n", static_cast<unsigned>(frame->len));
  bool sent = webSocket.sendBIN(frame->buf, frame->len);
  esp_camera_fb_return(frame);
  if (!sent) {
    Serial.println("Upload failed; reconnecting. No automatic replay of old frames.");
    webSocket.disconnect();
    activeRequest = "";
  }
}

void setup() {
  Serial.begin(115200);
  delay(500);
  if (!WIFI_SSID[0] || !CAMERA_WS_TOKEN[0] || (WS_TLS && strlen(WS_ROOT_CA) < 100)) {
    Serial.println("Fill Wi-Fi, CAMERA_WS_TOKEN and trusted root CA in config.h first.");
    return;
  }
  if (!initCamera()) return;
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  if (WS_TLS) configTime(0, 0, "pool.ntp.org", "time.google.com");
  authHeaders = String("X-Camera-Token: ") + CAMERA_WS_TOKEN + "\r\n";
  socketPath = String(WS_BASE_PATH) + "/api/cameras/" + CAMERA_ID + "/ws";
  webSocket.onEvent(onSocketEvent);
  webSocket.setReconnectInterval(5000);
  webSocket.enableHeartbeat(15000, 5000, 2);
  configured = true;
  Serial.println("Camera initialized. Connecting to Wi-Fi; WSS also waits for NTP time.");
}

void loop() {
  if (!configured) { delay(1000); return; }
  if (WiFi.status() != WL_CONNECTED) {
    if (millis() - lastWifiRetry > 10000) {
      lastWifiRetry = millis();
      WiFi.reconnect();
    }
    delay(10);
    return;
  }
  if (!socketStarted) {
    if (WS_TLS && time(nullptr) < 1700000000) { delay(20); return; }
    if (WS_TLS) webSocket.beginSslWithCA(WS_HOST, WS_PORT, socketPath.c_str(), WS_ROOT_CA, "");
    else webSocket.begin(WS_HOST, WS_PORT, socketPath.c_str(), "");
    webSocket.setExtraHeaders(authHeaders.c_str());
    socketStarted = true;
  }
  webSocket.loop();
  if (captureRequested && webSocket.isConnected()) captureAndSend();
  if (webSocket.isConnected() && millis() - lastHeartbeat > 15000) {
    lastHeartbeat = millis();
    webSocket.sendTXT("{\"type\":\"ping\"}");
  }
  delay(2);
}
