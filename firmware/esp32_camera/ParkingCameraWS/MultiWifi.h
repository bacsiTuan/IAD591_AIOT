#pragma once
#include <WiFiManager.h>
#include "esp_wifi.h"
#include "WifiProfiles.h"
#include "MultiWifiPolicy.h"
#if __has_include("wifi-private.h")
#include "wifi-private.h"
#endif

WiFiManager wifiManager;
WifiProfiles wifiProfiles;
char wifiSetupName[32];
constexpr char WIFI_SETUP_PASSWORD[] = "parking123";
constexpr uint8_t WIFI_SETUP_BUTTON = 0;
constexpr uint32_t WIFI_SETUP_HOLD_MS = 3000, WIFI_FALLBACK_MS = 30000;
bool wifiWasConnected = false, wifiButtonPressed = false, wifiButtonHandled = false;
bool manualWifiPortal = false, wifiSaveInProgress = false, wifiPortalWasActive = false;
uint32_t wifiDisconnectedAt = 0, wifiButtonPressedAt = 0, wifiPortalLastUse = 0;
String wifiPortalMenu;
enum class MultiWifiPhase { PauseScan, Scanning, PauseConnect, Connecting, Waiting };
MultiWifiPhase multiWifiPhase = MultiWifiPhase::PauseScan;
uint32_t multiWifiAt = 0;
int16_t savedWifiRssi[WifiProfiles::capacity];
uint8_t attemptedWifi = 0;
int selectedWifi = -1;

