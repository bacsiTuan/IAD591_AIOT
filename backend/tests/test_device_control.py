import asyncio
from time import sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import get_settings
from app.main import app
from app.models import CameraControl, DeviceEvent, ParkingSession, Snapshot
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


def pcb_telemetry(version, **values):
    fields = dict(hardware_profile="pcb-v2.1.1-float", mq135_mv=None,
                  temperature_c=25.5, temperature_valid=True, float_level=1,
                  float_ready=True, float_wet=False, flood_alarm=False, flood_test=False,
                  gate_state="closed_assumed", gate_angle=10, servo_ok=True, lcd_ok=True,
                  sensor_alarm=False, buzzer_on=False)
    return telemetry(version, **{**fields, **values})


def pcb_hello(ws):
    assert ws.receive_json()["type"] == "ready"
    ws.send_json({"type": "hello", "safety_version": 2})
    return ws.receive_json()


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


def test_existing_settings_backfill_without_losing_capture_schedule(db):
    old = DeviceSettings(auto_capture=True, interval_seconds=120).model_dump()
    for key in ("temperature_threshold_c", "temperature_hysteresis_c", "float_wet_level", "float_debounce_ms",
                "float_clear_ms", "servo_closed_angle", "servo_raised_angle", "servo_travel_ms"):
        old.pop(key)
    db.add(CameraControl(device_id="garage-1", version="a"*32, settings=old)); db.commit()
    state = service.read_control("garage-1")
    assert state["settings"]["auto_capture"] and state["settings"]["interval_seconds"] == 120
    assert state["settings"]["float_wet_level"] == 0 and state["settings"]["servo_raised_angle"] == 100
    assert state["version"] != "a"*32
    assert service.read_control("garage-1")["version"] == state["version"]


@pytest.mark.parametrize("bad", [{"float_wet_level": 2}, {"servo_closed_angle": 100},
                                  {"temperature_threshold_c": 10}, {"float_debounce_ms": 0},
                                  {"servo_travel_ms": 0}, {"servo_raised_angle": 181}])
def test_pcb_setting_boundaries(db, bad):
    with TestClient(app) as client:
        assert client.put(BASE+"/control", headers=HEADERS, json={**DeviceSettings().model_dump(), **bad}).status_code == 422


def test_pcb_telemetry_validates_peripherals_and_keeps_camera_workflow(db, monkeypatch):
    notify = AsyncMock(return_value=True); monkeypatch.setattr(service.telegram,"send_message",notify)
    with TestClient(app) as client, client.websocket_connect(BASE+"/ws",headers=HEADERS) as ws:
        config = pcb_hello(ws)
        report = pcb_telemetry(config["version"])
        ws.send_json(report); assert ws.receive_json()["type"] == "telemetry_ack"
        state = client.get(BASE+"/control",headers=HEADERS).json()
        assert state["safety_version"] == 2 and state["telemetry"]["temperature_c"] == 25.5
        assert state["telemetry"]["gate_state"] == "closed_assumed"
        for bad in [{**report,"temperature_c":None}, {k:v for k,v in report.items() if k!="float_ready"},
                    {**report,"gate_state":"confirmed_closed"}, {**report,"float_level":5}]:
            ws.send_json(bad); assert ws.receive_json()["code"] == "invalid_telemetry"
        ws.send_json({**report,"temperature_c":None,"temperature_valid":False})
        assert ws.receive_json()["type"] == "telemetry_ack"
        assert not notify.called
        shot=client.post(BASE+"/snapshot",headers=HEADERS)
        assert shot.status_code == 202
        capture=ws.receive_json(); assert capture["type"] == "capture" and capture["request_id"] == shot.json()["request_id"]
        assert db.scalar(select(func.count()).select_from(ParkingSession)) == 0


def test_flood_dedup_and_fire_escalation_are_not_lost(db, monkeypatch):
    notify=AsyncMock(return_value=True); monkeypatch.setattr(service.telegram,"send_message",notify)
    with TestClient(app) as client, client.websocket_connect(BASE+"/ws",headers=HEADERS) as ws:
        version=pcb_hello(ws)["version"]
        flood=pcb_telemetry(version,flood_alarm=True,float_wet=True,float_level=0,gate_state="raised_assumed",gate_angle=100,alarm_id="boot-flood")
        ws.send_json(flood); assert ws.receive_json()["type"] == "telemetry_ack"
        wait_notification(client,"sent")
        assert "FLOOD ALERT" in notify.call_args.args[0] and "SMOKE / TEMPERATURE ALERT" not in notify.call_args.args[0]
        ws.send_json(flood); assert ws.receive_json()["type"] == "telemetry_ack"
        ws.send_json({**flood,"sensor_alarm":True,"alarm_id":"boot-fire"})
        assert ws.receive_json()["type"] == "telemetry_ack"; wait_notification(client,"sent")
        assert notify.call_count == 2 and "SMOKE / TEMPERATURE ALERT + FLOOD ALERT" in notify.call_args.args[0]
        ws.send_json(pcb_telemetry(version,alarm_id="boot-fire"))
        assert ws.receive_json()["type"] == "telemetry_ack"
        events=client.get(BASE+"/control",headers=HEADERS).json()["events"]
        assert len(events) == 3 and events[0]["kind"] == "alarm_clear"


