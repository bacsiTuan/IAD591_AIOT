import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable

from app.config import get_settings
from app.main import app
from app.models import CameraImage, ParkingSession, Snapshot
from app.routers import cameras, parking

HEADERS = {"X-Camera-Token": "image-test-key"}
DEVICE = "/api/cameras/garage-1"
JPEG = b"\xff\xd8a test jpeg\xff\xd9"


@pytest.fixture(autouse=True)
def camera_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_ws_token", HEADERS["X-Camera-Token"])


def forbid_processing(monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("A dashboard snapshot must not run AI/parking/Telegram")
    monkeypatch.setattr(cameras, "process_parking_image", forbidden)
    monkeypatch.setattr(parking.telegram, "send_many", forbidden)


def snapshot(client, ws, data=JPEG):
    response = client.post(DEVICE + "/snapshot", headers=HEADERS)
    assert response.status_code == 202
    command = ws.receive_json()
    assert command["type"] == "capture" and command["mode"] == "snapshot"
    ws.send_bytes(data)
    result = ws.receive_json()
    assert result["status"] == "completed" and result["mode"] == "snapshot"
    return response.json()["request_id"]


def test_snapshot_survives_camera_disconnect_and_hub_restart(db, monkeypatch):
    forbid_processing(monkeypatch)
    with TestClient(app) as client:
        assert client.get(DEVICE + "/state", headers=HEADERS).json()["latest_image"] is None
        with client.websocket_connect(DEVICE + "/ws", headers=HEADERS) as ws:
            ws.receive_json()
            request_id = snapshot(client, ws)
            state = client.get(DEVICE + "/state", headers=HEADERS).json()
            assert state["connected"] is True
            assert state["latest_image"]["request_id"] == request_id
            assert state["latest_image"]["source"] == "snapshot"
            assert state["latest_image"]["image_bytes"] == len(JPEG)
            assert state["latest_image"]["received_at"].endswith("+00:00")
        state = client.get(DEVICE + "/state", headers=HEADERS).json()
        assert state["connected"] is False and state["latest_image"]["request_id"] == request_id
    with TestClient(app) as restarted:
        image = restarted.get(DEVICE + "/latest.jpg?request_id=" + request_id, headers=HEADERS)
        assert image.status_code == 200 and image.content == JPEG
        assert image.headers["cache-control"] == "no-store"
    assert db.scalar(select(func.count()).select_from(CameraImage)) == 1
    assert db.scalar(select(func.count()).select_from(Snapshot)) == 0
    assert db.scalar(select(func.count()).select_from(ParkingSession)) == 0


def test_new_photo_replaces_old_one_and_old_id_cannot_fetch_new_bytes(db, monkeypatch):
    forbid_processing(monkeypatch)
    with TestClient(app) as client, client.websocket_connect(DEVICE + "/ws", headers=HEADERS) as ws:
        ws.receive_json()
        old_id = snapshot(client, ws)
        new_jpeg = b"\xff\xd8new photo\xff\xd9"
        new_id = snapshot(client, ws, new_jpeg)
        assert new_id != old_id
        assert client.get(DEVICE + "/latest.jpg?request_id=" + old_id, headers=HEADERS).status_code == 404
        assert client.get(DEVICE + "/latest.jpg?request_id=" + new_id, headers=HEADERS).content == new_jpeg
        assert db.scalar(select(func.count()).select_from(CameraImage)) == 1


def test_ram_preview_stays_isolated_from_persistent_image_storage(db, monkeypatch):
    forbid_processing(monkeypatch)
    def forbidden_store(*args):
        raise AssertionError("RAM preview must not write to the database")
    monkeypatch.setattr(cameras, "save_latest", forbidden_store)
    with TestClient(app) as client, client.websocket_connect(DEVICE + "/ws", headers=HEADERS) as ws:
        ws.receive_json()
        client.post(DEVICE + "/preview", headers=HEADERS)
        ws.receive_json()
        ws.send_bytes(JPEG)
        assert ws.receive_json()["status"] == "completed"
        assert client.get(DEVICE + "/state", headers=HEADERS).json()["latest_image"] is None
        assert db.scalar(select(func.count()).select_from(CameraImage)) == 0


def test_snapshot_storage_failure_retains_previous_photo_and_allows_retry(db, monkeypatch):
    forbid_processing(monkeypatch)
    with TestClient(app) as client, client.websocket_connect(DEVICE + "/ws", headers=HEADERS) as ws:
        ws.receive_json()
        old_id = snapshot(client, ws)
        original = cameras.save_latest
        def unavailable(*args):
            raise OSError("storage unavailable")
        monkeypatch.setattr(cameras, "save_latest", unavailable)
        client.post(DEVICE + "/snapshot", headers=HEADERS)
        ws.receive_json()
        ws.send_bytes(JPEG)
        assert ws.receive_json()["code"] == "image_storage_unavailable"
        assert client.get(DEVICE + "/latest.jpg?request_id=" + old_id, headers=HEADERS).content == JPEG
        monkeypatch.setattr(cameras, "save_latest", original)
        assert snapshot(client, ws) != old_id


@pytest.mark.parametrize("headers", [{}, {"X-Camera-Token": "wrong"}])
def test_all_new_image_routes_require_camera_authentication(db, headers):
    with TestClient(app) as client:
        assert client.get(DEVICE + "/state", headers=headers).status_code == 401
        assert client.get(DEVICE + "/latest.jpg?request_id=anything", headers=headers).status_code == 401
        assert client.post(DEVICE + "/snapshot", headers=headers).status_code == 401


def test_mysql_column_can_hold_images_larger_than_64_kib():
    ddl = str(CreateTable(CameraImage.__table__).compile(dialect=mysql.dialect()))
    assert "MEDIUMBLOB" in ddl
