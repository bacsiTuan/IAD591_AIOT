"""One-worker camera scheduling, persistent safety configuration and bounded event log."""
import asyncio
import logging
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.database import SessionLocal
from app.models import CameraControl, DeviceEvent
from app.services import telegram
from app.services.cameras import camera_hub
from app.services.layouts import get_layout

log = logging.getLogger(__name__)


class DeviceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_capture: bool = False
    interval_seconds: int = Field(default=60, ge=15, le=3600)
    capture_mode: Literal["snapshot", "analysis"] = "analysis"
    mq2_threshold_mv: int = Field(default=1500, ge=100, le=2400)
    mq135_threshold_mv: int = Field(default=1500, ge=100, le=2400)
    hysteresis_mv: int = Field(default=150, ge=20, le=500)
    warmup_seconds: int = Field(default=120, ge=30, le=3600)
    trigger_seconds: int = Field(default=3, ge=1, le=30)
    clear_seconds: int = Field(default=10, ge=3, le=120)
    temperature_threshold_c: float = Field(default=60, ge=30, le=100)
    temperature_hysteresis_c: float = Field(default=5, ge=1, le=20)
    float_wet_level: Literal[0, 1] = 0
    float_debounce_ms: int = Field(default=1000, ge=200, le=5000)
    float_clear_ms: int = Field(default=3000, ge=1000, le=30000)
    servo_closed_angle: int = Field(default=10, ge=0, le=180)
    servo_raised_angle: int = Field(default=100, ge=0, le=180)
    servo_travel_ms: int = Field(default=2000, ge=500, le=10000)

    @model_validator(mode="after")
    def thresholds(self):
        if min(self.mq2_threshold_mv, self.mq135_threshold_mv) <= self.hysteresis_mv:
            raise ValueError("Thresholds must exceed hysteresis")
        if self.servo_closed_angle == self.servo_raised_angle:
            raise ValueError("Closed and raised servo angles must differ")
        return self


class Telemetry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["telemetry"]
    config_version: str = Field(default="", max_length=32)
    uptime_seconds: int = Field(ge=0, le=4294967295)
    mq2_mv: int = Field(ge=0, le=3300)
    mq135_mv: int | None = Field(default=None, ge=0, le=3300)  # Legacy v1 firmware only.
    hardware_profile: Literal["legacy-mq", "pcb-v2.1.1-float"] = "legacy-mq"
    temperature_c: float | None = Field(default=None, ge=-55, le=125)
    temperature_valid: bool | None = None
    float_level: Literal[0, 1] | None = None
    float_ready: bool = False
    float_wet: bool = False
    flood_alarm: bool = False
    flood_test: bool = False
    gate_state: Literal["unknown", "closing", "closed_assumed", "raising", "raised_assumed", "fault"] = "unknown"
    gate_angle: int | None = Field(default=None, ge=0, le=180)
    servo_ok: bool | None = None
    lcd_ok: bool | None = None
    lcd_enabled: bool = True
    buzzer_enabled: bool = True
    warming_up: bool
    sensor_alarm: bool
    test_alarm: bool
    buzzer_on: bool
    silenced: bool
    alarm_id: str = Field(default="", max_length=80, pattern=r"^[A-Za-z0-9_-]*$")
    rssi: int = Field(ge=-127, le=0)
    free_heap: int = Field(ge=0)

    @model_validator(mode="after")
    def alarm_identity(self):
        if not self.buzzer_enabled and self.buzzer_on:
            raise ValueError("A disabled buzzer cannot report active output")
        if not self.lcd_enabled and self.lcd_ok is True:
            raise ValueError("A disabled LCD cannot report an active connection")
        if (self.sensor_alarm or self.test_alarm or self.flood_alarm or self.flood_test) and not self.alarm_id:
            raise ValueError("An active alarm needs an episode ID")
        if self.hardware_profile == "pcb-v2.1.1-float":
            required = {"temperature_c", "temperature_valid", "float_level", "float_ready", "float_wet",
                        "flood_alarm", "flood_test", "gate_state", "gate_angle", "servo_ok", "lcd_ok"}
            if not required.issubset(self.model_fields_set):
                raise ValueError("PCB firmware must report all peripheral states")
            if self.temperature_valid != (self.temperature_c is not None):
                raise ValueError("Temperature validity must agree with its value")
        return self


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ensure_control(db, device_id):
    row = db.get(CameraControl, device_id)
    if row is None:
        try:
            # Dashboard poll and WS hello may initialize the same camera concurrently.
            with db.begin_nested():
                row = CameraControl(device_id=device_id, version=uuid4().hex,
                                    settings=DeviceSettings().model_dump())
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.scalar(select(CameraControl).where(CameraControl.device_id == device_id).with_for_update())
            if row is None:
                raise
    # Add new JSON settings to existing rows without replacing schedules or old thresholds.
    normalized = DeviceSettings.model_validate(row.settings).model_dump()
    if normalized != row.settings:
        row.settings = normalized
        row.version = uuid4().hex
    return row


