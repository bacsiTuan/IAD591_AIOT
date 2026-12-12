#pragma once
// OPTIONAL: copy to wifi-private.h (ignored by Git), then seed personal Wi-Fi here.
// Existing profiles/password updates in device NVS take priority over these presets.
inline void seedPrivateWifiProfiles(WifiProfiles &profiles) {
  // profiles.addIfMissing("P305", "YOUR_WIFI_PASSWORD");
  // profiles.addIfMissing("iphonetun", "YOUR_HOTSPOT_PASSWORD");
}
