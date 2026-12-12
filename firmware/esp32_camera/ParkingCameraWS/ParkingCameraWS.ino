/* ESP32-S3 N16R8: server command -> fresh JPEG -> same authenticated WS/WSS socket.
 * Arduino IDE: ESP32S3 Dev Module, Flash 16 MB, OPI PSRAM, USB CDC On Boot enabled.
 * Libraries: WebSockets (Links2004), ArduinoJson 7, WiFiManager, OneWire, DallasTemperature.
 * Setup, protocol and TLS: ../../../docs/camera-websocket.md
 */
#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <WiFiManager.h>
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
#include "DemoSafety.h"
WiFiManager wifiManager;
char wifiSetupName[32];
constexpr char WIFI_SETUP_PASSWORD[] = "parking123";
constexpr uint8_t WIFI_SETUP_BUTTON = 0;  // BOOT on the ESP32-S3 carrier.
constexpr uint32_t WIFI_SETUP_HOLD_MS = 3000;
constexpr uint32_t WIFI_FALLBACK_MS = 30000;
String authHeaders;
String socketPath;
String activeRequest;
bool captureRequested = false;
bool configured = false;
bool cameraReady = false;
bool socketStarted = false;
uint32_t lastHeartbeat = 0;
uint32_t lastServerMessage = 0;
uint32_t wifiDisconnectedAt = 0;
uint32_t wifiButtonPressedAt = 0;
bool wifiWasConnected = false;
bool wifiButtonPressed = false;
bool wifiButtonHandled = false;
bool manualWifiPortal = false;
size_t maxImageBytes = 10U * 1024U * 1024U;

void printWifiPortal(WiFiManager *) {
  Serial.printf("Wi-Fi setup AP: %s | Password: %s\n", wifiSetupName, WIFI_SETUP_PASSWORD);
  Serial.println("Connect a phone/laptop, then open http://192.168.4.1 and choose Configure WiFi.");
}

void openWifiPortal(bool manually) {
  if (wifiManager.getConfigPortalActive()) return;
  manualWifiPortal = manually;
  // A pending STA attempt prevents esp_wifi_set_config() from accepting new credentials.
  // Keep the portal as the sole connection owner until a save succeeds.
  WiFi.setAutoReconnect(false);
  WiFi.disconnect(false, false); // Preserve the saved network in NVS.
  delay(200);
  wifiManager.startConfigPortal(wifiSetupName, WIFI_SETUP_PASSWORD);
}

void prepareWifiSave() {
  // Called before WiFiManager processes the new form credentials. Stop the old
  // attempt first; never print the submitted SSID password.
  WiFi.setAutoReconnect(false);
  WiFi.disconnect(false, false);
  delay(200);
  Serial.println("Applying Wi-Fi settings; old connection attempt stopped.");
}

void setupWifiPortal() {
  pinMode(WIFI_SETUP_BUTTON, INPUT_PULLUP);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(false);
  snprintf(wifiSetupName, sizeof(wifiSetupName), "ParkingCam-Setup-%06X",
           static_cast<unsigned>(ESP.getEfuseMac() & 0xFFFFFF));
  wifiManager.setDebugOutput(false);  // Do not log saved router credentials.
  wifiManager.setTitle("Parking Camera Wi-Fi");
  wifiManager.setConfigPortalBlocking(false);
  wifiManager.setConfigPortalTimeout(0);  // Stay available until configured.
  wifiManager.setConnectTimeout(15);
  wifiManager.setSaveConnectTimeout(15);
  wifiManager.setCleanConnect(true);
  wifiManager.setPreSaveConfigCallback(prepareWifiSave);
  wifiManager.setAPCallback(printWifiPortal);
  Serial.println("Trying saved Wi-Fi. Hold BOOT for 3 seconds while running to change networks.");
  // Connects with NVS credentials, or opens a nonblocking AP portal on failure.
  wifiManager.autoConnect(wifiSetupName, WIFI_SETUP_PASSWORD);
  wifiDisconnectedAt = millis();
}

