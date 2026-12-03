"""Compares the latest scan with the open parking sessions.

- plate seen, no open session      -> car entered: open a session
- plate seen, open session          -> still there: update last_seen / slot / is_parked
- open session, plate not seen      -> car left: close session at `now` (system time),
                                       compute duration and bill
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import STATUS_ACTIVE, STATUS_COMPLETED, ParkingSession, Snapshot
from app.services.billing import calculate_fee, format_duration, is_parked, minutes_between

TIME_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass
class ScanResult:
    snapshot_id: int
    captured_at: datetime
    slots: list[dict]
    entered: list[dict] = field(default_factory=list)
    still_parked: list[dict] = field(default_factory=list)
    left: list[dict] = field(default_factory=list)
    notifications: list[str] = field(default_factory=list)


def _enter_message(s: ParkingSession) -> str:
    return (
        "🚗 Car entered\n"
        f"Plate: {s.plate}\n"
        f"Slot: {s.slot}\n"
        f"Time: {s.entered_at.strftime(TIME_FMT)}"
    )


def _leave_message(s: ParkingSession) -> str:
    minutes = s.duration_minutes or 0
    if s.is_parked:
        bill = f"Duration: {format_duration(minutes)}\nBill: ${s.amount:.2f}"
    else:
        bill = f"Short stop ({format_duration(minutes)}) — no charge"
    return (
        "🏁 Car left\n"
        f"Plate: {s.plate}\n"
        f"Slot: {s.slot}\n"
        f"In: {s.entered_at.strftime(TIME_FMT)}\n"
        f"Out: {s.exited_at.strftime(TIME_FMT)}\n"
        f"{bill}"
    )


def process_scan(
    db: Session, slots: list[dict], raw: dict | None, now: datetime | None = None
) -> ScanResult:
    """Persists the snapshot and updates sessions. Commits on success.
    Telegram messages are returned (not sent) so the caller sends them after commit."""
    now = (now or datetime.now()).replace(microsecond=0)

    snapshot = Snapshot(captured_at=now, slots=slots, raw_model_output=raw)
    db.add(snapshot)
    db.flush()

    current = {s["plate"]: s["slot"] for s in slots if s.get("occupied") and s.get("plate")}
    active = {
        s.plate: s
        for s in db.scalars(
            select(ParkingSession).where(ParkingSession.status == STATUS_ACTIVE)
        ).all()
    }

    result = ScanResult(snapshot_id=snapshot.id, captured_at=now, slots=slots)

    for plate, slot in current.items():
        session = active.get(plate)
        if session is None:
            session = ParkingSession(
                plate=plate,
                slot=slot,
                entered_at=now,
                last_seen_at=now,
                status=STATUS_ACTIVE,
                is_parked=False,
                first_snapshot_id=snapshot.id,
                last_snapshot_id=snapshot.id,
            )
            db.add(session)
            result.entered.append({"plate": plate, "slot": slot, "entered_at": now})
            result.notifications.append(_enter_message(session))
        else:
            session.slot = slot
            session.last_seen_at = now
            session.last_snapshot_id = snapshot.id
            minutes = minutes_between(session.entered_at, now)
            session.is_parked = is_parked(minutes)
            result.still_parked.append(
                {
                    "plate": plate,
                    "slot": slot,
                    "entered_at": session.entered_at,
                    "elapsed_minutes": minutes,
                    "is_parked": session.is_parked,
                    "current_fee": float(calculate_fee(minutes)),
                }
            )

    for plate, session in active.items():
        if plate in current:
            continue
        # Exit time = current system time of the scan that no longer sees the car.
        session.exited_at = now
        minutes = minutes_between(session.entered_at, session.exited_at)
        session.duration_minutes = minutes
        session.is_parked = is_parked(minutes)
        session.amount = calculate_fee(minutes)
        session.status = STATUS_COMPLETED
        result.left.append(
            {
                "plate": plate,
                "slot": session.slot,
                "entered_at": session.entered_at,
                "exited_at": session.exited_at,
                "duration_minutes": minutes,
                "is_parked": session.is_parked,
                "amount": float(session.amount),
            }
        )
        result.notifications.append(_leave_message(session))

    db.commit()
    return result
