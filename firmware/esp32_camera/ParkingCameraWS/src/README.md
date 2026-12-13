# Bundled temperature drivers

The Arduino sketch and PlatformIO both compile this `src/` tree. Keep it with the
sketch when copying the firmware. No separate OneWire/DallasTemperature install
is needed for this sketch.

- OneWire 2.3.8, Paul Stoffregen and contributors: https://github.com/PaulStoffregen/OneWire
- DallasTemperature 3.11.0, Miles Burton and contributors: https://github.com/milesburton/Arduino-Temperature-Control-Library

Original copyright and license notices remain in the driver files.

Local changes, 13 December 2026:

1. In OneWire's ESP32 direct GPIO implementation, use
   `GPIO_IS_VALID_OUTPUT_GPIO(pin)` for ESP32-S3 when enabling output. The upstream
   classic-ESP32 condition `pin <= 33` silently prevents a reset pulse on this
   PCB's GPIO41. Preserve the original restriction for other ESP32 targets.
2. DallasTemperature includes the adjacent bundled OneWire header by relative
   path so Arduino IDE cannot accidentally mix in the unpatched installed copy.

The PCB pin assignment remains GPIO41. This change fixes a software limitation;
it does not prove that the connected probe or PCB wiring works. Verify a valid
ROM/temperature on the actual device after upload.
