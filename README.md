# Smart Parking Garage

A FastAPI backend and ESP32-S3 camera with configurable parking regions, AI plate/occupancy analysis, curbside gap surveys and an interactive React/3D dashboard. Fixed-space visits support billing, monthly passes and Telegram events. The original PCB now combines an I2C LCD1602, DS18B20, MQ-2, a two-wire float on GPIO42, a timed flood-gate servo and an external GPIO40 buzzer driver. Local fire/flood logic works independently of the cloud, with telemetry, calibration and guarded gate controls on the web. See the [complete demo setup and wiring](docs/demo-setup.md).

```
backend/   FastAPI + SQLAlchemy (MySQL) + OpenAI + Telegram
frontend/  Vite + React dashboard (no login)
```

## How it works

1. The server can push a capture command over WebSocket to an ESP32-S3, which sends a JPEG back on the same connection. Existing upload clients can still call `POST /api/parking/check`. See [camera WebSocket setup and ESP32 code](docs/camera-websocket.md).
2. OpenAI vision returns occupancy, readable plates and objects for drawn regions (legacy default: four left-to-right slots). Curbside mode instead rectifies one calibrated strip and reports visible gaps without billing sessions.
3. The result is saved as a JSON snapshot in the `snapshots` table.
4. The scan is compared with the open sessions in `parking_sessions`:
   - **new plate** → session opened, Telegram "🚗 Car entered"
   - **plate still there** → `last_seen_at` updated; marked **parked** once the stay is over 5 minutes
   - **plate gone** → session closed at the first absent scan, bill calculated, Telegram "🏁 Car left". A transient unreadable plate can fragment a visit; the paper's grace-rule experiment is not deployed.
5. Billing is counted from arrival, using the server's clock:
   - 5 min or less → stop, **$0**
   - otherwise **$1 per full hour**, plus **$0.50** if the leftover is under 30 min, or **$1** if it is 30 min or more

   Examples: 20 min → $0.50 · 45 min → $1 · 1h10 → $1.50 · 1h40 → $2
6. **Monthly passes:** a plate with a pass in the `subscriptions` table is never billed while the pass is valid. The pass is checked against the date of each scan, and both the start date and the end date count as valid days. Passes are added and removed on the dashboard's **Monthly passes** page.
7. **Blocked slots:** OpenAI also reports objects in a slot that are not cars (a motorbike, a chair, a box, ...). When a slot becomes blocked, Telegram gets "🚧 Slot N is blocked". When the object is gone, it gets "✅ Slot N is clear again". There is one message per change, not one per scan.

8. Automatic capture can be enabled on the web (default off, interval 60 seconds). The backend scheduler keeps running when the browser closes; photo-only and AI modes are separate. The local MQ alarm does not wait for that interval or an AI response.

Vision instructions are in `backend/app/prompts.py` and `backend/app/services/vision.py`; rules are in `backend/app/config.py`. Device thresholds and capture settings are stored in `camera_controls`.

## Backend setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in DB, OpenAI and Telegram values
```

Create the database once. The tables are created automatically on startup, and columns added in later versions (e.g. `parking_sessions.subscribed`) are added to an existing database the same way:

```sql
CREATE DATABASE smart_parking CHARACTER SET utf8mb4;
```

> If you use the `db` service from `docker-compose.yml`, MySQL is on host port **3307**. Set `DB_PORT=3307` and `DB_USER=root` in `.env`.

Run:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

API docs: http://localhost:8000/docs

Test with a photo:

```bash
curl -F "image=@garage.jpg" http://localhost:8000/api/parking/check
```

Run the tests (they use SQLite and mock OpenAI and Telegram, so no keys are needed):

```bash
python -m pytest -q
```

### Telegram

1. Create a bot with @BotFather and copy the token into `TELEGRAM_BOT_TOKEN`.
2. Add the bot to your channel **as an admin**.
3. Set `TELEGRAM_CHAT_ID` to `@your_channel` (public channel) or the numeric id, e.g. `-100…`.

## Frontend setup

```bash
cd frontend
npm ci
npm run dev            # http://127.0.0.1:5173
```

The local dashboard proxies `/api` to the deployed backend at
`https://iota-api-ctxt6.ondigitalocean.app/ai-iot`. To use another backend, copy
`.env.example` to `.env.local` and set `API_PROXY_TARGET` (for example,
`http://127.0.0.1:8000`). Leave `VITE_API_BASE_URL` empty to use the proxy.

