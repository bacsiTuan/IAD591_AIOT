// Compile-time state-machine tests, no hardware or provider access required.
// xtensa-esp32s3-elf-g++ -std=c++17 -c tests/safety_logic.cpp -o <temporary object>
#include "../ParkingCameraWS/SafetyLogic.h"

constexpr bool trigger_and_clear() {
  SafetySettings c;
  SafetyLogic s;
  s.sample(0, 2000, 900, false, c);
  s.sample(5000, 2000, 900, false, c);
  if (s.sensorAlarm) return false;
  s.sample(6000, 2000, 900, true, c);
  s.sample(8999, 2000, 900, true, c);
  if (s.sensorAlarm) return false;
  s.sample(9000, 2000, 900, true, c);
  if (!s.sensorAlarm || s.sequence != 1) return false;
  s.sample(10000, 1400, 900, true, c); // Above reset threshold (1350).
  s.sample(25000, 1400, 900, true, c);
  if (!s.sensorAlarm) return false;
  s.sample(26000, 1000, 1000, true, c);
  s.sample(35999, 1000, 1000, true, c);
  if (!s.sensorAlarm) return false;
  s.sample(36000, 1000, 1000, true, c);
  return !s.sensorAlarm;
}

constexpr bool either_sensor_and_debounce() {
  SafetyLogic s; SafetySettings c;
  s.sample(0, 1600, 900, true, c);
  s.sample(2999, 900, 900, true, c); // Break high hold.
  s.sample(3000, 900, 1600, true, c);
  s.sample(5999, 900, 1600, true, c);
  if (s.sensorAlarm) return false;
  s.sample(6000, 900, 1600, true, c);
  s.sample(7000, 900, 900, true, c);
  s.sample(16999, 900, 1500, true, c); // Break clear hold.
  s.sample(17000, 900, 900, true, c);
  s.sample(26999, 900, 900, true, c);
  if (!s.sensorAlarm) return false;
  s.sample(27000, 900, 900, true, c);
  return !s.sensorAlarm;
}

constexpr bool independent_test_and_silence() {
  SafetyLogic s; SafetySettings c;
  s.test(0); if (!s.audible(0)) return false;
  s.silence(0); if (s.audible(0)) return false;
  s.resume(); if (!s.audible(0)) return false;
  s.sample(0, 2000, 900, true, c);
  s.sample(3000, 2000, 900, true, c);
  s.sample(10000, 2000, 900, true, c);
  if (s.testing || !s.sensorAlarm) return false; // Test expiry does not cancel real sensor alarm.
  s.silence(10000);
  s.sample(69999, 2000, 900, true, c);
  if (!s.silencing) return false;
  s.sample(70000, 2000, 900, true, c);
  return !s.silencing && s.sensorAlarm;
}

constexpr bool timer_wraparound() {
  SafetyLogic s; SafetySettings c;
  constexpr uint32_t start = UINT32_MAX - 1000;
  s.sample(start, 1800, 900, true, c);
  s.sample(start + 3000U, 1800, 900, true, c);
  if (!s.sensorAlarm) return false;
  s.test(start); s.silence(start);
  s.sample(start + 10000U, 1800, 900, true, c);
  if (s.testing || !s.silencing) return false;
  s.sample(start + 60000U, 1800, 900, true, c);
  return !s.silencing && s.sensorAlarm;
}

static_assert(trigger_and_clear(), "Warmup, threshold hold and hysteresis clear failed");
static_assert(either_sensor_and_debounce(), "Either sensor and hold interruption failed");
static_assert(independent_test_and_silence(), "Alarm/test/silence independence failed");
static_assert(timer_wraparound(), "millis wraparound failed");
