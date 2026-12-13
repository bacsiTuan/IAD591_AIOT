# ESP32 camera capture over WebSocket

The current demo disables the local LCD and buzzer and uses backend Telegram
alerts for fire and flood. The v1 ready message now advertises
`supports_output_flags: true`. A compatible device includes optional
`lcd_enabled` and `buzzer_enabled` telemetry fields; older devices default to
enabled. Disabled outputs cannot claim a connected LCD or an active buzzer.
Firmware only includes these new fields after the server advertises support,
so it can reconnect to an older deployment without invalid telemetry.

`test_alarm` sends a labelled FIRE simulation; `test_flood` sends a labelled FLOOD
simulation and still commands the model servo. Neither test confirms real smoke,
water detection or actual gate position. Active episodes are deduplicated by
alarm ID and failed Telegram delivery retries after a cooldown. Clearing an
alert is recorded in the dashboard history and does not send a safety guarantee.

The Python backend sends a capture command to an ESP32-S3. The device captures a fresh
JPEG and sends it as **one binary WebSocket message on the same connection**. The
backend runs the existing OpenAI, parking-session, billing and Telegram pipeline.
There is no Base64 overhead and no inbound port needs to be opened on the ESP32.

## Deployment

1. Keep the existing DB, OpenAI and Telegram environment variables on DigitalOcean.
   Add a new, long random `CAMERA_WS_TOKEN` in the backend component's environment.
   Generate it locally, for example with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
   Use the same value in the ESP32's ignored `config.h`. Never use a DB password or
   an OpenAI/Telegram key as the device token. Do not put the token in a URL.
2. Install `backend/requirements.txt`, including `uvicorn[standard]` for WebSocket support.
3. Run **one worker and one replica**:
   `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --ws-max-size 10485760 --ws-max-queue 4`.
   On a platform that supplies `PORT`, use that value instead of `8000`.
   Connections and pending commands are in memory; multiple workers/replicas need a
   shared broker and command routing before they can be enabled. Restart/deploy drops
   pending commands; the ESP32 reconnects, and the controller can request a new image.
4. Keep WebSocket upgrades enabled on the reverse proxy and use HTTPS/WSS publicly.
   The configured public backend base is
   `https://iota-api-ctxt6.ondigitalocean.app/ai-iot`.
   `/ai-iot` is a routing prefix: the FastAPI routes themselves start at `/api`.
5. An empty `CAMERA_WS_TOKEN` disables the new camera endpoints (HTTP 503 / WS rejection)
   while the existing API keeps working. CORS origins are browser origins, without a
   trailing slash/path; configure the deployed dashboard's origin when needed.

The supplied camera code does not contain DB, OpenAI or Telegram credentials.
The existing `POST /api/parking/check` remains available for existing upload clients.

## API for the server/controller

Send `X-Camera-Token: <CAMERA_WS_TOKEN>` on both HTTP calls and the WS handshake.

| Method | Path relative to the public backend base | Purpose |
|---|---|---|
| WS | `/api/cameras/{device_id}/ws` | ESP32's persistent connection |
| GET | `/api/cameras` | Connected devices, pending command, last result |
| POST | `/api/cameras/{device_id}/capture` | Push one capture command; HTTP 202 means dispatched |
| POST | `/api/cameras/{device_id}/preview` | Capture a test JPEG into RAM only; no AI, parking-data writes or Telegram |
| GET | `/api/cameras/{device_id}/preview.jpg?request_id=...` | Download the latest test JPEG using its matching request ID |

Device IDs contain 1–64 ASCII letters, digits, underscores or hyphens. Each ID has at
most one live connection and one pending capture. The token is shared by trusted
devices and the controller; the existing browser dashboard does not contain it.

