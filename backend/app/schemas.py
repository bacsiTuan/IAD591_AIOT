from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator


class SlotReading(BaseModel):
    slot: int
    occupied: bool
    plate: str | None
    confidence: float
    # Non-car object standing in the slot (chair, motorbike, ...), or None.
    blocker: str | None = None


class EnteredEvent(BaseModel):
    plate: str
    slot: int
    entered_at: datetime
    subscribed: bool = False


class StillParkedEvent(BaseModel):
    plate: str
    slot: int
    entered_at: datetime
    elapsed_minutes: int
    is_parked: bool
    subscribed: bool = False
    current_fee: float


class LeftEvent(BaseModel):
    plate: str
    slot: int
    entered_at: datetime
    exited_at: datetime
    duration_minutes: int
    is_parked: bool
    subscribed: bool = False
    released_manually: bool = False
    amount: float


class BlockerEvent(BaseModel):
    slot: int
    blocker: str


class UnreadableEvent(BaseModel):
    slot: int


class ScanEvents(BaseModel):
    entered: list[EnteredEvent]
    still_parked: list[StillParkedEvent]
    left: list[LeftEvent]
    blocked: list[BlockerEvent] = []
    cleared: list[BlockerEvent] = []
    unreadable: list[UnreadableEvent] = []


class CheckResponse(BaseModel):
    snapshot_id: int | None
    mode: str = "fixed"
    curbside: dict | None = None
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
    subscribed: bool = False
    released_manually: bool = False
    missing_scans: int = 0
    # For active sessions these are live values computed up to "now".
    duration_minutes: int
    amount: float


class SlotStatus(BaseModel):
    slot: int
    name: str | None = None
    points: list[list[float]] | None = None
    occupied: bool
    plate: str | None
    blocker: str | None = None
    session_id: int | None = None
    entered_at: datetime | None = None
    elapsed_minutes: int | None = None
    is_parked: bool | None = None
    subscribed: bool | None = None
    current_fee: float | None = None


class StatusResponse(BaseModel):
    mode: str = "fixed"
    curbside: dict | None = None
    layout: dict | None = None
    updated_at: datetime | None
    server_time: datetime
    occupied_count: int
    blocked_count: int = 0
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


class SubscriptionIn(BaseModel):
    plate: str = Field(min_length=1, max_length=32)
    owner_name: str | None = Field(default=None, max_length=100)
    start_date: date
    end_date: date
    note: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _check_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class SubscriptionOut(BaseModel):
    id: int
    plate: str
    owner_name: str | None
    start_date: date
    end_date: date
    note: str | None
    created_at: datetime
    # "active" (covers today), "upcoming" or "expired"
    state: str


class ReleaseRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class ReleaseResponse(BaseModel):
    slot: int
    released_at: datetime
    reason: str | None
    # Sessions closed by this release (normally one), billed like a normal exit.
    left: list[LeftEvent]
    cleared_blocker: str | None
    cleared_unreadable: bool