void processWifiPortal() {
  const uint32_t now = millis();
  if (digitalRead(WIFI_SETUP_BUTTON) == LOW) {
    if (!wifiButtonPressed) {
      wifiButtonPressed = true;
      wifiButtonPressedAt = now;
    }
    if (!wifiButtonHandled && now - wifiButtonPressedAt >= WIFI_SETUP_HOLD_MS) {
      wifiButtonHandled = true;
      openWifiPortal(true);
    }
  } else {
    wifiButtonPressed = false;
    wifiButtonHandled = false;
  }
  wifiManager.process();  // Serve DNS/HTTP while the main application keeps running.
  if (!wifiManager.getConfigPortalActive()) manualWifiPortal = false;

  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiWasConnected) {
      if (wifiManager.getConfigPortalActive() && !manualWifiPortal) wifiManager.stopConfigPortal();
      Serial.print("Wi-Fi connected. IP: "); Serial.println(WiFi.localIP());
      WiFi.setSleep(false);
      WiFi.setAutoReconnect(true); // Driver recovery only after a successful connection.
      if (WS_TLS) configTime(0, 0, "pool.ntp.org", "time.google.com");
    }
    wifiWasConnected = true;
    wifiDisconnectedAt = now;
    return;
  }
  if (wifiWasConnected) {
    wifiWasConnected = false;
    wifiDisconnectedAt = now;
    if (socketStarted) webSocket.disconnect();
    Serial.println("Wi-Fi lost. Retrying; setup AP opens after 30 seconds offline.");
  }
  if (!wifiManager.getConfigPortalActive() && now - wifiDisconnectedAt >= WIFI_FALLBACK_MS) {
    openWifiPortal(false);
  }
  // Do not enable STA or call reconnect() while the configuration portal is open.
  // AP client count can briefly be zero during Save; it is not a safe idle signal.
  // WiFiManager alone applies a saved form, keeping the setup AP responsive.
}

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
    safetyRequest = "";
    activeRequest = "";
    captureRequested = false;
    Serial.printf("[%lu] WS disconnected (Wi-Fi=%d, RSSI=%d dBm)",
                  millis(), WiFi.status(), WiFi.RSSI());
    if (payload && length) Serial.printf(": %.*s", static_cast<int>(min(length, size_t(120))), payload);
    Serial.println("; retrying automatically.");
  } else if (type == WStype_CONNECTED) {
    lastHeartbeat = millis();
    lastServerMessage = lastHeartbeat;
    Serial.printf("[%lu] WS connected.\n", millis());
    if (safetyTaskReady) webSocket.sendTXT("{\"type\":\"hello\",\"safety_version\":2}");
  } else if (type == WStype_TEXT) {
    JsonDocument message;
    if (deserializeJson(message, payload, length)) return;
    lastServerMessage = millis();
    const char *kind = message["type"] | "";
    if (strcmp(kind, "device_config") == 0) {
      configureSafety(message);
    } else if (strcmp(kind, "device_command") == 0) {
      queueSafetyCommand(message);
    } else if (strcmp(kind, "ready") == 0) {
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
  } else if (type == WStype_ERROR) {
    Serial.printf("[%lu] WS error event (%u bytes).\n", millis(), static_cast<unsigned>(length));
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
  // Conservative single-shot timing for this S3 carrier; keep the 4:3 aspect ratio.
  config.xclk_freq_hz = 10000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_UXGA; // 1600x1200, full 4:3 image for plate detail.
  config.jpeg_quality = 14;
  config.fb_count = 1;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x; verify CAM carrier pin map and power.\n", err);
    return false;
  }
  sensor_t *sensor = esp_camera_sensor_get();
  // OV3660 in the current overhead mount: normal text with H=0, V=1.
  // Apply at the sensor so stored JPEGs, AI input and the dashboard share one orientation.
  if (!sensor || !sensor->set_hmirror || !sensor->set_vflip) {
    Serial.println("Camera orientation control unavailable.");
    esp_camera_deinit();
    return false;
  }
  const int originalMirror = sensor->status.hmirror;
  const int originalFlip = sensor->status.vflip;
  if (sensor->set_hmirror(sensor, 0) != 0 || sensor->set_vflip(sensor, 1) != 0) {
    Serial.println("Camera orientation could not be applied.");
    esp_camera_deinit();
    return false;
  }
  Serial.printf("Camera orientation: driver H=%d V=%d -> H=%u V=%u\n",
                originalMirror, originalFlip, sensor->status.hmirror, sensor->status.vflip);
  Serial.printf("Camera PID=0x%04x; XCLK=10MHz; JPEG=1600x1200 Q14; single WHEN_EMPTY buffer; PSRAM=%u bytes\n",
                sensor ? sensor->id.PID : 0, static_cast<unsigned>(ESP.getPsramSize()));
  delay(250); // Allow the sensor's initial exposure/white-balance configuration to settle.
  return true;
}

