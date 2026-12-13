#pragma once
#include <Wire.h>
#include "driver/ledc.h"
#include "sdkconfig.h"

// The camera SCCB driver owns one controller. LCD must use the other one.
#if CONFIG_SCCB_HARDWARE_I2C_PORT1
constexpr uint8_t LCD_I2C_PORT = 0;
#else
constexpr uint8_t LCD_I2C_PORT = 1;
#endif
TwoWire lcdWire(LCD_I2C_PORT);

// PCB v2.1.1 unchanged; the external buzzer NPN driver moves to GPIO40.
constexpr int MQ2_ADC_PIN = 1, DS18B20_PIN = 41, FLOAT_PIN = 42;
constexpr int LCD_SDA_PIN = 21, LCD_SCL_PIN = 47, SERVO_PIN = 14, BUZZER_PIN = 40;
// Current model: powered red S/+/- probe, used only as a digital-input experiment.
// GPIO42 has no ADC. This does not implement an adjustable analog water threshold.
// Set false when returning to a two-wire dry-contact float (which needs INPUT_PULLUP).
constexpr bool WATER_RED_DIRECT_DEMO = true;
constexpr uint8_t WATER_DEFAULT_WET_LEVEL = WATER_RED_DIRECT_DEMO ? HIGH : LOW;
// Current presentation uses Telegram alerts; disconnect these local modules.
constexpr bool LOCAL_BUZZER_ENABLED = false, LOCAL_LCD_ENABLED = false;
constexpr bool freeCameraPin(int pin) {
  return pin != CAM_SDA && pin != CAM_SCL && pin != CAM_XCLK && pin != CAM_PCLK
    && pin != CAM_VSYNC && pin != CAM_HREF && pin != CAM_PWDN && pin != CAM_RESET
    && pin != CAM_D0 && pin != CAM_D1 && pin != CAM_D2 && pin != CAM_D3
    && pin != CAM_D4 && pin != CAM_D5 && pin != CAM_D6 && pin != CAM_D7;
}
constexpr int peripheralPins[] = {MQ2_ADC_PIN, DS18B20_PIN, FLOAT_PIN, LCD_SDA_PIN, LCD_SCL_PIN, SERVO_PIN, BUZZER_PIN};
constexpr bool validPeripheralPins(unsigned i = 0, unsigned j = 0) {
  return i >= sizeof(peripheralPins)/sizeof(int) ? true : !freeCameraPin(peripheralPins[i]) ? false
    : j < i ? peripheralPins[i] != peripheralPins[j] && validPeripheralPins(i, j+1)
    : validPeripheralPins(i+1, 0);
}
static_assert(validPeripheralPins(), "PCB peripheral pins overlap each other or the camera.");

// Camera uses timer 0/channel 0. Reserve timer 1/channel 2 for the servo.
bool setupGateServo() {
  ledc_timer_config_t timer = {};
  timer.speed_mode = LEDC_LOW_SPEED_MODE; timer.duty_resolution = LEDC_TIMER_14_BIT;
  timer.timer_num = LEDC_TIMER_1; timer.freq_hz = 50; timer.clk_cfg = LEDC_AUTO_CLK;
  if (ledc_timer_config(&timer) != ESP_OK) return false;
  ledc_channel_config_t channel = {};
  channel.gpio_num = SERVO_PIN; channel.speed_mode = LEDC_LOW_SPEED_MODE;
  channel.channel = LEDC_CHANNEL_2; channel.timer_sel = LEDC_TIMER_1;
  channel.intr_type = LEDC_INTR_DISABLE; channel.duty = 0; channel.hpoint = 0;
  return ledc_channel_config(&channel) == ESP_OK;
}
bool writeGateServo(uint8_t angle) {
  // Calibrate the mechanism with the horn disconnected first.
  uint32_t pulseUs = 500 + static_cast<uint32_t>(angle) * 2000 / 180;
  uint32_t duty = pulseUs * 16384 / 20000;
  return ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_2, duty) == ESP_OK
    && ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_2) == ESP_OK;
}

// Standard PCF8574 LCD backpack: RS=P0, RW=P1, EN=P2, backlight=P3, D4..7=P4..7.
class ParkingLcd {
 public:
  bool ready = false;
  uint8_t address = 0;
  uint8_t sdaPin = LCD_SDA_PIN, sclPin = LCD_SCL_PIN;
  bool begin() {
    ready = false; address = 0;
    // Check the PCB order first, then diagnose an exchanged external SDA/SCL lead.
    // This controller belongs only to the LCD, never the camera's SCCB bus.
    for (uint8_t reversed = 0; reversed < 2 && !address; ++reversed) {
      lcdWire.end();
      sdaPin = reversed ? LCD_SCL_PIN : LCD_SDA_PIN;
      sclPin = reversed ? LCD_SDA_PIN : LCD_SCL_PIN;
      if (!lcdWire.begin(sdaPin, sclPin, 50000)) continue;
      lcdWire.setTimeOut(25);
      if (probe(0x27) || probe(0x3f)) break;
      // PCF8574/PCF8574A address straps are not always set to 0x27/0x3F.
      for (uint8_t candidate = 0x20; candidate <= 0x27 && !address; ++candidate) probe(candidate);
      for (uint8_t candidate = 0x38; candidate <= 0x3f && !address; ++candidate) probe(candidate);
    }
    if (!address) {
      lcdWire.end();
      pinMode(LCD_SDA_PIN, INPUT_PULLUP); pinMode(LCD_SCL_PIN, INPUT_PULLUP);
      Serial.printf("LCD: no PCF8574 ACK with either SDA/SCL order; GPIO21=%d GPIO47=%d.\n",
                    digitalRead(LCD_SDA_PIN), digitalRead(LCD_SCL_PIN));
      return false;
    }
    ready = true; delay(80);
    nibble(0x30, false); delay(5); nibble(0x30, false); delay(1);
    nibble(0x30, false); delay(1); nibble(0x20, false); delay(1);
    send(0x28, false); send(0x08, false); send(0x01, false); delay(3);
    send(0x06, false); send(0x0c, false);
    return ready;
  }
  void line(uint8_t row, const char *value) {
    if (!ready) return;
    send(row ? 0xc0 : 0x80, false);
    bool ended = false;
    for (uint8_t i = 0; i < 16; ++i) {
      if (!ended && !value[i]) ended = true;
      send(ended ? ' ' : value[i], true);
    }
  }
 private:
  bool probe(uint8_t candidate) {
    lcdWire.beginTransmission(candidate);
    if (lcdWire.endTransmission() != 0) return false;
    address = candidate;
    return true;
  }
  void nibble(uint8_t bits, bool data) {
    if (!ready) return;
    uint8_t value = (bits & 0xf0) | 0x08 | (data ? 0x01 : 0);
    lcdWire.beginTransmission(address);
    lcdWire.write(value); lcdWire.write(value | 0x04); lcdWire.write(value);
    if (lcdWire.endTransmission() != 0) ready = false;
    delayMicroseconds(50);
  }
  void send(uint8_t value, bool data) { nibble(value, data); nibble(value << 4, data); }
};
