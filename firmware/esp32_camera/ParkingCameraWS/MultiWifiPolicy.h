#pragma once
#include <stdint.h>
#if __cplusplus >= 201402L
#define WIFI_POLICY_CONSTEXPR constexpr
#else
#define WIFI_POLICY_CONSTEXPR
#endif

// RSSI -128 means absent. Prefer the last successful network if it is still visible;
// after failure, choose the strongest visible saved alternative, never an unknown AP.
WIFI_POLICY_CONSTEXPR int chooseSavedWifi(const int16_t *rssi, uint8_t count, uint8_t attempted, int preferred) {
  if (preferred >= 0 && preferred < count && rssi[preferred] > -128 && !(attempted & (1U << preferred))) return preferred;
  int best = -1;
  for (uint8_t i = 0; i < count; ++i) {
    if (rssi[i] > -128 && !(attempted & (1U << i)) && (best < 0 || rssi[i] > rssi[best])) best = i;
  }
  return best;
}
constexpr bool automaticPortalExpired(uint32_t now, uint32_t lastUse, bool manual, bool client, bool saving) {
  return !manual && !client && !saving && now - lastUse >= 90000U;
}
#undef WIFI_POLICY_CONSTEXPR
