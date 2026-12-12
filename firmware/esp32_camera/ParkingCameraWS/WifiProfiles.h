#pragma once
#include <Preferences.h>
#include <ArduinoJson.h>

struct SavedWifi { String ssid, password; };
class WifiProfiles {
 public:
  static constexpr uint8_t capacity = 5;
  SavedWifi entries[capacity];
  uint8_t count = 0;
  String preferred;
  int find(const String &ssid) const {
    for (uint8_t i = 0; i < count; ++i) if (entries[i].ssid == ssid) return i;
    return -1;
  }
  static bool valid(const String &ssid, const String &password) {
    if (!ssid.length() || ssid.length() > 32) return false;
    size_t n = password.length();
    if (n == 0 || (n >= 8 && n <= 63)) return true;
    if (n != 64) return false;
    for (size_t i = 0; i < n; ++i) if (!isxdigit(static_cast<unsigned char>(password[i]))) return false;
    return true;
  }
  void load() {
    Preferences p;
    if (!p.begin("parking-wifi", true)) return;
    String json = p.getString("profiles", "[]"); preferred = p.getString("preferred", ""); p.end();
    if (json.length() > 4096) return;
    JsonDocument doc;
    if (deserializeJson(doc, json) || !doc.is<JsonArray>()) return;
    for (JsonObject item : doc.as<JsonArray>()) {
      String ssid = item["ssid"] | "", password = item["password"] | "";
      if (count < capacity && valid(ssid, password) && find(ssid) < 0) entries[count++] = {ssid, password};
    }
  }
  bool upsert(const String &ssid, const String &password) {
    if (!valid(ssid, password)) return false;
    int index = find(ssid);
    if (index < 0 && count == capacity) return false;
    if (index >= 0 && entries[index].password == password) return true;
    if (index < 0) index = count;
    // Write one JSON value first so an interrupted write does not leave half a profile.
    JsonDocument doc; JsonArray all = doc.to<JsonArray>();
    for (uint8_t i = 0; i < count + (index == count ? 1 : 0); ++i) {
      JsonObject item = all.add<JsonObject>();
      item["ssid"] = i == index ? ssid : entries[i].ssid;
      item["password"] = i == index ? password : entries[i].password;
    }
    String json; serializeJson(doc, json);
    Preferences p;
    if (!p.begin("parking-wifi", false)) return false;
    bool saved = p.putString("profiles", json) > 0; p.end();
    if (!saved) return false;
    entries[index] = {ssid, password};
    if (index == count) ++count;
    return true;
  }
  bool addIfMissing(const String &ssid, const String &password) {
    return find(ssid) >= 0 || upsert(ssid, password);
  }
  void rememberSuccess(const String &ssid) {
    if (preferred == ssid) return;
    Preferences p;
    if (p.begin("parking-wifi", false)) { if (p.putString("preferred", ssid)) preferred = ssid; p.end(); }
  }
};