```bash
export API_BASE=https://iota-api-ctxt6.ondigitalocean.app/ai-iot
# Set CAMERA_WS_TOKEN locally using the same secret configured on the server.
curl -H "X-Camera-Token: $CAMERA_WS_TOKEN" "$API_BASE/api/cameras"
curl -X POST -H "X-Camera-Token: $CAMERA_WS_TOKEN" \
  "$API_BASE/api/cameras/garage-1/capture"
```

HTTP 401: wrong/missing token; 404: offline device; 409: capture already in progress;
503: disabled feature or connection not ready. Query `GET /api/cameras` for completion:
202 is **not** confirmation that the image has been captured or analyzed.
Automatic capture is available through the dashboard's device controls. It defaults
to off with a 60-second interval; settings persist in the database and the backend
scheduler dispatches fresh commands without the browser remaining open. Photo-only
and photo-plus-AI modes are supported. Busy intervals are skipped without a backlog.
Failed uploads/analysis are not replayed automatically; the next enabled interval
requests a new exposure. See [integrated demo and wiring](demo-setup.md).

## Wire protocol v1

1. Server sends `{"type":"ready","device_id":"garage-1","protocol_version":1,
   "max_image_bytes":10485760,"heartbeat_interval_seconds":15}`.
2. A POST trigger pushes `{"type":"capture","request_id":"<32 hex characters>",
   "status":"requested","requested_at":"<UTC ISO timestamp>"}` to that device.
3. Device may acknowledge with `{"type":"capture_started","request_id":"..."}`.
4. Device sends **exactly one binary JPEG message** for the pending command. It must
   not send a second frame or a frame without a command. The single pending command
   correlates the binary frame to its request ID.
5. Server sends `{"type":"processing","request_id":"..."}`, then
   `{"type":"capture_result","request_id":"...","status":"completed","snapshot_id":123}`.
   `snapshot_id` refers to the existing database snapshot, visible in the dashboard.
6. On a camera failure, send `{"type":"capture_error","request_id":"..."}` instead
   of an image. The server responds with an error result. Analysis/storage failures
   also produce `capture_result` with `status:"error"` and a stable error `code`.
   The controller can then request a new capture. A lost connection after committing
   a snapshot can hide the success response; check the dashboard before retrying.

Send JSON `{"type":"ping"}` at least every 15 seconds; the server answers
`{"type":"pong"}`. WebSocket protocol pings alone do not update application liveness.
The ESP32 continues servicing its socket while waiting for AI analysis.
The ESP32 uses JSON ping/pong as its liveness check and reconnects if no valid
server JSON arrives for 45 seconds. Library-initiated protocol heartbeat timers
are disabled; protocol pings from the server are still answered automatically.
The server closes an idle device after `CAMERA_IDLE_TIMEOUT_SECONDS` (default 60).
If no image arrives within `CAMERA_IMAGE_TIMEOUT_SECONDS` (default 30), it closes
the socket; late frames cannot be assigned to a newer request. This deadline ends
when the image arrives; AI processing uses the existing provider timeout/retries.
JPEGs larger than 10 MiB are rejected; configure the ASGI/proxy message limit too.

For a camera-upload test, use the **preview** endpoint. It sends the same capture
command with `mode:"preview"`, so the existing ESP32 firmware works without reflashing.
The server keeps the latest preview JPEG in memory on that live connection and ends
the request before calling the AI/parking/Telegram pipeline. The authenticated JPEG
endpoint requires the exact preview request ID, returns `Cache-Control: no-store`,
and stops serving the image when the device disconnects or the server restarts.
This is separate from the `/capture` endpoint, which keeps the normal production flow.

This project currently models **one four-slot garage**. Device IDs route commands;
they do not create independent parking areas in the database. Use one camera covering
all four slots. Separate garages would require extending the data model and prompt.

## ESP32-S3 N16R8 setup

Source: `firmware/esp32_camera/ParkingCameraWS/ParkingCameraWS.ino`.
The OV3660 demo currently requests its maximum QXGA 2048x1536 JPEG, Q14,
10MHz XCLK, one PSRAM WHEN_EMPTY framebuffer. The source JPEG was verified
at 2048x1536 after upload; this does not guarantee plate readability or lens focus.