uint32_t jpegCrc32(const uint8_t *data, size_t length) {
  uint32_t crc = 0xffffffffU;
  for (size_t i = 0; i < length; ++i) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; ++bit) crc = (crc >> 1) ^ (0xedb88320U & (0U - (crc & 1U)));
  }
  return ~crc;
}

void captureAndSend() {
  captureRequested = false;
  sendDeviceMessage("capture_started", activeRequest);
  if (!cameraReady) {
    sendDeviceMessage("capture_error", activeRequest);
    return;
  }
  // Discard the buffered frame so the uploaded image was captured after the command.
  camera_fb_t *frame = esp_camera_fb_get();
  if (frame) esp_camera_fb_return(frame);
  frame = esp_camera_fb_get();
  if (!frame || frame->format != PIXFORMAT_JPEG || frame->len > maxImageBytes || frame->len < 4
      || frame->buf[0] != 0xff || frame->buf[1] != 0xd8
      || frame->buf[frame->len-2] != 0xff || frame->buf[frame->len-1] != 0xd9) {
    if (frame) esp_camera_fb_return(frame);
    sendDeviceMessage("capture_error", activeRequest);
    Serial.println("Capture failed: invalid JPEG markers or image exceeds server size limit.");
    // Keep activeRequest until capture_result arrives, preventing overlapping commands.
    return;
  }
  uint32_t crc = jpegCrc32(frame->buf, frame->len);
  Serial.printf("Uploading JPEG: %u bytes, CRC32=%08lx\n", static_cast<unsigned>(frame->len), static_cast<unsigned long>(crc));
  bool sent = webSocket.sendBIN(frame->buf, frame->len);
  if (jpegCrc32(frame->buf, frame->len) != crc) Serial.println("WARNING: camera buffer changed during upload.");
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
  setupSafety();  // Starts before Wi-Fi/WS/camera initialization and survives their failures.
  // Keep Wi-Fi setup accessible even if the camera or server configuration is invalid.
  setupWifiPortal();
  if (!CAMERA_WS_TOKEN[0] || (WS_TLS && strlen(WS_ROOT_CA) < 100)) {
    Serial.println("Fill CAMERA_WS_TOKEN and trusted root CA in config.h first.");
    return;
  }
  cameraReady = initCamera(); // Keep WS safety controls alive even if imaging cannot initialize.
  // setExtraHeaders() appends CRLF itself. A trailing CRLF here would end the
  // HTTP headers early and make the remaining User-Agent header an invalid WS frame.
  authHeaders = String("X-Camera-Token: ") + CAMERA_WS_TOKEN;
  socketPath = String(WS_BASE_PATH) + "/api/cameras/" + CAMERA_ID + "/ws";
  webSocket.onEvent(onSocketEvent);
  webSocket.setReconnectInterval(5000);
  configured = true;
  Serial.println(cameraReady ? "Camera initialized. Configure Wi-Fi if needed; WSS also waits for NTP time."
                             : "Camera unavailable; Wi-Fi setup and local safety monitoring remain active.");
}

void loop() {
  processWifiPortal();
  if (!configured) { delay(5); return; }
  if (WiFi.status() != WL_CONNECTED) {
    delay(10);
    return;
  }
  if (!socketStarted) {
    if (WS_TLS && time(nullptr) < 1700000000) { delay(20); return; }
    if (WS_TLS) webSocket.beginSslWithCA(WS_HOST, WS_PORT, socketPath.c_str(), WS_ROOT_CA, "");
    else webSocket.begin(WS_HOST, WS_PORT, socketPath.c_str(), "");
    webSocket.setExtraHeaders(authHeaders.c_str());
    // Use the backend's JSON ping/pong heartbeat as the single liveness check;
    // protocol pings from the server are still answered automatically.
    webSocket.disableHeartbeat();
    socketStarted = true;
  }
  webSocket.loop();
  if (webSocket.isConnected() && safetyTaskReady) sendSafetyTelemetry();
  if (captureRequested && webSocket.isConnected()) captureAndSend();
  if (webSocket.isConnected() && millis() - lastHeartbeat > 15000) {
    lastHeartbeat = millis();
    if (!webSocket.sendTXT("{\"type\":\"ping\"}")) webSocket.disconnect();
  }
  if (webSocket.isConnected() && millis() - lastServerMessage > 45000) {
    Serial.println("No server reply for 45 seconds; reconnecting WS.");
    webSocket.disconnect();
  }
  delay(2);
}
