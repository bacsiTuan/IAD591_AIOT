#pragma once
#include <stdint.h>

#if __cplusplus >= 201402L
#define SAFETY_CONSTEXPR constexpr
#else
#define SAFETY_CONSTEXPR
#endif

// Pure timing/state logic, independent of Wi-Fi, camera and cloud response time.
struct SafetySettings {
  uint16_t mq2Threshold = 1500, mq135Threshold = 1500, hysteresis = 150;
  uint32_t warmupSeconds = 120, triggerMs = 3000, clearMs = 10000;
};

class SafetyLogic {
 public:
  bool sensorAlarm = false;
  uint32_t testUntil = 0, silenceUntil = 0, sequence = 0;
  bool testing = false, silencing = false;
  SAFETY_CONSTEXPR void test(uint32_t now) { testing = true; testUntil = now + 10000; if (!sensorAlarm) ++sequence; }
  SAFETY_CONSTEXPR void silence(uint32_t now) { silencing = true; silenceUntil = now + 60000; }
  SAFETY_CONSTEXPR void resume() { silencing = false; }
  SAFETY_CONSTEXPR void sample(uint32_t now, uint16_t mq2, uint16_t mq135, bool warmed, const SafetySettings &c) {
    if (testing && static_cast<int32_t>(now - testUntil) >= 0) testing = false;
    if (silencing && static_cast<int32_t>(now - silenceUntil) >= 0) silencing = false;
    bool high = warmed && (mq2 >= c.mq2Threshold || mq135 >= c.mq135Threshold);
    bool low = warmed && mq2 < c.mq2Threshold - c.hysteresis && mq135 < c.mq135Threshold - c.hysteresis;
    if (!sensorAlarm) {
      clearing = false;
      if (!high) rising = false;
      else if (!rising) { rising = true; highSince = now; }
      else if (now - highSince >= c.triggerMs) { sensorAlarm = true; ++sequence; rising = false; }
    } else {
      rising = false;
      if (!low) clearing = false;
      else if (!clearing) { clearing = true; lowSince = now; }
      else if (now - lowSince >= c.clearMs) { sensorAlarm = false; clearing = false; }
    }
  }
  constexpr bool audible(uint32_t now) const { return (sensorAlarm || testing) && !silencing && now % 800 < 500; }
 private:
  bool rising = false, clearing = false;
  uint32_t highSince = 0, lowSince = 0;
};
#undef SAFETY_CONSTEXPR
