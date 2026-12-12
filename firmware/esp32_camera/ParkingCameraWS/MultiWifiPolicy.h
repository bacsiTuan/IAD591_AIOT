#pragma once
#include <stdint.h>
#if __cplusplus >= 201402L
#define WIFI_POLICY_CONSTEXPR constexpr
#else
#define WIFI_POLICY_CONSTEXPR
#endif

// Prefer the last successful saved SSID, then each remaining profile exactly once.
// No standalone async scan: let the connection driver search for that specific SSID.
WIFI_POLICY_CONSTEXPR int chooseNextSavedWifi(uint8_t count, uint8_t attempted, int preferred) {
  if (preferred >= 0 && preferred < count && !(attempted & (1U << preferred))) return preferred;
  for (uint8_t i = 0; i < count; ++i) {
    if (!(attempted & (1U << i))) return i;
  }
  return -1;
}
constexpr bool automaticPortalExpired(uint32_t now, uint32_t lastUse, bool manual, bool client, bool saving) {
  return !manual && !client && !saving && now - lastUse >= 90000U;
}
#undef WIFI_POLICY_CONSTEXPR