The overview shows the latest camera photo above the four parking spaces. **Test
camera** requests one photo, saves it, and updates the image when it arrives. This
button does not run parking analysis or send Telegram messages. The previous photo
stays visible during capture, after a failure, and while the camera is offline.
Reloading the page also restores the latest saved photo.

Press **Analyze AI** to send the exact displayed photo to the existing
`POST /api/parking/check` pipeline. The photo stays fixed during analysis, both action
buttons prevent overlapping clicks, and successful analysis immediately reloads the
parking layout, counts and session history. This action uses OpenAI, commits parking
sessions and sends the configured Telegram change notifications. It does not request
a new camera capture and can also analyze a saved photo while the camera is offline.
There is no automatic analysis retry; if the response is interrupted, check refreshed
parking status before retrying. Point the camera at the full garage before capturing.

Camera access uses the server-side `CAMERA_WS_TOKEN`, read automatically from the
existing `backend/.env.camera` file, or from the frontend server environment. It must
match the deployed backend and ESP32. Never put this key in a `VITE_*` variable.
The local proxy binds to loopback and only exposes camera status, latest image and
photo-only snapshot actions. Static hosting of `dist` needs an equivalent authenticated
server-side proxy; the camera key is not embedded in the browser bundle.

The backend automatically creates `camera_images`, retaining one latest JPEG per
device (replaced by the next snapshot or normal camera analysis). RAM-only `/preview`
tests remain separate and do not update this table.

```bash
npm test               # proxy tests and mocked browser tests; no physical captures
npm run build
```

Browser tests use installed Microsoft Edge on Windows, or Playwright Chromium on
other platforms (`npx playwright install chromium` if needed).

## API

### Unmarked curbside gap surveys

In **Parking area**, select **Curbside · find free gaps**. Load a fixed-camera photo
and draw one straight, planar curb strip in this order: **A-left → A-right → B-right
→ B-left**. A and B are the two ends along the curb; the first/last edges span the
parking width. This is one monitored road region, not a collection of fixed bays.
The mode appears once the backend supports it. Release any active fixed-bay sessions
before switching modes; saving a different mode does not close or bill them.

Optionally enter the measured ground length from A to B. With calibration, the server
uses a projective transform to rectify the strip into normalized ground coordinates.
For each detected car or blocking object's ground footprint it projects a longitudinal
interval, merges overlapping intervals, removes explicitly hidden/uncertain road and
finds the remaining gaps. Gap length is `(end - start) * measured curb length`.
A potential fit requires `vehicle_length_m + 2 * clearance_m` (defaults 4.5 m + 2 ×
0.5 m). End-of-strip gaps can be excluded. Capacity is a conservative length-only
estimate, using that same full allowance per vehicle. No measured length means
percentages only: metres, suitability and capacity are null, never inferred from
assumed car sizes or image pixels.

Use **Test camera → Analyze AI**, or send a photo through Postman to the existing
`POST /api/parking/check`. Normal WebSocket analysis captures use the same mode.
AI supplies vehicle/obstacle ground footprints, confidence and road visibility;
the server computes the gaps. Fully/partly hidden vehicle extents and low-confidence
footprints conservatively make the strip uncertain. Partial coverage without explicit
uncertainty regions also withholds free-gap claims. Invalid geometry/provider failures
keep the previous result. A layout revision change during analysis rejects the scan.

Overview shows the exact analyzed image with vehicle/gap/uncertainty overlays, a gap
table, and a rectified 3D strip with cars, obstacles and candidate gaps. The latest
observation and its JPEG survive reload/restart; each successful survey replaces the
previous one. Changing calibration invalidates the old observation. The image API is
`GET /api/parking/curbside/image.jpg?analysis_id=...`, protected by `X-Camera-Token`
and a matching active layout revision. The local proxy keeps that token server-side.

