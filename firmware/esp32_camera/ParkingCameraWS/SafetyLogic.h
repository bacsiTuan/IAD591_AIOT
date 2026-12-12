#pragma once
#include <stdint.h>

#if __cplusplus >= 201402L
#define SAFETY_CONSTEXPR constexpr
#else
#define SAFETY_CONSTEXPR
#endif

// Hardware-independent logic; elapsed-time timers also work across millis wrap.
struct SafetySettings {
  uint16_t mq2Threshold = 1500, hysteresis = 150;
  float temperatureThreshold = 60.0f, temperatureHysteresis = 5.0f;
  uint32_t warmupSeconds = 120, triggerMs = 3000, clearMs = 10000;
  uint32_t floatDebounceMs = 1000, floatClearMs = 3000, servoTravelMs = 2000;
  uint8_t floatWetLevel = 0, servoClosedAngle = 10, servoRaisedAngle = 100;
};

class SafetyLogic {
 public:
  bool sensorAlarm = false, floodAlarm = false, testing = false, floodTesting = false;
  bool silencing = false, floatReady = false, floatWet = false;
  bool gateInitialized = false, gateRaised = false, gateMoving = false;
  uint8_t gateAngle = 0;
  uint32_t sequence = 0;
  SAFETY_CONSTEXPR void test(uint32_t now) { testing = true; testSince = now; ++sequence; }
  SAFETY_CONSTEXPR void testFlood(uint32_t now) { floodTesting = true; floodTestSince = now; ++sequence; }
  SAFETY_CONSTEXPR void silence(uint32_t now) { silencing = true; silenceSince = now; }
  SAFETY_CONSTEXPR void resume() { silencing = false; }
  SAFETY_CONSTEXPR bool resetGate(bool rawWet) {
    if (rawWet || !floatReady || floatWet || floodAlarm || floodTesting) return false;
    gateRaised = false;
    return true;
  }
  SAFETY_CONSTEXPR void sample(uint32_t now, uint16_t mq2, float temperature, bool temperatureValid,
                        bool warmed, bool rawWet, const SafetySettings &c) {
    if (testing && now - testSince >= 10000U) testing = false;
    if (floodTesting && now - floodTestSince >= 10000U) floodTesting = false;
    if (silencing && now - silenceSince >= 60000U) silencing = false;
    bool high = (warmed && mq2 >= c.mq2Threshold)
      || (temperatureValid && temperature >= c.temperatureThreshold);
    // A missing thermometer cannot clear an existing fire indication.
    bool low = warmed && mq2 < c.mq2Threshold - c.hysteresis && temperatureValid
      && temperature < c.temperatureThreshold - c.temperatureHysteresis;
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
    if (!candidateKnown || rawWet != candidateWet) {
      candidateKnown = true; candidateWet = rawWet; candidateSince = now;
    }
    if (now - candidateSince >= c.floatDebounceMs) { floatReady = true; floatWet = candidateWet; }
    bool wet = (floatReady && floatWet) || floodTesting;
    if (wet) {
      floodClearing = false;
      if (!floodAlarm) { floodAlarm = true; ++sequence; }
      gateRaised = true;
    } else if (floatReady && floodAlarm) {
      if (!floodClearing) { floodClearing = true; floodClearSince = now; }
      else if (now - floodClearSince >= c.floatClearMs) { floodAlarm = false; floodClearing = false; }
    }
    // Wait for a debounced float sample before sending any startup closed command.
    if (floatReady || gateRaised) {
      uint8_t target = gateRaised ? c.servoRaisedAngle : c.servoClosedAngle;
      if (!gateInitialized || target != gateAngle || gateRaised != previousGateRaised) {
        gateInitialized = true; gateAngle = target; previousGateRaised = gateRaised;
        gateMoving = true; gateSince = now;
      }
      if (gateMoving && now - gateSince >= c.servoTravelMs) gateMoving = false;
    }
  }
  SAFETY_CONSTEXPR bool audible(uint32_t now, bool servoHealthy = true) const {
    bool fire = sensorAlarm || testing;
    bool flood = floodAlarm && (!servoHealthy || !gateRaised || gateMoving);
    return !silencing && ((fire && now % 800 < 500) || (!fire && flood && now % 1000 < 250));
  }
 private:
  bool rising = false, clearing = false, candidateKnown = false, candidateWet = false;
  bool floodClearing = false, previousGateRaised = false;
  uint32_t highSince = 0, lowSince = 0, candidateSince = 0, floodClearSince = 0;
  uint32_t gateSince = 0, testSince = 0, floodTestSince = 0, silenceSince = 0;
};

#undef SAFETY_CONSTEXPR
