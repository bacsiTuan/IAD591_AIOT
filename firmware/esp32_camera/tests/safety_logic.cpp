// Compile with -std=c++17 -c. No hardware, network, provider or alarm side effects.
#include "../ParkingCameraWS/SafetyLogic.h"

constexpr bool fire_warmup_hold_clear() {
  SafetySettings c; SafetyLogic s;
  s.sample(0, 2000, 25, true, false, false, c);
  s.sample(5000, 2000, 25, true, false, false, c);
  if (s.sensorAlarm || s.gateRaised) return false;
  s.sample(6000, 2000, 25, true, true, false, c);
  s.sample(8999, 2000, 25, true, true, false, c);
  if (s.sensorAlarm) return false;
  s.sample(9000, 2000, 25, true, true, false, c);
  if (!s.sensorAlarm || s.gateRaised) return false; // Fire alone must never raise gate.
  s.sample(10000, 1400, 25, true, true, false, c);
  s.sample(25000, 1400, 25, true, true, false, c);
  if (!s.sensorAlarm) return false;
  s.sample(26000, 1000, 25, true, true, false, c);
  s.sample(35999, 1000, 25, true, true, false, c);
  if (!s.sensorAlarm) return false;
  s.sample(36000, 1000, 25, true, true, false, c);
  return !s.sensorAlarm && !s.gateRaised;
}
constexpr bool temperature_and_fault() {
  SafetySettings c; SafetyLogic s;
  s.sample(0, 0, 70, true, false, false, c);
  s.sample(3000, 0, 70, true, false, false, c);
  if (!s.sensorAlarm) return false; // Temperature does not wait for MQ warm-up.
  s.sample(4000, 0, 0, false, true, false, c);
  s.sample(20000, 0, 0, false, true, false, c);
  if (!s.sensorAlarm) return false; // Missing sensor must not silently clear fire.
  s.sample(21000, 0, 54, true, true, false, c);
  s.sample(31000, 0, 54, true, true, false, c);
  return !s.sensorAlarm;
}
constexpr bool startup_wet_and_bounce() {
  SafetySettings c; SafetyLogic s;
  s.sample(0, 0, 25, true, false, true, c);
  s.sample(999, 0, 25, true, false, true, c);
  if (s.gateInitialized || s.floodAlarm) return false; // No startup close into water.
  s.sample(1000, 0, 25, true, false, true, c);
  if (!s.floodAlarm || !s.gateRaised || !s.gateMoving || !s.audible(1000)) return false;
  s.sample(2999, 0, 25, true, false, true, c);
  if (!s.gateMoving) return false;
  s.sample(3000, 0, 25, true, false, true, c);
  if (s.gateMoving || s.audible(3000) || !s.floodAlarm) return false;
  SafetyLogic bounce;
  bounce.sample(0,0,25,true,false,false,c); bounce.sample(1000,0,25,true,false,false,c);
  bounce.sample(2000,0,25,true,false,true,c); bounce.sample(2500,0,25,true,false,false,c);
  bounce.sample(4000,0,25,true,false,false,c);
  return !bounce.floodAlarm && !bounce.gateRaised;
}
constexpr bool simultaneous_fire_flood() {
  SafetySettings c; SafetyLogic s;
  s.sample(0,2000,70,true,true,true,c);
  s.sample(1000,2000,70,true,true,true,c);
  s.sample(3000,2000,70,true,true,true,c);
  return s.sensorAlarm && s.floodAlarm && !s.gateMoving && s.audible(3200);
}
constexpr bool reset_guard_and_latch() {
  SafetySettings c; SafetyLogic s;
  s.sample(0,0,25,true,true,true,c); s.sample(1000,0,25,true,true,true,c);
  s.sample(4000,0,25,true,true,true,c);
  if (s.resetGate(true) || !s.gateRaised) return false;
  s.sample(5000,0,25,true,true,false,c); s.sample(6000,0,25,true,true,false,c);
  s.sample(8999,0,25,true,true,false,c);
  if (s.resetGate(false)) return false;
  s.sample(9000,0,25,true,true,false,c);
  if (s.floodAlarm || !s.gateRaised || s.resetGate(true)) return false;
  if (!s.resetGate(false)) return false;
  s.sample(9001,0,25,true,true,false,c);
  if (s.gateRaised || !s.gateMoving) return false;
  s.sample(9500,0,25,true,true,true,c); s.sample(10500,0,25,true,true,true,c);
  return s.gateRaised && s.gateMoving && s.floodAlarm;
}
constexpr bool test_and_mute_independence() {
  SafetySettings c; SafetyLogic s;
  s.test(0); if (!s.audible(0)) return false;
  s.silence(0); if (s.audible(0)) return false;
  s.resume(); if (!s.audible(0)) return false;
  s.sample(0,2000,25,true,true,false,c); s.sample(3000,2000,25,true,true,false,c);
  s.sample(10000,2000,25,true,true,false,c);
  if (s.testing || !s.sensorAlarm || s.gateRaised) return false;
  s.silence(10000); s.sample(69999,2000,25,true,true,false,c);
  if (!s.silencing) return false;
  s.sample(70000,2000,25,true,true,false,c);
  SafetyLogic flood;
  flood.testFlood(0); flood.sample(0,0,25,true,true,false,c);
  flood.sample(10000,0,25,true,true,false,c); flood.sample(13000,0,25,true,true,false,c);
  return !s.silencing && s.sensorAlarm && !flood.floodTesting && !flood.floodAlarm && flood.gateRaised;
}
constexpr bool wraparound() {
  SafetySettings c; SafetyLogic s;
  constexpr uint32_t start = UINT32_MAX-1000U;
  s.sample(start,2000,25,true,true,true,c);
  s.sample(start+1000U,2000,25,true,true,true,c);
  s.sample(start+3000U,2000,25,true,true,true,c);
  if (!s.sensorAlarm || !s.floodAlarm || s.gateMoving) return false;
  s.test(start+4000U); s.silence(start+4000U);
  s.sample(start+14000U,2000,25,true,true,true,c);
  if (s.testing || !s.silencing) return false;
  s.sample(start+64000U,2000,25,true,true,true,c);
  return !s.silencing && s.sensorAlarm;
}
constexpr bool calibration_and_pwm_fault() {
  SafetySettings c; SafetyLogic s;
  s.sample(0,0,25,true,true,true,c); s.sample(1000,0,25,true,true,true,c);
  s.sample(3000,0,25,true,true,true,c);
  if (s.audible(3000)) return false;
  if (!s.audible(3000,false)) return false; // A known PWM failure cannot claim completed protection.
  c.servoRaisedAngle = 90; s.sample(4000,0,25,true,true,true,c);
  return s.gateMoving && s.gateAngle == 90 && s.audible(4000);
}
static_assert(fire_warmup_hold_clear(), "MQ warmup/hold/hysteresis or fire/gate separation failed");
static_assert(temperature_and_fault(), "Temperature OR trigger and missing-sensor clear guard failed");
static_assert(startup_wet_and_bounce(), "Wet startup, float debounce or timed mute failed");
static_assert(simultaneous_fire_flood(), "Fire was muted by completed flood gate movement");
static_assert(reset_guard_and_latch(), "Wet reset guard, latch or reopening during lowering failed");
static_assert(test_and_mute_independence(), "Simulation and mute affected real alarm state");
static_assert(wraparound(), "Timers failed across millis rollover");
static_assert(calibration_and_pwm_fault(), "Calibration motion or PWM fault sound failed");