Curbside responses use `mode: "curbside"`, `snapshot_id: null`, `slots: []`, empty
fixed-bay events, and a `curbside` observation. `GET /api/parking/status` returns the
same observation, plus detected-vehicle / suitable-gap / uncertainty counts. Gap surveys
do not modify fixed-bay snapshots, sessions, billing or Telegram notifications. The
existing fixed-space mode continues to track parking sessions normally.

This is an image-based estimate: a clear view of the road is necessary. Four-corner
calibration assumes one straight planar strip, a fixed camera and correct ground
measurements; it cannot recover occluded road or infer surveyed geometry from one
photo. Suitability compares longitudinal length, not steering clearance. Backend
startup adds nullable `parking_layouts.settings` and creates `curbside_observations`.

### Parking area calibration

Open **Parking area** (`/configuration`) in the local dashboard. Use the latest saved
camera snapshot, or upload a JPEG/PNG/WebP reference (up to 10 MB / 20 megapixels).
Choose **Add space**, then click four corners in clockwise or counterclockwise order.
Name each space, use **Redraw space** to adjust its corners without changing its ID,
and press **Save parking area**. There can be 1–32 convex, non-overlapping spaces.
The backend persists the reference image, normalized coordinates and a revision ID.
Saving an outdated revision returns 409; removing a space with an active session also
returns 409 until that session is released. Saving geometry does not end sessions.

After saving, capture a fresh photo and press **Analyze AI**. Configured mode sends
the original photo and a copy annotated with region IDs to vision. Detected ground
centers use full-image `(x, y)` coordinates and are assigned to the polygons, so vertical,
horizontal and angled arrangements share the same processing path. The overview
shows an interactive 3D floor plan using those regions; the original garage model remains the
default until the first configuration is saved. AI detection and plate reading still
depend on visibility; calibration is not a guarantee of recognition accuracy.

The configured 3D viewer builds each bay's floor mesh from its four saved corners,
preserves the reference image aspect ratio, and places procedural cars or barriers
by stable space ID. Car axes follow the longer direction of their regions and the
vehicle footprints fit inside each polygon. Saving a different layout rebuilds the
floor plan; updated AI occupancy changes vehicles and status without resetting the
current camera view. Click a bay or its space button for session details, drag to
orbit, scroll/pinch to zoom, or use **Top view**, **3D view** and **Reset view**.
Three.js is loaded only when the configured viewer opens. Graphics resources are
disposed on update/unmount, with a selectable 2D map available if WebGL is unavailable.

The 3D positions represent the drawn image regions. A single photo does not provide
surveyed floor dimensions, remove perspective distortion, or determine actual vehicle
heading; heights, scale and front/back direction in the viewer are illustrative.

