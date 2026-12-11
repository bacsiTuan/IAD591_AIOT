#pragma once

// Copy to config.h, which is ignored by Git. Only this device token goes on the ESP32.
// Router Wi-Fi is configured through the board's captive portal and saved in NVS.
constexpr char CAMERA_WS_TOKEN[] = "";  // Same CAMERA_WS_TOKEN as the deployed backend.
constexpr char CAMERA_ID[] = "garage-1";

constexpr char WS_HOST[] = "iota-api-ctxt6.ondigitalocean.app"; // No https:// prefix.
constexpr uint16_t WS_PORT = 443;
constexpr bool WS_TLS = true;
// DigitalOcean routes /ai-iot to this backend; keep the prefix in the public URL.
constexpr char WS_BASE_PATH[] = "/ai-iot";

// Trusted public GTS Root R4 for this DigitalOcean host. Update for another issuer/host.
constexpr char WS_ROOT_CA[] = R"PEM(
-----BEGIN CERTIFICATE-----
MIICCTCCAY6gAwIBAgINAgPlwGjvYxqccpBQUjAKBggqhkjOPQQDAzBHMQswCQYD
VQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIG
A1UEAxMLR1RTIFJvb3QgUjQwHhcNMTYwNjIyMDAwMDAwWhcNMzYwNjIyMDAwMDAw
WjBHMQswCQYDVQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2Vz
IExMQzEUMBIGA1UEAxMLR1RTIFJvb3QgUjQwdjAQBgcqhkjOPQIBBgUrgQQAIgNi
AATzdHOnaItgrkO4NcWBMHtLSZ37wWHO5t5GvWvVYRg1rkDdc/eJkTBa6zzuhXyi
QHY7qca4R9gq55KRanPpsXI5nymfopjTX15YhmUPoYRlBtHci8nHc8iMai/lxKvR
HYqjQjBAMA4GA1UdDwEB/wQEAwIBhjAPBgNVHRMBAf8EBTADAQH/MB0GA1UdDgQW
BBSATNbrdP9JNqPV2Py1PsVq8JQdjDAKBggqhkjOPQQDAwNpADBmAjEA6ED/g94D
9J+uHXqnLrmvT/aDHQ4thQEd0dlq7A/Cr8deVl5c1RxYIigL9zC2L7F8AjEA8GE8
p/SgguMh1YQdc4acLa/KNJvxn7kjNuK8YAOdgLOaVsjh4rsUecrNIdSUtUlD
-----END CERTIFICATE-----
)PEM";

// ESP32-S3-EYE reference mapping used by the earlier camera test.
// N16R8 describes memory, NOT wiring. Confirm these pins against your CAM carrier.
constexpr int CAM_PWDN = -1, CAM_RESET = -1;
constexpr int CAM_XCLK = 15, CAM_SDA = 4, CAM_SCL = 5;
constexpr int CAM_D0 = 11, CAM_D1 = 9, CAM_D2 = 8, CAM_D3 = 10;
constexpr int CAM_D4 = 12, CAM_D5 = 18, CAM_D6 = 17, CAM_D7 = 16;
constexpr int CAM_VSYNC = 6, CAM_HREF = 7, CAM_PCLK = 13;
