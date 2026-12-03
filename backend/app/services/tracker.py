"""Compares the latest scan with the open parking sessions.

- plate seen, no open session      -> car entered: open a session
- plate seen, open session          -> still there: update last_seen / slot / is_parked
- open session, plate not seen      -> car left: close session at `now` (system time),
                                       compute duration and bill
- plate with a monthly subscription valid on the scan's date -> never billed
- non-car object appears in a slot  -> "slot blocked" alert; when it is gone -> "slot clear"
- car in a slot but plate unreadable -> "plate unreadable" alert (once, until the slot changes)
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import STATUS_ACTIVE, STATUS_COMPLETED, ParkingSession, Snapshot, Subscription
from app.services.billing import calculate_fee, format_duration, is_parked, minutes_between
from app.services.subscriptions import active_subscriptions

TIME_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass
class ScanResult:
    snapshot_id: int
    captured_at: datetime
    slots: list[dict]
    entered: list[dict] = field(default_factory=list)
    still_parked: list[dict] = field(default_factory=list)
    left: list[dict] = field(default_factory=list)
    blocked: list[dict] = field(default_factory=list)
    cleared: list[dict] = field(default_factory=list)
    unreadable: list[dict] = field(default_factory=list)
    notifications: list[str] = field(default_factory=list)


def _enter_message(s: ParkingSession, sub: Subscription | None) -> str:
    text = (
        "🚗 Car entered\n"
        f"Plate: {s.plate}\n"
        f"Slot: {s.slot}\n"
        f"Time: {s.entered_at.strftime(TIME_FMT)}"
    )
    if sub:
        text += f"\n🎫 Monthly pass, valid until {sub.end_date.isoformat()}"
    return text


def _leave_message(s: ParkingSession) -> str:
    minutes = s.duration_minutes or 0
    if s.subscribed:
        bill = f"Duration: {format_duration(minutes)}\n🎫 Monthly pass — no charge"
    elif s.is_parked:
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


def _blocked_message(slot: int, blocker: str, now: datetime) -> str:
    return (
        f"🚧 Slot {slot} is blocked\n"
        f"Object: {blocker}\n"
        f"Time: {now.strftime(TIME_FMT)}\n"
        "Please clear it so a car can park there."
    )


def _cleared_message(slot: int, blocker: str, now: datetime) -> str:
    return f"✅ Slot {slot} is clear again (was: {blocker})\nTime: {now.strftime(TIME_FMT)}"


def _unreadable_message(slot: int, now: datetime, note: str | None) -> str:
    text = (
        f"⚠️ Unreadable plate in slot {slot}\n"
        "A car is parked but its license plate could not be read, so it is not being tracked.\n"
        f"Time: {now.strftime(TIME_FMT)}"
    )
    if note:
        text += f"\nNote: {note}"
    return text + "\nPlease check the camera or the car's plate."


def _is_unreadable(slot: dict) -> bool:
    return bool(slot.get("occupied")) and not slot.get("plate")


def process_scan(
    db: Session, slots: list[dict], raw: dict | None, now: datetime | None = None
) -> ScanResult:
    """Persists the snapshot and updates sessions. Commits on success.
    Telegram messages are returned (not sent) so the caller sends them after commit."""
    now = (now or datetime.now()).replace(microsecond=0)

    previous = db.scalars(select(Snapshot).order_by(Snapshot.id.desc()).limit(1)).first()
    prev_slots = previous.slots if previous else []
    prev_blockers = {s["slot"]: s.get("blocker") for s in prev_slots}
    prev_unreadable = {s["slot"] for s in prev_slots if _is_unreadable(s)}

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
    # Compared with the scan's own time, so a pass that ends today still covers today.
    subs = active_subscriptions(db, now.date())

    result = ScanResult(snapshot_id=snapshot.id, captured_at=now, slots=slots)

    for plate, slot in current.items():
        sub = subs.get(plate)
        session = active.get(plate)
        if session is None:
            session = ParkingSession(
                plate=plate,
                slot=slot,
                entered_at=now,
                last_seen_at=now,
                status=STATUS_ACTIVE,
                is_parked=False,
                subscribed=sub is not None,
                first_snapshot_id=snapshot.id,
                last_snapshot_id=snapshot.id,
            )
            db.add(session)
            result.entered.append(
                {"plate": plate, "slot": slot, "entered_at": now, "subscribed": sub is not None}
            )
            result.notifications.append(_enter_message(session, sub))
        else:
            session.slot = slot
            session.last_seen_at = now
            session.last_snapshot_id = snapshot.id
            session.subscribed = sub is not None
            minutes = minutes_between(session.entered_at, now)
            session.is_parked = is_parked(minutes)
            result.still_parked.append(
                {
                    "plate": plate,
                    "slot": slot,
                    "entered_at": session.entered_at,
                    "elapsed_minutes": minutes,
                    "is_parked": session.is_parked,
                    "subscribed": session.subscribed,
                    "current_fee": float(calculate_fee(minutes, subscribed=session.subscribed)),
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
        session.subscribed = plate in subs
        session.amount = calculate_fee(minutes, subscribed=session.subscribed)
        session.status = STATUS_COMPLETED
        result.left.append(
            {
                "plate": plate,
                "slot": session.slot,
                "entered_at": session.entered_at,
                "exited_at": session.exited_at,
                "duration_minutes": minutes,
                "is_parked": session.is_parked,
                "subscribed": session.subscribed,
                "amount": float(session.amount),
            }
        )
        result.notifications.append(_leave_message(session))

    # Alert only when a slot changes state, so a chair left for an hour is reported once.
    for s in slots:
        blocker, before = s.get("blocker"), prev_blockers.get(s["slot"])
        if blocker and not before:
            result.blocked.append({"slot": s["slot"], "blocker": blocker})
            result.notifications.append(_blocked_message(s["slot"], blocker, now))
        elif before and not blocker:
            result.cleared.append({"slot": s["slot"], "blocker": before})
            result.notifications.append(_cleared_message(s["slot"], before, now))

    # Same idea: alert when a slot first shows a car without a readable plate.
    note = ((raw or {}).get("notes") or "").strip() or None
    for s in slots:
        if _is_unreadable(s) and s["slot"] not in prev_unreadable:
            result.unreadable.append({"slot": s["slot"]})
            result.notifications.append(_unreadable_message(s["slot"], now, note))

    db.commit()
    return result
