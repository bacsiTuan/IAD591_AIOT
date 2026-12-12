from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

STATUS_ACTIVE = "active"
STATUS_COMPLETED = "completed"

class ExperimentRun(Base):
    __tablename__ = "experiment_runs"
    id: Mapped[str] = mapped_column(String(32),primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean,default=True)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime,nullable=True)
    config: Mapped[dict] = mapped_column(JSON)

class ExperimentScan(Base):
    __tablename__ = "experiment_scans"
    id: Mapped[str] = mapped_column(String(32),primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("experiment_runs.id"),index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20))
    image: Mapped[bytes] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(),"mysql"))
    details: Mapped[dict] = mapped_column(JSON)


class CameraControl(Base):
    """Persistent demo controls; telemetry is stale when the camera is offline."""

    __tablename__ = "camera_controls"
    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[str] = mapped_column(String(32))
    settings: Mapped[dict] = mapped_column(JSON)
    telemetry: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    telemetry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notified_alarm_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notification_status: Mapped[str | None] = mapped_column(String(20), nullable=True)


class DeviceEvent(Base):
    __tablename__ = "device_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    kind: Mapped[str] = mapped_column(String(32))
    details: Mapped[dict] = mapped_column(JSON)


class ParkingLayout(Base):
    """One active parking area, calibrated to a fixed camera view."""

    __tablename__ = "parking_layouts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    device_id: Mapped[str] = mapped_column(String(64))
    slots: Mapped[list] = mapped_column(JSON)
    settings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    image_width: Mapped[int] = mapped_column(Integer)
    image_height: Mapped[int] = mapped_column(Integer)
    image: Mapped[bytes] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class CameraImage(Base):
    """Latest JPEG per camera; independent of parking analysis and sessions."""

    __tablename__ = "camera_images"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(32))
    received_at: Mapped[datetime] = mapped_column(DateTime)
    image_bytes: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16))
    # Plain MySQL BLOB is limited to 64 KiB; camera uploads allow up to 10 MiB.
    jpeg: Mapped[bytes] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))


class CurbsideObservation(Base):
    """One latest gap observation, independent of fixed-bay billing and sessions."""

    __tablename__ = "curbside_observations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[str] = mapped_column(String(32))
    layout_version: Mapped[str] = mapped_column(String(32))
    captured_at: Mapped[datetime] = mapped_column(DateTime)
    result: Mapped[dict] = mapped_column(JSON)
    raw: Mapped[dict] = mapped_column(JSON)
    image: Mapped[bytes] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))


class Snapshot(Base):
    """One row per image scan. `slots` holds the normalized JSON result, e.g.
    [{"slot": 1, "occupied": true, "plate": "30A-12345", "confidence": 0.93}, ...]
    """

    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    slots: Mapped[list] = mapped_column(JSON)
    raw_model_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ParkingSession(Base):
    """One visit of one car: from first time seen until it disappears."""

    __tablename__ = "parking_sessions"
    __table_args__ = (Index("ix_sessions_status_plate", "status", "plate"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plate: Mapped[str] = mapped_column(String(32), index=True)
    slot: Mapped[int] = mapped_column(Integer)
    entered_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime)
    missing_scans: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    exited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default=STATUS_ACTIVE, index=True)
    is_parked: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # True when the plate had a valid monthly subscription at the last scan; such stays are free.
    subscribed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # True when an operator ended the session from the dashboard / API instead of a scan.
    released_manually: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    first_snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("snapshots.id"), nullable=True
    )
    last_snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("snapshots.id"), nullable=True
    )


class Subscription(Base):
    """A monthly pass. The plate parks for free on every day from start_date to end_date
    (both included). A plate may have several rows, e.g. one per month."""

    __tablename__ = "subscriptions"
    __table_args__ = (Index("ix_subscriptions_plate_dates", "plate", "start_date", "end_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plate: Mapped[str] = mapped_column(String(32))
    owner_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class SlotRelease(Base):
    """A slot an operator made available by hand.

    While `active`, scans ignore what was in the slot at release time (the same plate, an
    unreadable car, an object), so a car that is still physically there is not re-entered a
    minute later. The release ends on the first scan where none of that is seen any more.
    """

    __tablename__ = "slot_releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slot: Mapped[int] = mapped_column(Integer, index=True)
    plate: Mapped[str | None] = mapped_column(String(32), nullable=True)
    had_car: Mapped[bool] = mapped_column(Boolean, default=False)
    blocker: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("parking_sessions.id"), nullable=True)
    released_at: Mapped[datetime] = mapped_column(DateTime)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
