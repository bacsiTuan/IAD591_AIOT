from datetime import datetime

from pydantic import BaseModel


class SlotReading(BaseModel):
    slot: int
    occupied: bool
    plate: str | None
    confidence: float


class EnteredEvent(BaseModel):
    plate: str
    slot: int
    entered_at: datetime


class StillParkedEvent(BaseModel):
    plate: str
    slot: int
    entered_at: datetime
    elapsed_minutes: int
    is_parked: bool
    current_fee: float


class LeftEvent(BaseModel):
    plate: str
    slot: int
    entered_at: datetime
    exited_at: datetime
    duration_minutes: int
    is_parked: bool
    amount: float


class ScanEvents(BaseModel):
    entered: list[EnteredEvent]
    still_parked: list[StillParkedEvent]
    left: list[LeftEvent]


class CheckResponse(BaseModel):
    snapshot_id: int
    captured_at: datetime
    slots: list[SlotReading]
    events: ScanEvents


class SessionOut(BaseModel):
    id: int
    plate: str
    slot: int
    entered_at: datetime
    last_seen_at: datetime
    exited_at: datetime | None
    status: str
    is_parked: bool
    # For active sessions these are live values computed up to "now".
    duration_minutes: int
    amount: float


class SlotStatus(BaseModel):
    slot: int
    occupied: bool
    plate: str | None
    session_id: int | None = None
    entered_at: datetime | None = None
    elapsed_minutes: int | None = None
    is_parked: bool | None = None
    current_fee: float | None = None


class StatusResponse(BaseModel):
    updated_at: datetime | None
    server_time: datetime
    occupied_count: int
    free_count: int
    slots: list[SlotStatus]


class CarSummary(BaseModel):
    plate: str
    visits: int
    total_minutes: int
    total_amount: float
    last_seen_at: datetime
    is_here: bool


class CarHistory(BaseModel):
    plate: str
    visits: int
    total_minutes: int
    total_amount: float
    sessions: list[SessionOut]