Keep camera position, orientation and framing fixed. A changed aspect ratio is rejected;
camera movement at the same aspect ratio needs manual recalibration. Phone EXIF
orientation is normalized before calibration/annotation. One active area/camera is
supported per deployment; the configured Camera ID selects the overview camera.
The same saved layout applies to Postman `POST /api/parking/check` and normal camera
analysis. Changing a layout during analysis rejects the old scan before parking writes.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/parking/layout` | active layout metadata; default is the legacy four-space garage |
| PUT | `/api/parking/layout` | authenticated multipart `config` (JSON: version, name, device_id, slots) plus optional `image` file; first save requires image |
| GET | `/api/parking/layout/image.jpg?version=...` | authenticated reference JPEG matching the saved revision |

Each slot is `{ "slot": 1, "name": "A1", "points": [[0.1,0.1],[0.4,0.1],[0.4,0.3],[0.1,0.3]] }`.
Coordinates are normalized to the full reference image, with `(0,0)` at top left.
Writes and reference-image reads require `X-Camera-Token`; the local proxy provides
it on the server. No key goes into the browser. The local save action uses
`X-Camera-Action: layout`. Backend startup creates `parking_layouts` automatically.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/parking/check` | multipart field `image`: analyze, store, diff, notify |
| POST | `/api/parking/slots/{slot}/release` | make a slot available by hand: ends the car's session (billed now), clears an object or unreadable car, notifies Telegram. Optional JSON body: `{"reason": "..."}` |
| GET | `/api/parking/status` | 4 slots with plate, time in, elapsed, parked/stop, fee so far |
| GET | `/api/sessions?limit=50` | latest sessions (all cars) |
| GET | `/api/cars?q=` | every car: visits, total time, total bill |
| GET | `/api/cars/{plate}/history` | one car's sessions |
| GET | `/api/subscriptions?q=` | monthly passes, each with `state`: `active`, `upcoming` or `expired` |
| POST | `/api/subscriptions` | add a pass. JSON body: `{"plate": "30A-12345", "start_date": "2026-12-01", "end_date": "2026-12-31", "owner_name": "optional", "note": "optional"}` |
| DELETE | `/api/subscriptions/{id}` | remove a pass |
| POST | `/api/alerts` | fire / flood sensor alert → funny Telegram message. JSON body: `{"type": "fire" \| "flood", "location": "optional", "details": "optional"}` |
| GET | `/api/health` | health check |
| WS | `/api/cameras/{device_id}/ws` | authenticated ESP32 connection; receives capture commands and sends binary JPEGs |
| GET | `/api/cameras` | connected cameras and latest capture result; requires `X-Camera-Token` |
| POST | `/api/cameras/{device_id}/capture` | push one capture command (202); requires `X-Camera-Token` |
| POST | `/api/cameras/{device_id}/preview` | test JPEG upload to RAM only (202), without AI/parking writes/Telegram; requires `X-Camera-Token` |
| GET | `/api/cameras/{device_id}/preview.jpg?request_id=...` | download that test JPEG; requires `X-Camera-Token` and matching request ID |
| POST | `/api/cameras/{device_id}/snapshot` | photo-only dashboard capture and latest-image storage (202); requires `X-Camera-Token` |
| GET | `/api/cameras/{device_id}/state` | online/pending state and saved latest-image metadata, including when offline; requires `X-Camera-Token` |
| GET | `/api/cameras/{device_id}/latest.jpg?request_id=...` | latest saved JPEG with matching request ID; requires `X-Camera-Token` |

### `POST /api/parking/check`

Called by the camera app about once a minute. Body is `multipart/form-data` with one field, `image`.

```bash
curl -X POST http://localhost:8000/api/parking/check \
  -F "image=@garage.jpg"
```

Returns the 4 slots (each with a `blocker` description or `null`) plus what changed in this scan (`entered`, `still_parked`, `left`, `blocked`, `cleared`). Returns `502` if OpenAI cannot be reached, and nothing is saved in that case.

### `POST /api/parking/slots/{slot}/release`

Makes slot 1–4 available by hand. The dashboard calls this from the **Release slot** button on each slot that is not free.

```bash
curl -X POST http://localhost:8000/api/parking/slots/2/release \
  -H "Content-Type: application/json" \
  -d '{"reason": "Car towed"}'
```

- The car's open session is closed now and billed with the normal rules. It is marked **manual**, and the history shows it as "(manual)".
- An object (e.g. a chair) or a car with an unreadable plate in that slot is cleared too.
- Telegram gets "🏁 Car left" (with the bill, the "ended manually" note and the reason) when there was a car, and "✅ Slot N is available again".
- **If the car or object is still physically there**, the next scans ignore it and send no new "entered" or "blocked" alert. This lasts until the slot is seen empty or a different car parks there. After that, tracking is normal again.
- Returns `409` if the slot is already free and `422` for a slot number outside 1–4.

### `POST /api/alerts`

Called by the fire / flood sensors. Sends a funny message to the Telegram channel.

| Field | Required | Notes |
|---|---|---|
| `type` | yes | `"fire"` or `"flood"` (anything else returns `422`) |
| `location` | no | free text, up to 200 characters |
| `details` | no | free text, up to 1000 characters |

```bash
# Flood
curl -X POST http://localhost:8000/api/alerts \
  -H "Content-Type: application/json" \
  -d '{"type": "flood", "location": "Garage A", "details": "Water on the floor near slot 3"}'

# Fire (only the required field)
curl -X POST http://localhost:8000/api/alerts \
  -H "Content-Type: application/json" \
  -d '{"type": "fire"}'
```

Success: `{"status": "sent", "type": "flood", "sent_at": "2026-12-03T12:10:44"}`.
If the message could not be delivered to Telegram, it returns `502` so the sensor can retry. The jokes are in `backend/app/services/alerts.py`.
