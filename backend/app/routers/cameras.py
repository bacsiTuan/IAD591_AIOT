"""Server-pushed capture commands and JPEG uploads on the same WebSocket."""

import asyncio
import json
import logging
import re
from contextlib import suppress
from secrets import compare_digest
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from fastapi import APIRouter, Depends, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app.config import MAX_IMAGE_BYTES, get_settings
from app.routers.parking import process_parking_image
from app.services.cameras import CameraConnection, camera_hub, utc_now
from app.services.camera_images import latest_jpeg, latest_metadata, save_latest
from app.services.layouts import get_layout
from app.services.device_control import DeviceSettings, Telemetry, device_runtime, read_control, save_control

router = APIRouter(prefix="/api/cameras", tags=["cameras"])
log = logging.getLogger(__name__)
DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def authorize(token: str | None) -> None:
    expected = get_settings().camera_ws_token
    if not expected:
        raise HTTPException(503, "Camera control is disabled: set CAMERA_WS_TOKEN")
    if not token or not compare_digest(token.encode(), expected.encode()):
        raise HTTPException(401, "Invalid camera token")


def require_camera_token(x_camera_token: str | None = Header(default=None)) -> None:
    authorize(x_camera_token)


@router.get("", dependencies=[Depends(require_camera_token)])
async def list_cameras():
    return {"cameras": [c.status() for c in camera_hub.connections.values()]}


@router.post("/{device_id}/capture", status_code=202, dependencies=[Depends(require_camera_token)])
async def request_capture(device_id: str):
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    return await camera_hub.request_capture(device_id, get_settings().camera_image_timeout_seconds)


@router.post("/{device_id}/preview", status_code=202, dependencies=[Depends(require_camera_token)])
async def request_preview(device_id: str):
    """Capture a JPEG into RAM only. No AI, parking DB writes or notifications."""
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    return await camera_hub.request_capture(
        device_id, get_settings().camera_image_timeout_seconds, preview=True
    )


@router.post("/{device_id}/snapshot", status_code=202, dependencies=[Depends(require_camera_token)])
async def request_snapshot(device_id: str):
    """Dashboard test: capture and save the latest JPEG; no AI, parking sessions or Telegram."""
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    return await camera_hub.request_capture(
        device_id, get_settings().camera_image_timeout_seconds, snapshot=True
    )


@router.get("/{device_id}/control", dependencies=[Depends(require_camera_token)])
async def device_control(device_id: str):
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    result = await run_in_threadpool(read_control, device_id)
    connection = camera_hub.connections.get(device_id)
    return {**result, "device_id": device_id, "connected": bool(connection and connection.ready),
            "safety_supported": bool(connection and connection.safety_supported),
            "safety_version": connection.safety_version if connection else 0,
            "last_command": connection.last_command if connection else None,
            "schedule_error": device_runtime.schedule_errors.get(device_id)}


@router.put("/{device_id}/control", dependencies=[Depends(require_camera_token)])
async def configure_device(device_id: str, settings: DeviceSettings):
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    result = await run_in_threadpool(save_control, device_id, settings)
    device_runtime.reset_schedule(device_id)
    connection = camera_hub.connections.get(device_id)
    if connection and connection.ready and connection.safety_supported:
        await send_result(connection, {"type": "device_config", "version": result["version"], "settings": result["settings"]})
    return await device_control(device_id)


class DeviceCommand(BaseModel):
    action: Literal["test_alarm", "silence", "resume", "test_flood", "reset_gate"]


@router.post("/{device_id}/command", status_code=202, dependencies=[Depends(require_camera_token)])
async def device_command(device_id: str, body: DeviceCommand):
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    connection = camera_hub.connections.get(device_id)
    if not connection or not connection.ready:
        raise HTTPException(404, "Camera is offline")
    if not connection.safety_supported:
        raise HTTPException(409, "Upload the safety-enabled firmware first")
    if body.action in {"test_flood", "reset_gate"} and connection.safety_version < 2:
        raise HTTPException(409, "Upload the PCB float / LCD firmware before operating the flood gate")
    previous = connection.last_command
    if previous and previous["status"] == "requested":
        # Retry is explicit after 10 s; a lost acknowledgement is never labelled success.
        from datetime import datetime, timezone
        if (datetime.now(timezone.utc) - datetime.fromisoformat(previous["requested_at"])).total_seconds() < 10:
            raise HTTPException(409, "Wait for the previous device command acknowledgement")
    command = {"request_id": uuid4().hex, "action": body.action, "status": "requested", "requested_at": utc_now()}
    connection.last_command = command
    try:
        await connection.send({"type": "device_command", **command})
    except (WebSocketDisconnect, RuntimeError, OSError):
        command["status"] = "error"
        raise HTTPException(503, "Device command could not be sent")
    return command


