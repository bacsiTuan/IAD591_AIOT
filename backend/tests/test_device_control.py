import asyncio
from time import sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import get_settings
from app.main import app
from app.models import DeviceEvent, ParkingSession, Snapshot
from app.services import device_control as service
from app.services.device_control import DeviceRuntime, DeviceSettings, save_control
from app.services.cameras import camera_hub

HEADERS = {"X-Camera-Token": "test-safety-device-token"}
BASE = "/api/cameras/garage-1"


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_ws_token", HEADERS["X-Camera-Token"])


def hello(ws):
    assert ws.receive_json()["type"] == "ready"
    ws.send_json({"type": "hello", "safety_version": 1})
    config = ws.receive_json()
    assert config["type"] == "device_config"
    return config


def telemetry(version, **values):
    return {"type": "telemetry", "config_version": version, "uptime_seconds": 150,
            "mq2_mv": 1700, "mq135_mv": 900, "warming_up": False,
            "sensor_alarm": True, "test_alarm": False, "buzzer_on": True,
            "silenced": False, "alarm_id": "boot-1", "rssi": -55, "free_heap": 150000,
            **values}


def wait_notification(client, expected):
    for _ in range(100):
        state = client.get(BASE + "/control", headers=HEADERS).json()
        if state["notification_status"] == expected:
            return state
        sleep(.01)
    pytest.fail("Notification state did not settle")


def test_settings_default_persist_validate_and_require_token(db):
    with TestClient(app) as client:
        assert client.get(BASE + "/control").status_code == 401
        state = client.get(BASE + "/control", headers=HEADERS).json()
        assert state["settings"]["auto_capture"] is False
        assert state["settings"]["interval_seconds"] == 60
        settings = {**state["settings"], "interval_seconds": 30, "auto_capture": True}
        saved = client.put(BASE + "/control", headers=HEADERS, json=settings).json()
        assert saved["version"] != state["version"]
        for bad in [{"interval_seconds": 0}, {"mq2_threshold_mv": 100, "hysteresis_mv": 150}, {"unknown": 1}]:
            assert client.put(BASE + "/control", headers=HEADERS, json={**settings, **bad}).status_code == 422
        assert client.get(BASE + "/control", headers=HEADERS).json()["settings"] == settings
        assert client.post(BASE + "/command", headers=HEADERS, json={"action": "test_alarm"}).status_code == 404


def test_commands_require_firmware_support_and_matching_ack(db):
    with TestClient(app) as client, client.websocket_connect(BASE + "/ws", headers=HEADERS) as ws:
        ws.receive_json()
        assert client.post(BASE + "/command", headers=HEADERS, json={"action": "test_alarm"}).status_code == 409
        ws.send_json({"type": "hello", "safety_version": 1})
        ws.receive_json()
        command = client.post(BASE + "/command", headers=HEADERS, json={"action": "test_alarm"}).json()
        assert ws.receive_json()["request_id"] == command["request_id"]
        assert client.post(BASE + "/command", headers=HEADERS, json={"action": "silence"}).status_code == 409
        ws.send_json({"type": "command_ack", "request_id": "wrong", "status": "applied"})
        assert ws.receive_json()["code"] == "unexpected_ack"
        assert client.get(BASE + "/control", headers=HEADERS).json()["last_command"]["status"] == "requested"
        ws.send_json({"type": "command_ack", "request_id": command["request_id"], "status": "applied"})
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        assert client.get(BASE + "/control", headers=HEADERS).json()["last_command"]["status"] == "applied"
        assert client.post(BASE + "/command", headers=HEADERS, json={"action": "disable_sensors"}).status_code == 422


def test_settings_delivery_telemetry_validation_and_no_parking_writes(db, monkeypatch):
    notify = AsyncMock(return_value=True)
    monkeypatch.setattr(service.telegram, "send_message", notify)
    with TestClient(app) as client, client.websocket_connect(BASE + "/ws", headers=HEADERS) as ws:
        config = hello(ws)
        settings = {**config["settings"], "mq2_threshold_mv": 1800}
        updated = client.put(BASE + "/control", headers=HEADERS, json=settings).json()
        assert ws.receive_json()["version"] == updated["version"]
        ws.send_json(telemetry(updated["version"], sensor_alarm=False, buzzer_on=False))
        assert ws.receive_json()["type"] == "telemetry_ack"
        state = client.get(BASE + "/control", headers=HEADERS).json()
        assert state["telemetry"]["config_version"] == updated["version"]
        assert state["telemetry"]["mq2_mv"] == 1700
        assert state["telemetry_at"].endswith("Z")
        ws.send_json(telemetry(updated["version"], mq2_mv=6000))
        assert ws.receive_json()["code"] == "invalid_telemetry"
        assert db.scalar(select(func.count()).select_from(Snapshot)) == 0
        assert db.scalar(select(func.count()).select_from(ParkingSession)) == 0
        assert not notify.called