1. Copy `config.example.h` to `config.h` in the sketch folder. Fill in
   `CAMERA_WS_TOKEN`. The production host, port 443 and `/ai-iot` prefix are prefilled.
   Router Wi-Fi is entered on the board's setup page, rather than in the sketch.
2. The example includes the public **GTS Root R4** CA verified against the supplied
   DigitalOcean hostname. For another host, set `WS_ROOT_CA` to its trusted root CA
   in PEM form. TLS verifies the server; the sketch waits for NTP time before WSS.
   Do not use an insecure TLS bypass. If the host's issuer changes, update the CA.
3. Arduino IDE: board **ESP32S3 Dev Module**, Flash **16 MB**, Partition Scheme
   **16M Flash (3MB APP/9.9MB FATFS)**, PSRAM **OPI PSRAM**, USB Mode **Hardware CDC
   and JTAG**, **USB CDC On Boot: Enabled**, Upload Mode **UART0 / Hardware CDC**,
   Upload Speed **115200** for initial bring-up. Install **WebSockets by Markus Sattler**
   and **ArduinoJson 7**, plus **WiFiManager by tzapu** (2.0.17) from Library Manager.
   Keep the sketch's `src/` directory: it bundles DallasTemperature and OneWire with
   an ESP32-S3 output-pin fix required for the PCB's DS18B20 on GPIO41. Do not replace
   it with the unpatched OneWire 2.3.8 classic-ESP32 GPIO implementation.
   Upload and open Serial Monitor at 115200.
4. The pin map matches the ESP32-S3-EYE reference used by the earlier test sketch.
   N16R8 specifies flash/PSRAM, not camera wiring: keep the pin map from your working
   camera test if your carrier is different. OV2640/OV3660/OV5640 are auto-detected by
   the ESP32 camera driver when correctly wired and supported by your installed core.
5. On first boot, connect your phone/laptop to **ParkingCam-Setup-XXXXXX**, password
   **parking123**. Open **http://192.168.4.1** if the setup page does not open by itself.
   Choose **Configure WiFi**, select a 2.4 GHz router with Internet, enter its password
   and save. Up to five profiles are stored in ESP32 NVS and reused after restart.
   Saving adds a profile; saving the same SSID updates only its password. The setup
   AP closes after a successful save/connect. Accept staying connected to the setup
   AP even if the phone says it has no Internet.
6. To change networks, hold **BOOT (GPIO0) for 3 seconds while the sketch is running**,
   then release and reconnect to the setup AP. Do not hold BOOT across reset/power-on:
   that selects the chip's firmware download mode instead. The board also opens the
   fallback portal after about 30 seconds offline (after any current connection attempt).
   BOOT opens manual setup indefinitely. Manual setup and an automatic portal with
   a connected client stay open until Save/Exit; an idle automatic portal closes
   after 90 seconds and resumes trying saved networks. No station retries run while
   the portal owns Wi-Fi, avoiding the old STA-busy configuration failure.
   The home page lists saved SSIDs without displaying their passwords.
7. Wait for `Server ready`, then call the POST trigger. Check Serial Monitor and the
   normal web dashboard. Capture starts only for a `capture` command, not arbitrary
   incoming status or heartbeat messages.