def read_control(device_id):
    with SessionLocal() as db:
        row = ensure_control(db, device_id)
        events = db.scalars(select(DeviceEvent).where(DeviceEvent.device_id == device_id)
                            .order_by(DeviceEvent.id.desc()).limit(10)).all()
        result = {"version": row.version, "settings": row.settings,
                  "telemetry": row.telemetry,
                  "telemetry_at": row.telemetry_at.isoformat() + "Z" if row.telemetry_at else None,
                  "notification_status": row.notification_status,
                  "events": [{"id": e.id, "kind": e.kind, "at": e.created_at.isoformat() + "Z",
                              "details": e.details} for e in events]}
        db.commit()
        return result


def save_control(device_id, settings):
    with SessionLocal() as db:
        row = ensure_control(db, device_id)
        row.settings = settings.model_dump()
        row.version = uuid4().hex
        db.commit()
    return read_control(device_id)


def store_telemetry(device_id, report):
    with SessionLocal() as db:
        row = ensure_control(db, device_id)
        previous = row.telemetry or {}
        alarm_fields = ("sensor_alarm", "test_alarm", "flood_alarm", "flood_test")
        active = any(getattr(report, key) for key in alarm_fields)
        changed = any(bool(previous.get(key)) != getattr(report, key) for key in alarm_fields)
        changed = changed or previous.get("alarm_id") != report.alarm_id
        if changed and (active or any(previous.get(key) for key in alarm_fields)):
            db.add(DeviceEvent(device_id=device_id, created_at=now(),
                               kind="alarm_test" if report.test_alarm or report.flood_test else "alarm_on" if active else "alarm_clear",
                               details=report.model_dump(exclude={"type"})))
            db.flush()
            # Keep at most 100 transition events per device, never an unbounded stream of samples.
            cutoff = db.scalar(select(DeviceEvent.id).where(DeviceEvent.device_id == device_id)
                               .order_by(DeviceEvent.id.desc()).offset(99).limit(1))
            if cutoff:
                db.execute(delete(DeviceEvent).where(DeviceEvent.device_id == device_id, DeviceEvent.id < cutoff))
        row.telemetry = report.model_dump(exclude={"type"})
        row.telemetry_at = now()
        should_notify = active and row.notified_alarm_id != report.alarm_id
        if should_notify and (previous.get("alarm_id") != report.alarm_id or row.notification_status is None):
            row.notification_status = "pending"
        config = {"version": row.version, "settings": row.settings}
        db.commit()
        return config, should_notify


def record_notification(device_id, alarm_id, delivered):
    with SessionLocal() as db:
        row = db.get(CameraControl, device_id)
        if row:
            if delivered:
                row.notified_alarm_id = alarm_id
            # A late response must not overwrite the status of a newer alarm.
            if row.telemetry and row.telemetry.get("alarm_id") == alarm_id:
                row.notification_status = "sent" if delivered else "failed"
            db.commit()


