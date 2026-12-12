"""Read-only endpoints used by the React dashboard."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.config import SLOT_COUNT
from app.database import get_db
from app.models import STATUS_ACTIVE, ParkingSession, Snapshot
from app.schemas import CarHistory, CarSummary, SessionOut, SlotStatus, StatusResponse
from app.services.billing import calculate_fee, is_parked, minutes_between
from app.services.release import MANUAL_SOURCE
from app.services.layouts import metadata
from app.models import ParkingLayout
from app.services.curbside import latest_observation

router = APIRouter(prefix="/api", tags=["dashboard"])


def _session_out(s: ParkingSession, now: datetime) -> SessionOut:
    if s.status == STATUS_ACTIVE:
        minutes = minutes_between(s.entered_at, now)
        amount = float(calculate_fee(minutes, subscribed=s.subscribed))
        parked = is_parked(minutes)
    else:
        minutes = s.duration_minutes or 0
        amount = float(s.amount or 0)
        parked = s.is_parked
    return SessionOut(
        id=s.id,
        plate=s.plate,
        slot=s.slot,
        entered_at=s.entered_at,
        last_seen_at=s.last_seen_at,
        exited_at=s.exited_at,
        status=s.status,
        is_parked=parked,
        subscribed=s.subscribed,
        released_manually=bool(s.released_manually),
        missing_scans=s.missing_scans or 0,
        duration_minutes=minutes,
        amount=amount,
    )


def _last_scan_time(db: Session) -> datetime | None:
    """Time of the latest camera scan; manual-release snapshots don't count as scans."""
    recent = db.scalars(select(Snapshot).order_by(Snapshot.id.desc()).limit(20)).all()
    for snap in recent:
        if (snap.raw_model_output or {}).get("source") != MANUAL_SOURCE:
            return snap.captured_at
    return None


@router.get("/health")
def health():
    return {"status": "ok", "server_time": datetime.now().replace(microsecond=0)}


@router.get("/parking/status", response_model=StatusResponse)
def parking_status(db: Session = Depends(get_db)):
    layout = metadata(db.scalars(select(ParkingLayout).options(defer(ParkingLayout.image))).first())
    now = datetime.now().replace(microsecond=0)
    if layout.get("mode") == "curbside":
        observation=latest_observation(db,layout)
        summary=observation["summary"] if observation else {}
        return StatusResponse(layout=layout,mode="curbside",curbside=observation,server_time=now,
                              updated_at=observation["captured_at"] if observation else None,
                              occupied_count=summary.get("vehicles",0),free_count=summary.get("suitable_gaps") or 0,
                              blocked_count=summary.get("uncertain_regions",0),slots=[])
    latest = db.scalars(select(Snapshot).order_by(Snapshot.id.desc()).limit(1)).first()
    active = db.scalars(
        select(ParkingSession).where(ParkingSession.status == STATUS_ACTIVE)
    ).all()
    by_slot = {s.slot: s for s in active}
    latest_slots = {s["slot"]: s for s in (latest.slots if latest else [])}

    slots: list[SlotStatus] = []
    for region in layout["slots"]:
        n = region["slot"]
        session = by_slot.get(n)
        reading = latest_slots.get(n, {})
        blocker = reading.get("blocker")
        if session:
            minutes = minutes_between(session.entered_at, now)
            slots.append(
                SlotStatus(
                    slot=n,
                    occupied=True,
                    plate=session.plate,
                    blocker=blocker,
                    session_id=session.id,
                    entered_at=session.entered_at,
                    elapsed_minutes=minutes,
                    is_parked=is_parked(minutes),
                    subscribed=session.subscribed,
                    current_fee=float(calculate_fee(minutes, subscribed=session.subscribed)),
                )
            )
        else:
            # Empty, blocked by an object, or a car whose plate was unreadable
            slots.append(
                SlotStatus(
                    slot=n, occupied=bool(reading.get("occupied")), plate=None, blocker=blocker
                )
            )

    occupied = sum(1 for s in slots if s.occupied)
    for s, region in zip(slots, layout["slots"]):
        s.name, s.points = region["name"], region["points"]
    blocked = sum(1 for s in slots if s.blocker and not s.occupied)
    return StatusResponse(
        layout=layout,
        updated_at=_last_scan_time(db),
        server_time=now,
        occupied_count=occupied,
        blocked_count=blocked,
        free_count=len(slots) - occupied - blocked,
        slots=slots,
    )


@router.get("/sessions", response_model=list[SessionOut])
def recent_sessions(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    now = datetime.now().replace(microsecond=0)
    rows = db.scalars(
        select(ParkingSession)
        .order_by(ParkingSession.last_seen_at.desc(), ParkingSession.id.desc())
        .limit(limit)
    ).all()
    return [_session_out(s, now) for s in rows]


@router.get("/cars", response_model=list[CarSummary])
def list_cars(q: str | None = None, db: Session = Depends(get_db)):
    now = datetime.now().replace(microsecond=0)
    stmt = select(ParkingSession)
    if q:
        stmt = stmt.where(ParkingSession.plate.like(f"%{q.strip().upper()}%"))
    rows = db.scalars(stmt).all()

    cars: dict[str, dict] = {}
    for s in rows:
        out = _session_out(s, now)
        car = cars.setdefault(
            s.plate,
            {
                "plate": s.plate,
                "visits": 0,
                "total_minutes": 0,
                "total_amount": 0.0,
                "last_seen_at": s.last_seen_at,
                "is_here": False,
            },
        )
        car["visits"] += 1
        car["total_minutes"] += out.duration_minutes
        car["total_amount"] += out.amount
        car["last_seen_at"] = max(car["last_seen_at"], s.last_seen_at)
        car["is_here"] = car["is_here"] or s.status == STATUS_ACTIVE

    result = [CarSummary(**c) for c in cars.values()]
    result.sort(key=lambda c: c.last_seen_at, reverse=True)
    return result


@router.get("/cars/{plate}/history", response_model=CarHistory)
def car_history(plate: str, db: Session = Depends(get_db)):
    now = datetime.now().replace(microsecond=0)
    plate = plate.strip().upper()
    rows = db.scalars(
        select(ParkingSession)
        .where(ParkingSession.plate == plate)
        .order_by(ParkingSession.entered_at.desc())
    ).all()
    if not rows:
        raise HTTPException(404, f"No history for plate {plate}")
    sessions = [_session_out(s, now) for s in rows]
    return CarHistory(
        plate=plate,
        visits=len(sessions),
        total_minutes=sum(s.duration_minutes for s in sessions),
        total_amount=round(sum(s.amount for s in sessions), 2),
        sessions=sessions,
    )