The portal uses [WiFiManager](https://github.com/tzapu/WiFiManager) in nonblocking
mode so DNS/HTTP can be serviced alongside WebSocket polling. It remains available
for Wi-Fi setup even if camera initialization fails. Changing Wi-Fi may interrupt
the current socket; the camera reconnects automatically. The setup page changes
router credentials only; server token and trusted CA stay in the ignored `config.h`.
Legacy `WIFI_SSID` / `WIFI_PASSWORD` constants in an older `config.h` are no longer used.

`MultiWifi.h` tries the last successful saved SSID first and then each remaining
saved profile, with a 15-second connection timeout per profile. Connection attempts
are asynchronous; the driver searches for that specific SSID. A standalone background
scan is intentionally avoided because it timed out on this S3 camera during reboot tests. It never joins an unknown AP and does not switch away from a
working network just because another one is stronger. Only 2.4 GHz WPA/WPA2 Personal or open networks are covered; hidden SSIDs are
not validated, and enterprise login and
Internet reachability checks are not implemented. A router with no Internet may
remain connected until Wi-Fi itself fails.

The previous SDK Wi-Fi profile is imported once into `parking-wifi` NVS, preserving
existing credentials. Private presets may be added in the ignored `wifi-private.h`
using `wifi-private.example.h`; existing NVS password updates take priority. Never
commit the private header or firmware binaries containing its credentials. A blank
password submitted on Setup means an open network, not reuse of the old password.
At five profiles, an additional new one is not persisted; update an existing SSID
instead. Automatic retries use RAM settings to avoid rewriting SDK flash each time.

If the device receives `ready` and immediately disconnects with close code 1002
(`invalid opcode`), check the string passed to `setExtraHeaders()`: do not append
a trailing CRLF. WebSockets 2.7.2 adds that separator itself; an extra blank line
ends the HTTP upgrade headers early and leaves plain header text in the WS stream.

Alternatively, from `firmware/esp32_camera`, run `pio run -e esp32s3_camera` and
`pio run -e esp32s3_camera -t upload`. The PlatformIO file pins the tested dependencies.
For local LAN development only, set `WS_TLS=false`, `WS_PORT=8000`, `WS_BASE_PATH=""`
and `WS_HOST` to the computer's LAN IP. `localhost` on an ESP32 refers to the ESP32.

## Safety protocol extension

PCB firmware announces `{"type":"hello","safety_version":2}` after WS connect.
The backend also accepts legacy version 1 and camera-only clients. Deploy the backend
before uploading v2 firmware. Settings are normalized with defaults for existing DB rows,
without replacing the saved capture schedule, and persisted in ESP32 NVS.

Version 2 telemetry includes `hardware_profile=pcb-v2.1.1-float`, MQ-2 mV,
`temperature_c` (null when invalid), `temperature_valid`, raw/debounced float state,
`flood_alarm`, `flood_test`, `gate_state`, `gate_angle`, `servo_ok` and `lcd_ok`.
Gate states are `unknown`, `raising`, `raised_assumed`, `closing`, `closed_assumed`, `fault`.
The servo has no position feedback. These are command/time estimates, never verified positions.
Telemetry is sent every five seconds and on alarm/gate transitions.

Authenticated `/control` GET/PUT and `/command` POST routes keep their existing paths.
Commands: `test_alarm` (10s, no gate motion), `silence` (60s), `resume`,
`test_flood` (10s simulation that raises the gate), `reset_gate` (dry-only lowering).
The latter two require firmware version 2. A matching `command_ack` has `status=applied`
or `status=rejected` plus a reason. Applied acknowledges logic execution, not physical movement.
Firmware itself rejects a wet/unsettled reset even if the web displayed an older dry sample.

Fire is MQ-2 OR valid DS18B20 over threshold, with hold/hysteresis; it never raises
the flood gate. A debounced wet float raises and latches the gate. Flood sound stops after
the raising interval; a concurrent fire remains audible. The gate only lowers after a dry
hold and explicit reset. Local FreeRTOS sensing and LCD tasks continue through network or
camera failure. See [PCB wiring, calibration and demo sequence](demo-setup.md).

## Regression tests

From `backend`: `python -m pytest -q`. Tests use temporary SQLite and mocked vision
and Telegram: command delivery, request correlation, persistence, authentication,
busy handling, upload failures, duplicate connections, heartbeats and reconnects.
They do not require production secrets or send messages to the real Telegram chat.