@router.get("/{device_id}/state", dependencies=[Depends(require_camera_token)])
async def camera_state(device_id: str):
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    connection = camera_hub.connections.get(device_id)
    return {
        "device_id": device_id, "connected": bool(connection and connection.ready),
        "connected_at": connection.connected_at if connection else None,
        "last_seen_at": connection.last_seen_at if connection else None,
        "pending": connection.pending if connection else None,
        "last_capture": connection.last_capture if connection else None,
        "latest_image": await run_in_threadpool(latest_metadata, device_id),
    }


@router.get("/{device_id}/latest.jpg", dependencies=[Depends(require_camera_token)])
async def latest_image(device_id: str, request_id: str):
    if not DEVICE_ID.fullmatch(device_id):
        raise HTTPException(422, "Invalid device ID")
    jpeg = await run_in_threadpool(latest_jpeg, device_id, request_id)
    if jpeg is None:
        raise HTTPException(404, "Photo unavailable or replaced; refresh camera state")
    return Response(content=jpeg, media_type="image/jpeg", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"
    })


@router.get("/{device_id}/preview.jpg", dependencies=[Depends(require_camera_token)])
async def get_preview(device_id: str, request_id: str):
    connection = camera_hub.connections.get(device_id)
    if connection is None or connection.preview_image is None:
        raise HTTPException(404, "No preview available for this connected camera")
    if connection.preview_request_id != request_id:
        raise HTTPException(409, "Preview request ID does not match the latest image")
    return Response(
        content=connection.preview_image,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


async def handle_image(connection: CameraConnection, data: bytes) -> None:
    if connection.pending is None or connection.pending["status"] not in {"requested", "capturing"}:
        await connection.send({"type": "error", "code": "unexpected_image"})
        return
    connection.cancel_deadline()
    connection.pending["status"] = "processing"
    request_id = connection.pending["request_id"]
    # Keep receiving heartbeats while AI/storage is slow; otherwise incoming JSON
    # can fill the ASGI queue and prevent WebSocket protocol pongs from being read.
    preview = connection.pending.get("mode") == "preview"
    snapshot = connection.pending.get("mode") == "snapshot"
    connection.processing_task = asyncio.create_task(
        process_image(connection, data, request_id, preview=preview, snapshot=snapshot)
    )


async def send_result(connection: CameraConnection, message: dict) -> None:
    with suppress(WebSocketDisconnect, RuntimeError, OSError):
        await connection.send(message)


async def process_image(
    connection: CameraConnection, data: bytes, request_id: str, *, preview: bool = False,
    snapshot: bool = False
) -> None:
    try:
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Image too large")
        if not data.startswith(b"\xff\xd8"):
            raise HTTPException(400, "Expected a JPEG binary message")
        if preview:
            # This isolated path ends before the AI/DB/Telegram pipeline is called.
            # Keep only the latest bounded JPEG for the lifetime of this connection.
            connection.preview_image = data
            connection.preview_request_id = request_id
            connection.finish("completed", image_bytes=len(data))
            await send_result(connection, {
                "type": "capture_result", "request_id": request_id,
                "status": "completed", "mode": "preview", "image_bytes": len(data),
            })
            return
        if snapshot:
            try:
                await run_in_threadpool(save_latest, connection.device_id, request_id, data, "snapshot")
            except Exception:
                log.error("Could not save camera photo for device %s", connection.device_id)
                connection.finish("error", code="image_storage_unavailable")
                await send_result(connection, {"type": "capture_result", "request_id": request_id,
                                               "status": "error", "code": "image_storage_unavailable"})
                return
            connection.finish("completed", image_bytes=len(data))
            await send_result(connection, {"type": "capture_result", "request_id": request_id,
                                           "status": "completed", "mode": "snapshot", "image_bytes": len(data)})
            return
        try:
            await connection.send({"type": "processing", "request_id": request_id})
        except (WebSocketDisconnect, RuntimeError, OSError):
            connection.finish("error", code="connection_lost")
            return
        try:
            await run_in_threadpool(save_latest, connection.device_id, request_id, data, "analysis")
        except Exception:
            # A dashboard-photo failure must not discard an otherwise valid parking scan.
            log.warning("Could not save latest photo for device %s", connection.device_id)
        layout = await run_in_threadpool(get_layout)
        if layout["configured"] and layout["device_id"] != connection.device_id:
            raise HTTPException(409, "This camera is not assigned to the active parking area")
        result = await process_parking_image(data, "image/jpeg")
    except HTTPException as exc:
        # Provider errors can contain sensitive details. Expose a stable code only.
        code = {400: "invalid_image", 413: "image_too_large", 502: "vision_unavailable"}.get(
            exc.status_code, "processing_failed"
        )
        connection.finish("error", code=code)
        await send_result(connection, {"type": "capture_result", "request_id": request_id,
                                       "status": "error", "code": code})
    except Exception:
        # Do not log exception text that could contain a DB URL or provider credentials.
        log.error("Camera scan failed for device %s", connection.device_id)
        connection.finish("error", code="processing_failed")
        await send_result(connection, {"type": "capture_result", "request_id": request_id,
                                       "status": "error", "code": "processing_failed"})
    else:
        connection.finish("completed", snapshot_id=result.snapshot_id)
        await send_result(connection, {"type": "capture_result", "request_id": request_id,
                                       "status": "completed", "snapshot_id": result.snapshot_id})


async def handle_text(connection: CameraConnection, text: str) -> None:
    if len(text) > 2048:
        await connection.websocket.close(code=1009, reason="Control message too large")
        return
    try:
        message = json.loads(text)
    except (ValueError, RecursionError):
        message = None
    if not isinstance(message, dict):
        await connection.send({"type": "error", "code": "invalid_message"})
        return
    kind = message.get("type")
    if not isinstance(kind, str):
        await connection.send({"type": "error", "code": "invalid_message"})
        return
    if kind == "ping":
        await connection.send({"type": "pong"})
        return
    if kind == "hello" and message.get("safety_version") in (1, 2):
        connection.safety_supported = True
        connection.safety_version = message["safety_version"]
        config = await run_in_threadpool(read_control, connection.device_id)
        await connection.send({"type": "device_config", "version": config["version"], "settings": config["settings"]})
        return
    if kind == "telemetry" and connection.safety_supported:
        try:
            report = Telemetry.model_validate(message)
            if connection.safety_version == 2 and report.hardware_profile != "pcb-v2.1.1-float":
                raise ValueError("PCB profile missing")
        except (ValidationError, ValueError):
            await connection.send({"type": "error", "code": "invalid_telemetry"})
            return
        if not connection.telemetry_task or connection.telemetry_task.done():
            connection.telemetry_task = asyncio.create_task(device_runtime.telemetry(connection, report))
        return
    if kind == "command_ack" and connection.safety_supported:
        command = connection.last_command
        if command and command["request_id"] == message.get("request_id") and message.get("status") in {"applied", "rejected"}:
            command["status"] = message["status"]
            if message["status"] == "rejected":
                command["reason"] = str(message.get("reason", "Device refused the command"))[:160]
            command["acknowledged_at"] = utc_now()
            return
        await connection.send({"type": "error", "code": "unexpected_ack"})
        return
    pending = connection.pending
    if (kind not in {"capture_started", "capture_error"} or not pending
            or message.get("request_id") != pending["request_id"]
            or pending["status"] not in {"requested", "capturing"}):
        await connection.send({"type": "error", "code": "unexpected_message"})
        return
    if kind == "capture_started":
        pending["status"] = "capturing"
    else:
        request_id = pending["request_id"]
        connection.finish("error", code="device_capture_failed")
        await connection.send({"type": "capture_result", "request_id": request_id,
                               "status": "error", "code": "device_capture_failed"})


@router.websocket("/{device_id}/ws")
async def camera_socket(websocket: WebSocket, device_id: str):
    try:
        authorize(websocket.headers.get("x-camera-token"))
    except HTTPException:
        await websocket.close(code=1008, reason="Camera token missing, invalid, or not configured")
        return
    if not DEVICE_ID.fullmatch(device_id):
        await websocket.close(code=1008, reason="Invalid device ID")
        return
    connection = await camera_hub.connect(device_id, websocket)
    if connection is None:
        return
    try:
        await connection.send({"type": "ready", "device_id": device_id, "protocol_version": 1,
                               "max_image_bytes": MAX_IMAGE_BYTES, "heartbeat_interval_seconds": 15,
                               "supports_output_flags": True})
        connection.ready = True
        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(), timeout=get_settings().camera_idle_timeout_seconds
                )
            except asyncio.TimeoutError:
                await websocket.close(code=1001, reason="Camera heartbeat timed out")
                break
            if message["type"] == "websocket.disconnect":
                break
            connection.last_seen_at = utc_now()
            if message.get("bytes") is not None:
                await handle_image(connection, message["bytes"])
            elif message.get("text") is not None:
                await handle_text(connection, message["text"])
    except (WebSocketDisconnect, RuntimeError, OSError):
        pass
    finally:
        connection.ready = False
        try:
            # Let an accepted scan finish committing even if the device disconnects.
            # Keep its ID reserved until then, so a reconnect cannot race this scan.
            if connection.processing_task:
                await connection.processing_task
            if connection.telemetry_task:
                await connection.telemetry_task
        finally:
            camera_hub.disconnect(connection)
