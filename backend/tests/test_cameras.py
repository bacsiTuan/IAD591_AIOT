import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import get_settings
from app.main import app
from app.routers import cameras, parking
from app.services.vision import VisionError, normalize_slots

HEADERS = {"X-Camera-Token": "test-camera-token"}
WS = "/api/cameras/garage-1/ws"
CAPTURE = "/api/cameras/garage-1/capture"
JPEG = b"\xff\xd8test-jpeg\xff\xd9"


@pytest.fixture(autouse=True)
def camera_settings(monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_ws_token", HEADERS["X-Camera-Token"])


@pytest.fixture
def vision(monkeypatch):
    calls = []

    async def analyze(data, content_type):
        calls.append((data, content_type))
        raw = {"cars": [{"slot": 1, "x_center": 0.1, "plate": "30A-12345", "confidence": 0.95}]}
        return normalize_slots(raw), raw

    async def notify(messages):
        pass

    monkeypatch.setattr(parking, "analyze_image", analyze)
    monkeypatch.setattr(parking.telegram, "send_many", notify)
    return calls


def test_command_image_persists_existing_parking_flow(db, vision):
    with TestClient(app) as client:
        with client.websocket_connect(WS, headers=HEADERS) as ws:
            assert ws.receive_json()["type"] == "ready"
            response = client.post(CAPTURE, headers=HEADERS)
            assert response.status_code == 202
            command = ws.receive_json()
            assert command["type"] == "capture"
            assert command["request_id"] == response.json()["request_id"]
            ws.send_json({"type": "capture_started", "request_id": command["request_id"]})
            ws.send_bytes(JPEG)
            assert ws.receive_json()["type"] == "processing"
            result = ws.receive_json()
            assert result["status"] == "completed"
            assert result["request_id"] == command["request_id"]
            assert vision == [(JPEG, "image/jpeg")]
            status = client.get("/api/parking/status").json()
            assert status["slots"][0]["plate"] == "30A-12345"
            assert len(client.get("/api/sessions").json()) == 1
            camera = client.get("/api/cameras", headers=HEADERS).json()["cameras"][0]
            assert camera["pending"] is None
            assert camera["last_capture"]["snapshot_id"] == result["snapshot_id"]
            # Unsolicited or duplicate images must not run a billable AI scan.
            ws.send_bytes(JPEG)
            assert ws.receive_json()["code"] == "unexpected_image"
            assert len(vision) == 1
        assert client.get("/api/cameras", headers=HEADERS).json() == {"cameras": []}
        assert client.post(CAPTURE, headers=HEADERS).status_code == 404


def test_busy_capture_and_device_error_allow_retry(db):
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        assert client.post(CAPTURE, headers=HEADERS).status_code == 202
        command = ws.receive_json()
        assert client.post(CAPTURE, headers=HEADERS).status_code == 409
        ws.send_json({"type": "capture_error", "request_id": "wrong-id"})
        assert ws.receive_json()["code"] == "unexpected_message"
        assert client.post(CAPTURE, headers=HEADERS).status_code == 409
        ws.send_json({"type": "capture_error", "request_id": command["request_id"]})
        assert ws.receive_json()["code"] == "device_capture_failed"
        assert client.post(CAPTURE, headers=HEADERS).status_code == 202
        assert ws.receive_json()["request_id"] != command["request_id"]


def test_preview_returns_exact_jpeg_without_ai_db_or_telegram(db, vision, monkeypatch):
    from sqlalchemy import func, select
    from app.models import Snapshot

    async def forbidden_pipeline(*args, **kwargs):
        raise AssertionError("Preview must not invoke the parking/AI/Telegram pipeline")

    monkeypatch.setattr(cameras, "process_parking_image", forbidden_pipeline)
    monkeypatch.setattr(parking.telegram, "send_many", forbidden_pipeline)
    with TestClient(app) as client:
        with client.websocket_connect(WS, headers=HEADERS) as ws:
            ws.receive_json()
            assert client.get('/api/cameras/garage-1/preview.jpg?request_id=missing', headers=HEADERS).status_code == 404
            r = client.post('/api/cameras/garage-1/preview', headers=HEADERS)
            assert r.status_code == 202
            request_id = r.json()['request_id']
            assert r.json()['mode'] == 'preview'
            command = ws.receive_json()
            assert command['type'] == 'capture' and command['mode'] == 'preview'
            assert client.post(CAPTURE, headers=HEADERS).status_code == 409
            ws.send_bytes(JPEG)
            result = ws.receive_json()
            assert result == {'type': 'capture_result', 'request_id': request_id,
                              'status': 'completed', 'mode': 'preview', 'image_bytes': len(JPEG)}
            path = f'/api/cameras/garage-1/preview.jpg?request_id={request_id}'
            assert client.get(path).status_code == 401
            image = client.get(path, headers=HEADERS)
            assert image.status_code == 200 and image.content == JPEG
            assert image.headers['content-type'] == 'image/jpeg'
            assert image.headers['cache-control'] == 'no-store'
            assert client.get('/api/cameras/garage-1/preview.jpg?request_id=stale', headers=HEADERS).status_code == 409
            assert not vision
            assert db.scalar(select(func.count()).select_from(Snapshot)) == 0
            assert client.get('/api/sessions').json() == []
        assert client.get(path, headers=HEADERS).status_code == 404


def test_preview_failure_does_not_return_an_old_image(db, monkeypatch):
    async def forbidden_pipeline(*args, **kwargs):
        raise AssertionError('Preview must not invoke production processing')

    monkeypatch.setattr(cameras, 'process_parking_image', forbidden_pipeline)
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        first = client.post('/api/cameras/garage-1/preview', headers=HEADERS).json()['request_id']
        ws.receive_json()
        ws.send_bytes(JPEG)
        assert ws.receive_json()['status'] == 'completed'
        second = client.post('/api/cameras/garage-1/preview', headers=HEADERS).json()['request_id']
        ws.receive_json()
        ws.send_bytes(b'not a jpeg')
        assert ws.receive_json()['code'] == 'invalid_image'
        assert client.get(f'/api/cameras/garage-1/preview.jpg?request_id={second}', headers=HEADERS).status_code == 409
        # Only an explicit request for the older ID can retrieve the older JPEG.
        assert client.get(f'/api/cameras/garage-1/preview.jpg?request_id={first}', headers=HEADERS).content == JPEG


@pytest.mark.parametrize('headers', [{}, {'X-Camera-Token': 'incorrect'}])
def test_preview_trigger_requires_authentication(db, headers):
    with TestClient(app) as client:
        assert client.post('/api/cameras/garage-1/preview', headers=headers).status_code == 401


def test_processing_stays_busy_until_committed(db, vision, monkeypatch):
    release = asyncio.Event()
    original = cameras.process_parking_image

    async def delayed(data, content_type):
        await release.wait()
        return await original(data, content_type)

    monkeypatch.setattr(cameras, "process_parking_image", delayed)
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        client.post(CAPTURE, headers=HEADERS)
        ws.receive_json()
        ws.send_bytes(JPEG)
        assert ws.receive_json()["type"] == "processing"
        assert client.post(CAPTURE, headers=HEADERS).status_code == 409
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        client.portal.call(release.set)
        assert ws.receive_json()["status"] == "completed"


def test_disconnect_during_processing_does_not_cancel_scan(db, vision, monkeypatch):
    from app.services.cameras import camera_hub

    release = asyncio.Event()
    original = cameras.process_parking_image

    async def delayed(data, content_type):
        await release.wait()
        return await original(data, content_type)

    async def finish_scan():
        task = camera_hub.connections["garage-1"].processing_task
        release.set()
        await task

    monkeypatch.setattr(cameras, "process_parking_image", delayed)
    with TestClient(app) as client:
        with client.websocket_connect(WS, headers=HEADERS) as ws:
            ws.receive_json()
            client.post(CAPTURE, headers=HEADERS)
            ws.receive_json()
            ws.send_bytes(JPEG)
            assert ws.receive_json()["type"] == "processing"
            ws.close()
            client.portal.call(finish_scan)
        assert len(vision) == 1
        assert client.get("/api/parking/status").json()["slots"][0]["plate"] == "30A-12345"
        with client.websocket_connect(WS, headers=HEADERS) as ws:
            assert ws.receive_json()["type"] == "ready"


@pytest.mark.parametrize("data,code", [(b"", "invalid_image"), (b"not-jpeg", "invalid_image"),
                                       (JPEG * 3, "image_too_large")])
def test_bad_images_are_rejected_without_ai_calls(db, vision, monkeypatch, data, code):
    monkeypatch.setattr(cameras, "MAX_IMAGE_BYTES", len(JPEG) * 2)
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        client.post(CAPTURE, headers=HEADERS)
        ws.receive_json()
        ws.send_bytes(data)
        assert ws.receive_json()["code"] == code
        assert not vision
        assert client.post(CAPTURE, headers=HEADERS).status_code == 202
        ws.receive_json()


def test_vision_failure_is_reported_and_next_command_works(db, vision, monkeypatch):
    async def fail(data, content_type):
        raise VisionError("provider-secret-that-must-not-be-returned")

    monkeypatch.setattr(parking, "analyze_image", fail)
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        client.post(CAPTURE, headers=HEADERS)
        ws.receive_json()
        ws.send_bytes(JPEG)
        ws.receive_json()
        result = ws.receive_json()
        assert result["code"] == "vision_unavailable"
        assert "provider-secret" not in str(result)
        assert client.get("/api/sessions").json() == []
        assert client.post(CAPTURE, headers=HEADERS).status_code == 202
        ws.receive_json()


@pytest.mark.parametrize("headers", [{}, {"X-Camera-Token": "incorrect"}])
def test_token_required_for_http_and_ws(db, headers):
    with TestClient(app) as client:
        assert client.get("/api/cameras", headers=headers).status_code == 401
        assert client.post(CAPTURE, headers=headers).status_code == 401
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(WS, headers=headers):
                pass
        assert exc.value.code == 1008


def test_unconfigured_feature_is_disabled(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_ws_token", "")
    with TestClient(app) as client:
        assert client.post(CAPTURE, headers=HEADERS).status_code == 503
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(WS, headers=HEADERS):
                pass


def test_duplicate_device_rejected_and_other_camera_not_triggered(db):
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(WS, headers=HEADERS):
                pass
        with client.websocket_connect("/api/cameras/other/ws", headers=HEADERS) as other:
            other.receive_json()
            client.post(CAPTURE, headers=HEADERS)
            assert ws.receive_json()["type"] == "capture"
            other.send_json({"type": "ping"})
            assert other.receive_json() == {"type": "pong"}
            assert len(client.get("/api/cameras", headers=HEADERS).json()["cameras"]) == 2
        assert client.post(CAPTURE, headers=HEADERS).status_code == 409


@pytest.mark.parametrize("text", ["not-json", "[]", "null", '{"type": []}', '{"type": "unknown"}'])
def test_bad_control_messages_do_not_drop_connection(db, text):
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        ws.send_text(text)
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_missing_image_closes_connection_and_reconnect_works(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_image_timeout_seconds", 0.03)
    with TestClient(app) as client:
        with client.websocket_connect(WS, headers=HEADERS) as ws:
            ws.receive_json()
            client.post(CAPTURE, headers=HEADERS)
            ws.receive_json()
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 1011
        with client.websocket_connect(WS, headers=HEADERS) as ws:
            assert ws.receive_json()["type"] == "ready"


def test_idle_camera_is_removed(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_idle_timeout_seconds", 0.03)
    with TestClient(app) as client, client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.receive_json()
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1001


def test_invalid_device_ids(db):
    with TestClient(app) as client:
        assert client.post("/api/cameras/bad!id/capture", headers=HEADERS).status_code == 422
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/api/cameras/bad!id/ws", headers=HEADERS):
                pass
