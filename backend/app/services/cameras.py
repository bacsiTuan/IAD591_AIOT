"""Live camera connections. Run one ASGI worker/replica (see docs/camera-websocket.md)."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, WebSocket, WebSocketDisconnect


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class CameraConnection:
    device_id: str
    websocket: WebSocket
    connected_at: str = field(default_factory=utc_now)
    last_seen_at: str = field(default_factory=utc_now)
    pending: dict | None = None
    last_capture: dict | None = None
    preview_image: bytes | None = field(default=None, repr=False)
    preview_request_id: str | None = None
    deadline: asyncio.Task | None = None
    processing_task: asyncio.Task | None = None
    ready: bool = False
    safety_supported: bool = False
    safety_version: int = 0
    telemetry_task: asyncio.Task | None = None
    last_command: dict | None = None
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, message: dict) -> None:
        async with self.send_lock:
            await self.websocket.send_json(message)

    def cancel_deadline(self) -> None:
        if self.deadline:
            self.deadline.cancel()
            self.deadline = None

    def finish(self, status: str, **details) -> dict:
        self.cancel_deadline()
        result = {**(self.pending or {}), "status": status, "finished_at": utc_now(), **details}
        self.last_capture = result
        self.pending = None
        return result

    def status(self) -> dict:
        return {
            "device_id": self.device_id,
            "connected_at": self.connected_at,
            "last_seen_at": self.last_seen_at,
            "pending": self.pending,
            "last_capture": self.last_capture,
        }


class CameraHub:
    def __init__(self):
        self.connections: dict[str, CameraConnection] = {}

    async def connect(self, device_id: str, websocket: WebSocket) -> CameraConnection | None:
        # Reserve before the first await so concurrent handshakes cannot take the same ID.
        if device_id in self.connections:
            await websocket.close(code=1008, reason="Device ID already connected")
            return None
        connection = CameraConnection(device_id, websocket)
        self.connections[device_id] = connection
        try:
            await websocket.accept()
        except BaseException:
            self.disconnect(connection)
            raise
        return connection

    def disconnect(self, connection: CameraConnection) -> None:
        connection.cancel_deadline()
        if self.connections.get(connection.device_id) is connection:
            del self.connections[connection.device_id]

    async def request_capture(
        self, device_id: str, timeout: float, *, preview: bool = False, snapshot: bool = False
    ) -> dict:
        connection = self.connections.get(device_id)
        if connection is None:
            raise HTTPException(404, "Camera is not connected")
        if not connection.ready:
            raise HTTPException(503, "Camera connection is not ready")
        if connection.pending is not None:
            raise HTTPException(409, "Camera already has a capture in progress")
        request = {
            "request_id": uuid4().hex,
            "status": "requested",
            "requested_at": utc_now(),
        }
        if preview:
            request["mode"] = "preview"
        elif snapshot:
            request["mode"] = "snapshot"
        connection.pending = request
        accepted = {"device_id": device_id, **request}
        try:
            await connection.send({"type": "capture", **request})
        except (WebSocketDisconnect, RuntimeError, OSError) as exc:
            self.disconnect(connection)
            raise HTTPException(503, "Camera disconnected before command delivery") from exc
        # A very fast camera may already have delivered its frame while send() yielded.
        if connection.pending is request and request["status"] != "processing":
            connection.deadline = asyncio.create_task(self._expire(connection, request, timeout))
        return accepted

    async def _expire(self, connection: CameraConnection, request: dict, timeout: float) -> None:
        await asyncio.sleep(timeout)
        if connection.pending is request and request["status"] != "processing":
            connection.deadline = None
            connection.ready = False
            connection.finish("error", code="image_timeout")
            # End the connection so a late frame cannot satisfy a newer capture request.
            # Leave the ID reserved until the old receive loop exits.
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                async with connection.send_lock:
                    await connection.websocket.close(code=1011, reason="Image upload timed out")

    async def close(self) -> None:
        for connection in list(self.connections.values()):
            self.disconnect(connection)
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                async with connection.send_lock:
                    await connection.websocket.close(code=1001, reason="Server restarting")


camera_hub = CameraHub()