def test_flood_commands_require_v2_and_device_can_reject_wet_reset(db):
    with TestClient(app) as client:
        with client.websocket_connect(BASE+"/ws",headers=HEADERS) as ws:
            hello(ws)
            for action in ("test_flood","reset_gate"):
                assert client.post(BASE+"/command",headers=HEADERS,json={"action":action}).status_code == 409
        with client.websocket_connect(BASE+"/ws",headers=HEADERS) as ws:
            pcb_hello(ws)
            command=client.post(BASE+"/command",headers=HEADERS,json={"action":"test_flood"}).json()
            assert ws.receive_json()["action"] == "test_flood"
            ws.send_json({"type":"command_ack","request_id":command["request_id"],"status":"applied"})
            ws.send_json({"type":"ping"}); assert ws.receive_json()["type"] == "pong"
            command=client.post(BASE+"/command",headers=HEADERS,json={"action":"reset_gate"}).json()
            assert ws.receive_json()["action"] == "reset_gate"
            ws.send_json({"type":"command_ack","request_id":command["request_id"],"status":"rejected","reason":"Float is wet"})
            ws.send_json({"type":"ping"}); assert ws.receive_json()["type"] == "pong"
            state=client.get(BASE+"/control",headers=HEADERS).json()
            assert state["last_command"]["status"] == "rejected" and state["last_command"]["reason"] == "Float is wet"


def test_flood_simulation_is_labelled_as_test(db, monkeypatch):
    notify=AsyncMock(return_value=True); monkeypatch.setattr(service.telegram,"send_message",notify)
    with TestClient(app) as client, client.websocket_connect(BASE+"/ws",headers=HEADERS) as ws:
        version=pcb_hello(ws)["version"]
        ws.send_json(pcb_telemetry(version,flood_alarm=True,flood_test=True,gate_state="raising",gate_angle=100))
        assert ws.receive_json()["type"] == "telemetry_ack"; wait_notification(client,"sent")
        assert "TEST ALARM" in notify.call_args.args[0] and "FLOOD ALERT" not in notify.call_args.args[0]


def test_telegram_fire_and_flood_work_with_local_outputs_disabled(db, monkeypatch):
    notify = AsyncMock(return_value=True)
    monkeypatch.setattr(service.telegram, "send_message", notify)
    with TestClient(app) as client, client.websocket_connect(BASE+"/ws", headers=HEADERS) as ws:
        ready = ws.receive_json()
        assert ready["supports_output_flags"] is True
        ws.send_json({"type":"hello", "safety_version":2})
        version = ws.receive_json()["version"]
        report = pcb_telemetry(version, buzzer_enabled=False, lcd_enabled=False,
                               lcd_ok=None, buzzer_on=False, test_alarm=True, alarm_id="notify-fire")
        ws.send_json(report)
        assert ws.receive_json()["type"] == "telemetry_ack"
        state = wait_notification(client, "sent")
        text = notify.call_args.args[0]
        assert "TEST ALARM - FIRE (simulated)" in text and "FLOOD ALERT" not in text
        assert "UTC+7" in text and "Temperature: 25.5 C" in text
        assert state["telemetry"]["buzzer_enabled"] is False
        assert state["telemetry"]["lcd_enabled"] is False
        ws.send_json(report)
        assert ws.receive_json()["type"] == "telemetry_ack"
        ws.send_json(pcb_telemetry(version, buzzer_enabled=False, lcd_enabled=False,
                                   lcd_ok=None, buzzer_on=False, flood_test=True, flood_alarm=True,
                                   gate_state="raising", gate_angle=100, alarm_id="notify-flood"))
        assert ws.receive_json()["type"] == "telemetry_ack"
        wait_notification(client, "sent")
        assert notify.call_count == 2
        text = notify.call_args.args[0]
        assert "TEST ALARM - FLOOD (simulated)" in text and "FLOOD ALERT" not in text
        assert "GPIO42=1" in text


@pytest.mark.parametrize("invalid", [
    {"buzzer_enabled":False, "buzzer_on":True},
    {"lcd_enabled":False, "lcd_ok":True},
])
def test_disabled_local_outputs_cannot_claim_active_hardware(invalid):
    with pytest.raises(ValueError):
        service.Telemetry.model_validate(pcb_telemetry("version", **invalid))