String wifiHtmlEscape(String text) {
  text.replace("&", "&amp;"); text.replace("<", "&lt;"); text.replace(">", "&gt;");
  text.replace("\"", "&quot;"); text.replace("'", "&#39;"); return text;
}
void refreshWifiPortalMenu() {
  wifiPortalMenu = "<div><h3>Saved networks (" + String(wifiProfiles.count) + "/5)</h3><ul>";
  for (uint8_t i = 0; i < wifiProfiles.count; ++i) wifiPortalMenu += "<li>" + wifiHtmlEscape(wifiProfiles.entries[i].ssid) + "</li>";
  wifiPortalMenu += "</ul><p>Configure WiFi adds a network without deleting the others. Use the same SSID to update its password. Maximum 5 networks. Only 2.4 GHz WPA/WPA2 Personal or open networks.</p><p>Exit resumes automatic selection. No automatic switching while this setup page is active.</p></div>";
  wifiManager.setCustomMenuHTML(wifiPortalMenu.c_str());
}
void resetMultiWifiCycle() {
  WiFi.setAutoReconnect(false);
  esp_wifi_scan_stop(); WiFi.disconnect(false, false); WiFi.scanDelete();
  selectedWifi = -1; attemptedWifi = 0;
  multiWifiPhase = MultiWifiPhase::PauseScan; multiWifiAt = millis();
}
void printWifiPortal(WiFiManager *) {
  Serial.printf("Wi-Fi setup AP: %s | Password: %s\n", wifiSetupName, WIFI_SETUP_PASSWORD);
  Serial.println("Open http://192.168.4.1; Configure WiFi adds/updates one saved profile. Exit resumes auto switching.");
}
void openWifiPortal(bool manually) {
  if (wifiManager.getConfigPortalActive()) return;
  resetMultiWifiCycle(); delay(200);
  manualWifiPortal = manually; wifiPortalLastUse = millis(); wifiSaveInProgress = false;
  refreshWifiPortalMenu();
  wifiManager.startConfigPortal(wifiSetupName, WIFI_SETUP_PASSWORD);
  wifiPortalWasActive = wifiManager.getConfigPortalActive();
}
void prepareWifiSave() {
  wifiSaveInProgress = true; wifiPortalLastUse = millis();
  WiFi.setAutoReconnect(false); esp_wifi_scan_stop(); WiFi.disconnect(false, false); delay(200);
  // These are the submitted fields, never logs or URLs. Save even if that AP is not present now.
  if (wifiManager.server) {
    String ssid = wifiManager.server->arg("s"), password = wifiManager.server->arg("p");
    if (!ssid.length()) ssid = wifiManager.getWiFiSSID(true);
    bool saved = wifiProfiles.upsert(ssid, password);
    Serial.println(saved ? "Wi-Fi profile stored in multi-network NVS; other profiles preserved."
                         : "Wi-Fi profile NOT stored: invalid credentials, full list or NVS write failure.");
    refreshWifiPortalMenu();
  }
}
void setupWifiPortal() {
  pinMode(WIFI_SETUP_BUTTON, INPUT_PULLUP);
  WiFi.mode(WIFI_STA); WiFi.setSleep(false); WiFi.setAutoReconnect(false);
  wifiManager.setDebugOutput(false);
  wifiManager.setShowPassword(false); wifiManager.setShowInfoErase(false);
  wifiManager.setShowInfoUpdate(false);
  wifiManager.setTitle("Parking Camera Multi-WiFi");
  wifiManager.setConfigPortalBlocking(false); wifiManager.setConfigPortalTimeout(0);
  wifiManager.setConnectTimeout(15); wifiManager.setSaveConnectTimeout(15);
  wifiManager.setCleanConnect(true); wifiManager.setPreSaveConfigCallback(prepareWifiSave);
  wifiManager.setAPCallback(printWifiPortal);
  const char *menu[] = {"custom", "wifi", "info", "exit"};
  wifiManager.setMenu(menu, 4);
  snprintf(wifiSetupName, sizeof(wifiSetupName), "ParkingCam-Setup-%06X", static_cast<unsigned>(ESP.getEfuseMac() & 0xFFFFFF));
  wifiProfiles.load();
  // Import the legacy SDK profile once. Never overwrite a newer password in our list.
  String savedSsid = wifiManager.getWiFiSSID(true), savedPassword = wifiManager.getWiFiPass(true);
  if (savedSsid.length()) wifiProfiles.addIfMissing(savedSsid, savedPassword);
#if __has_include("wifi-private.h")
  seedPrivateWifiProfiles(wifiProfiles);
#endif
  WiFi.persistent(false); resetMultiWifiCycle(); wifiDisconnectedAt = millis();
  Serial.printf("Multi-WiFi: %u saved networks; hold BOOT 3s to add/update.\n", wifiProfiles.count);
  for (uint8_t i = 0; i < wifiProfiles.count; ++i) Serial.printf("Saved Wi-Fi: %s\n", wifiProfiles.entries[i].ssid.c_str());
}
void tryNextSavedWifi() {
  selectedWifi = chooseSavedWifi(savedWifiRssi, wifiProfiles.count, attemptedWifi, wifiProfiles.find(wifiProfiles.preferred));
  WiFi.setAutoReconnect(false); WiFi.disconnect(false, false);
  multiWifiAt = millis();
  if (selectedWifi < 0) { multiWifiPhase = MultiWifiPhase::Waiting; return; }
  attemptedWifi |= 1U << selectedWifi;
  // Yield after disconnect before begin(): no configuration changes on a connecting STA.
  multiWifiPhase = MultiWifiPhase::PauseConnect;
}
void processSavedWifi() {
  uint32_t now = millis();
  if (multiWifiPhase == MultiWifiPhase::PauseScan && now - multiWifiAt >= 250) {
    for (uint8_t i = 0; i < WifiProfiles::capacity; ++i) savedWifiRssi[i] = -128;
    attemptedWifi = 0;
    int result = WiFi.scanNetworks(true, true);
    multiWifiAt = now;
    multiWifiPhase = result == WIFI_SCAN_FAILED ? MultiWifiPhase::Waiting : MultiWifiPhase::Scanning;
  } else if (multiWifiPhase == MultiWifiPhase::Scanning) {
    int count = WiFi.scanComplete();
    if (count >= 0) {
      for (int i = 0; i < count; ++i) {
        int saved = wifiProfiles.find(WiFi.SSID(i));
        if (saved >= 0 && WiFi.RSSI(i) > savedWifiRssi[saved]) savedWifiRssi[saved] = WiFi.RSSI(i);
      }
      WiFi.scanDelete(); tryNextSavedWifi();
    } else if (count == WIFI_SCAN_FAILED || now - multiWifiAt >= 15000) {
      esp_wifi_scan_stop(); WiFi.scanDelete(); multiWifiPhase = MultiWifiPhase::Waiting; multiWifiAt = now;
    }
  } else if (multiWifiPhase == MultiWifiPhase::PauseConnect && now - multiWifiAt >= 250) {
    const SavedWifi &network = wifiProfiles.entries[selectedWifi];
    WiFi.persistent(false); WiFi.setAutoReconnect(false);
    Serial.printf("Multi-WiFi trying: %s\n", network.ssid.c_str());
    WiFi.begin(network.ssid.c_str(), network.password.c_str());
    multiWifiPhase = MultiWifiPhase::Connecting; multiWifiAt = now;
  } else if (multiWifiPhase == MultiWifiPhase::Connecting && now - multiWifiAt >= 15000) {
    Serial.println("Wi-Fi attempt timed out; trying next visible saved network."); tryNextSavedWifi();
  } else if (multiWifiPhase == MultiWifiPhase::Waiting) {
    if (now - wifiDisconnectedAt >= WIFI_FALLBACK_MS) openWifiPortal(false);
    else if (now - multiWifiAt >= 5000) resetMultiWifiCycle();
  }
}
void processWifiPortal() {
  uint32_t now = millis();
  if (digitalRead(WIFI_SETUP_BUTTON) == LOW) {
    if (!wifiButtonPressed) { wifiButtonPressed = true; wifiButtonPressedAt = now; }
    if (!wifiButtonHandled && now - wifiButtonPressedAt >= WIFI_SETUP_HOLD_MS) {
      wifiButtonHandled = true; openWifiPortal(true);
    }
  } else { wifiButtonPressed = false; wifiButtonHandled = false; }

  // WiFiManager is the sole connection owner while setup is running.
  wifiManager.process();
  if (wifiSaveInProgress) { wifiSaveInProgress = false; wifiPortalLastUse = millis(); }
  bool portal = wifiManager.getConfigPortalActive();
  if (portal) {
    bool client = WiFi.softAPgetStationNum() > 0;
    if (client) wifiPortalLastUse = millis();
    if (automaticPortalExpired(millis(), wifiPortalLastUse, manualWifiPortal, client, wifiSaveInProgress)) {
      wifiManager.stopConfigPortal(); portal = false;
      Serial.println("Idle fallback setup closed; retrying saved networks.");
    }
  }
  if (wifiPortalWasActive && !portal) {
    manualWifiPortal = false;
    if (WiFi.status() != WL_CONNECTED) { resetMultiWifiCycle(); wifiDisconnectedAt = millis(); }
  }
  wifiPortalWasActive = portal;
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiWasConnected) {
      String ssid = WiFi.SSID(); wifiProfiles.rememberSuccess(ssid);
      Serial.printf("Wi-Fi connected: %s | IP: %s | saved=%u\n", ssid.c_str(), WiFi.localIP().toString().c_str(), wifiProfiles.count);
      WiFi.setSleep(false); WiFi.setAutoReconnect(false);
      if (WS_TLS) configTime(0, 0, "pool.ntp.org", "time.google.com");
    }
    wifiWasConnected = true; wifiDisconnectedAt = millis(); return;
  }
  if (wifiWasConnected) {
    wifiWasConnected = false; wifiDisconnectedAt = millis();
    if (socketStarted) webSocket.disconnect();
    if (!portal) resetMultiWifiCycle();
    Serial.println("Wi-Fi lost. Selecting another visible saved network.");
  }
  if (portal) return;
  processSavedWifi();
}
