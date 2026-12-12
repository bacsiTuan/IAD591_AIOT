"""Compares the latest scan with the open parking sessions.

- plate seen, no open session      -> car entered: open a session
- plate seen, open session          -> still there: update last_seen / slot / is_parked
- plate absent <= K scans           -> retain provisional identity; do not advance last_seen
- plate absent K+1 scans            -> close at last_seen and compute duration and bill
- K=0                              -> legacy immediate exit at scan time (baseline)
- plate with a monthly subscription valid on the scan's date -> never billed
- non-car object appears in a slot  -> "slot blocked" alert; when it is gone -> "slot clear"
- car in a slot but plate unreadable -> "plate unreadable" alert (once, until the slot changes)
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings

from app.models import (
    STATUS_ACTIVE,
    STATUS_COMPLETED,
    ParkingSession,
    SlotRelease,
    Snapshot,
    Subscription,
)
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


def close_session(session: ParkingSession, now: datetime, subscribed: bool) -> dict:
    """Ends a session at `now` and bills it. Used by scans and by manual releases."""
    session.exited_at = now
    minutes = minutes_between(session.entered_at, now)
    session.duration_minutes = minutes
    session.is_parked = is_parked(minutes)
    session.subscribed = subscribed
    session.amount = calculate_fee(minutes, subscribed=subscribed)
    session.status = STATUS_COMPLETED
    return {
        "plate": session.plate,
        "slot": session.slot,
        "entered_at": session.entered_at,
        "exited_at": session.exited_at,
        "duration_minutes": minutes,
        "is_parked": session.is_parked,
        "subscribed": session.subscribed,
        "released_manually": bool(session.released_manually),
        "amount": float(session.amount),
    }


def apply_releases(db: Session, slots: list[dict], now: datetime) -> list[dict]:
    """Hides from a scan what an operator released by hand (see models.SlotRelease).

    In the released slot, the released car (same plate, or a car whose plate can't be read)
    and the released object are treated as not there. Anything new is kept. A release ends
    on the first scan where nothing it covers is seen in its slot.
    """
    releases = db.scalars(select(SlotRelease).where(SlotRelease.active.is_(True))).all()
    if not releases:
        return slots
    out = [dict(s) for s in slots]
    by_slot = {s["slot"]: s for s in out}
    for rel in releases:
        reading = by_slot.get(rel.slot)
        hidden = False
        if reading is not None:
            plate = reading.get("plate")
            if reading.get("occupied") and rel.had_car and (plate is None or plate == rel.plate):
                reading.update(occupied=False, plate=None, confidence=0.0)
                hidden = True
            if reading.get("blocker") and rel.blocker:
                reading["blocker"] = None
                hidden = True
        if not hidden:
            rel.active = False
            rel.ended_at = now
    return out


def _leave_message(s: ParkingSession, reason: str | None = None) -> str:
    minutes = s.duration_minutes or 0
    if s.subscribed:
        bill = f"Duration: {format_duration(minutes)}\n🎫 Monthly pass — no charge"
    elif s.is_parked:
        bill = f"Duration: {format_duration(minutes)}\nBill: ${s.amount:.2f}"
    else:
        bill = f"Short stop ({format_duration(minutes)}) — no charge"
    text = (
        "🏁 Car left\n"
        f"Plate: {s.plate}\n"
        f"Slot: {s.slot}\n"
        f"In: {s.entered_at.strftime(TIME_FMT)}\n"
        f"Out: {s.exited_at.strftime(TIME_FMT)}\n"
        f"{bill}"
    )
    if s.released_manually:
        text += "\n🛠 Ended manually by an operator"
        if reason:
            text += f"\nReason: {reason}"
    return text


def _blocked_message(slot: int, blocker: str, now: datetime) -> str:
    return (
        f"🚧 Slot {slot} is blocked\n"
        f"Object: {blocker}\n"
        f"Time: {now.strftime(TIME_FMT)}\n"
        "Please clear it so a car can park there."
    )


def _cleared_message(slot: int, blocker: str, now: datetime) -> str:
    return f"✅ Slot {slot} is clear again (was: {blocker})\nTime: {now.strftime(TIME_FMT)}"


def _unreadable_message(slot: int, now: datetime, note: str | None, retained: str | None = None) -> str:
    text = (
        f"⚠️ Unreadable plate in slot {slot}\n"
        + (f"Previous identity {retained} is retained provisionally during the grace period.\n" if retained else
           "A car is parked but its license plate could not be read, so no new identity is assigned.\n") +
        f"Time: {now.strftime(TIME_FMT)}"
    )
    if note:
        text += f"\nNote: {note}"
    return text + "\nPlease check the camera or the car's plate."


def _is_unreadable(slot: dict) -> bool:
    return bool(slot.get("occupied")) and not slot.get("plate")


def process_scan(
    db: Session, slots: list[dict], raw: dict | None, now: datetime | None = None,
    *, grace_misses: int | None = None,
    exit_estimator: str | None = None,
) -> ScanResult:
    """Persists the snapshot and updates sessions. Commits on success.
    Telegram messages are returned (not sent) so the caller sends them after commit."""
    now = (now or datetime.now()).replace(microsecond=0)
    k = get_settings().tracker_grace_misses if grace_misses is None else grace_misses
    if not isinstance(k, int) or isinstance(k, bool) or not 0 <= k <= 10:
        raise ValueError("grace_misses must be an integer between 0 and 10")
    estimator = ("last_seen" if k else "confirmation") if exit_estimator is None else exit_estimator
    if estimator not in {"last_seen", "confirmation"}:
        raise ValueError("exit_estimator must be last_seen or confirmation")
    # Hide what an operator released by hand; raw_model_output keeps what the camera saw.
    slots = apply_releases(db, slots, now)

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
            session.missing_scans = 0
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
        session.missing_scans = (session.missing_scans or 0) + 1
        replacement = session.slot in current.values()
        if session.missing_scans <= k and not replacement:
            continue
        # A readable different plate in the same bay is replacement evidence.
        # Do not merge identities or keep two active sessions for the same bay.
        # last_seen is an estimate from visual evidence, not the confirmation time.
        # Retain the old K=0 behavior as an explicitly labelled immediate-exit baseline.
        exit_time = session.last_seen_at if estimator == "last_seen" else now
        result.left.append(close_session(session, exit_time, subscribed=session.subscribed))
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
            retained = next((v.plate for v in active.values() if v.slot == s["slot"] and v.status == STATUS_ACTIVE), None)
            result.notifications.append(_unreadable_message(s["slot"], now, note, retained))

    db.commit()
    return result