def test_alarm_deduplicated_across_reconnect_and_clear_logged(db, monkeypatch):
    notify = AsyncMock(return_value=True)
    monkeypatch.setattr(service.telegram, "send_message", notify)
    with TestClient(app) as client:
        with client.websocket_connect(BASE + "/ws", headers=HEADERS) as ws:
            config = hello(ws)
            ws.send_json(telemetry(config["version"]))
            assert ws.receive_json()["type"] == "telemetry_ack"
            wait_notification(client, "sent")
        with client.websocket_connect(BASE + "/ws", headers=HEADERS) as ws:
            config = hello(ws)
            ws.send_json(telemetry(config["version"]))
            assert ws.receive_json()["type"] == "telemetry_ack"
        with client.websocket_connect(BASE + "/ws", headers=HEADERS) as ws:
            config = hello(ws)
            ws.send_json(telemetry(config["version"], sensor_alarm=False, buzzer_on=False))
            assert ws.receive_json()["type"] == "telemetry_ack"
        assert notify.call_count == 1
        assert "SMOKE / GAS" in notify.call_args.args[0]
        assert db.scalar(select(func.count()).select_from(DeviceEvent)) == 2
        state = client.get(BASE + "/control", headers=HEADERS).json()
        assert not state["connected"] and state["telemetry"]["sensor_alarm"] is False


def test_failed_test_notification_retries_after_cooldown(db, monkeypatch):
    clock = [100]
    monkeypatch.setattr(service, "monotonic", lambda: clock[0])
    notify = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(service.telegram, "send_message", notify)
    with TestClient(app) as client, client.websocket_connect(BASE + "/ws", headers=HEADERS) as ws:
        config = hello(ws)
        report = telemetry(config["version"], sensor_alarm=False, test_alarm=True)
        ws.send_json(report)
        assert ws.receive_json()["type"] == "telemetry_ack"
        wait_notification(client, "failed")
        ws.send_json(report)
        assert ws.receive_json()["type"] == "telemetry_ack"
        sleep(.02)
        assert notify.call_count == 1
        clock[0] += 31
        ws.send_json(report)
        assert ws.receive_json()["type"] == "telemetry_ack"
        wait_notification(client, "sent")
        assert notify.call_count == 2 and "TEST ALARM" in notify.call_args.args[0]


def test_scheduler_waits_interval_skips_busy_and_never_replays_backlog(db, monkeypatch):
    runtime = DeviceRuntime()
    connection = SimpleNamespace(ready=True, pending=None)
    monkeypatch.setattr(camera_hub, "connections", {"garage-1": connection})
    request = AsyncMock()
    monkeypatch.setattr(camera_hub, "request_capture", request)
    save_control("garage-1", DeviceSettings(auto_capture=True, interval_seconds=60))

    async def run():
        await runtime.tick(0)
        await runtime.tick(59)
        assert not request.called
        await runtime.tick(60)
        assert request.call_count == 1 and request.call_args.kwargs["snapshot"] is False
        connection.pending = {"status": "processing"}
        await runtime.tick(120)
        connection.pending = None
        await runtime.tick(121)
        assert request.call_count == 1
        await runtime.tick(1000)
        assert request.call_count == 2
        save_control("garage-1", DeviceSettings(auto_capture=False))
        await runtime.tick(2000)
        assert request.call_count == 2
    asyncio.run(run())


def test_scheduler_respects_area_analysis_lock_and_snapshot_mode(db, monkeypatch):
    runtime = DeviceRuntime()
    monkeypatch.setattr(camera_hub, "connections", {"garage-1": SimpleNamespace(ready=True, pending=None)})
    request = AsyncMock()
    monkeypatch.setattr(camera_hub, "request_capture", request)
    layout = {"configured": True, "device_id": "other"}
    monkeypatch.setattr(service, "get_layout", lambda: layout)
    save_control("garage-1", DeviceSettings(auto_capture=True, interval_seconds=15, capture_mode="snapshot"))

    async def run():
        await runtime.tick(0)
        await runtime.tick(20)
        assert not request.called and runtime.schedule_errors["garage-1"]
        layout["device_id"] = "garage-1"
        await runtime.tick(21)
        from app.routers.parking import _analysis_lock
        async with _analysis_lock:
            await runtime.tick(36)
            assert not request.called
        await runtime.tick(51)
        assert request.call_args.kwargs["snapshot"] is True
    asyncio.run(run())