def format_device_alert(device_id, report):
    """Describe the observed state; simulated fire/flood never claims a real incident."""
    labels = []
    if report.sensor_alarm:
        labels.append("SMOKE / TEMPERATURE ALERT" if report.hardware_profile != "legacy-mq" else "SMOKE / GAS ALERT")
    real_flood = report.flood_alarm and (not report.flood_test or report.float_wet)
    if real_flood:
        labels.append("FLOOD ALERT")
    if report.test_alarm:
        labels.append("TEST ALARM - FIRE (simulated)")
    if report.flood_test:
        labels.append("TEST ALARM - FLOOD (simulated)")
    if not labels:
        labels.append("DEVICE ALERT")
    timestamp = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d %H:%M:%S UTC+7")
    lines = [" + ".join(labels), f"Device: {device_id}", f"Time: {timestamp}",
             f"MQ-2 ADC: {report.mq2_mv} mV",
             f"MQ warm-up: {'pending' if report.warming_up else 'complete'}"]
    if report.hardware_profile != "legacy-mq":
        temperature = f"{report.temperature_c:.1f} C" if report.temperature_valid else "unavailable"
        water = "wet input" if report.float_wet else "dry input" if report.float_ready else "unknown"
        lines.extend([f"Temperature: {temperature}", f"Water: {water}; GPIO42={report.float_level}",
                      f"Gate: {report.gate_state} (timed estimate, no position feedback)"])
    else:
        lines.append(f"MQ-135 ADC: {report.mq135_mv} mV")
    lines.append("Inspect the model. These readings do not confirm a fire, water depth or physical gate position.")
    return "\n".join(lines)


class DeviceRuntime:
    def __init__(self):
        self.task = None
        self.due = {}
        self.notice_attempts = {}
        self.schedule_errors = {}

    def reset_schedule(self, device_id):
        self.due.pop(device_id, None)
        self.schedule_errors.pop(device_id, None)

    async def telemetry(self, connection, report):
        try:
            config, notify = await run_in_threadpool(store_telemetry, connection.device_id, report)
            if report.config_version != config["version"]:
                await connection.send({"type": "device_config", **config})
            await connection.send({"type": "telemetry_ack"})
            key = (connection.device_id, report.alarm_id)
            if notify and monotonic() - self.notice_attempts.get(key, -100) >= 30:
                self.notice_attempts[key] = monotonic()
                # Bounded to one recent attempt per device; no credentials or images in messages.
                self.notice_attempts = {k: v for k, v in self.notice_attempts.items() if v > monotonic() - 300}
                text = format_device_alert(connection.device_id, report)
                try:
                    delivered = await telegram.send_message(text)
                except Exception:
                    delivered = False
                await run_in_threadpool(record_notification, connection.device_id, report.alarm_id, delivered)
        except Exception:
            log.warning("Device telemetry could not complete for %s", connection.device_id)

    async def tick(self, clock=None):
        current = monotonic() if clock is None else clock
        self.due = {key: value for key, value in self.due.items() if key in camera_hub.connections}
        if not camera_hub.connections:
            return
        layout = await run_in_threadpool(get_layout)
        for device_id, connection in list(camera_hub.connections.items()):
            if not connection.ready:
                continue
            control = await run_in_threadpool(read_control, device_id)
            config = control["settings"]
            if not config["auto_capture"]:
                self.due.pop(device_id, None)
                continue
            if layout["configured"] and layout["device_id"] != device_id:
                self.schedule_errors[device_id] = "Camera is not assigned to the active area"
                continue
            if device_id not in self.due:
                self.due[device_id] = current + config["interval_seconds"]
            if current < self.due[device_id]:
                continue
            # Never queue missed ticks or overlap a manual/automatic request.
            self.due[device_id] = current + config["interval_seconds"]
            from app.routers.parking import _analysis_lock
            if connection.pending is not None or _analysis_lock.locked():
                continue
            try:
                await camera_hub.request_capture(device_id, get_settings().camera_image_timeout_seconds,
                                                 snapshot=config["capture_mode"] == "snapshot")
                self.schedule_errors.pop(device_id, None)
            except HTTPException:
                self.schedule_errors[device_id] = "Capture could not be dispatched"

    async def run(self):
        while True:
            try:
                await self.tick()
            except Exception:
                log.warning("Automatic capture scheduler unavailable; retrying next tick")
            await asyncio.sleep(1)

    def start(self):
        self.task = asyncio.create_task(self.run())

    async def close(self):
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        self.due.clear()
        self.schedule_errors.clear()
        self.notice_attempts.clear()


device_runtime = DeviceRuntime()
