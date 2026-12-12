"""Manual slot release: an operator makes a slot available and ends its parking session.

- the car's session is closed now and billed with the normal rules, and flagged as manual
- an object or an unreadable car in the slot is cleared too
- a SlotRelease row makes the next scans ignore what was there, so a car that is still
  physically in the slot is not re-entered a minute later (see tracker.apply_releases)
- a snapshot with the slot emptied is stored, so the dashboard shows the slot free at once
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.config import SLOT_COUNT
from app.models import STATUS_ACTIVE, ParkingSession, SlotRelease, Snapshot
from app.models import ParkingLayout
from app.services.layouts import metadata
from app.services.subscriptions import active_subscriptions
from app.services.tracker import TIME_FMT, _leave_message, close_session

MANUAL_SOURCE = "manual_release"


class SlotAlreadyFree(Exception):
    pass


@dataclass
class ReleaseResult:
    slot: int
    released_at: datetime
    reason: str | None
    left: list[dict] = field(default_factory=list)
    cleared_blocker: str | None = None
    cleared_unreadable: bool = False
    notifications: list[str] = field(default_factory=list)


def _empty(slot: int) -> dict:
    return {"slot": slot, "occupied": False, "plate": None, "confidence": 0.0, "blocker": None}


def _available_message(result: ReleaseResult) -> str:
    lines = [f"✅ Slot {result.slot} is available again", "🛠 Released manually by an operator"]
    for car in result.left:
        lines.append(f"Checked out: {car['plate']}")
    if result.cleared_unreadable:
        lines.append("Cleared: a car with an unreadable plate")
    if result.cleared_blocker:
        lines.append(f"Cleared: {result.cleared_blocker}")
    if result.reason:
        lines.append(f"Reason: {result.reason}")
    lines.append(f"Time: {result.released_at.strftime(TIME_FMT)}")
    return "\n".join(lines)


def release_slot(
    db: Session, slot: int, reason: str | None = None, now: datetime | None = None
) -> ReleaseResult:
    """Commits on success. Telegram messages are returned (not sent), like process_scan."""
    now = (now or datetime.now()).replace(microsecond=0)
    reason = (reason or "").strip() or None

    latest = db.scalars(select(Snapshot).order_by(Snapshot.id.desc()).limit(1)).first()
    latest_slots = list(latest.slots) if latest else []
    reading = next((s for s in latest_slots if s["slot"] == slot), _empty(slot))
    sessions = db.scalars(
        select(ParkingSession)
        .where(ParkingSession.status == STATUS_ACTIVE, ParkingSession.slot == slot)
        .order_by(ParkingSession.id)
    ).all()

    blocker = reading.get("blocker")
    unreadable = bool(reading.get("occupied")) and not reading.get("plate") and not sessions
    if not sessions and not reading.get("occupied") and not blocker:
        raise SlotAlreadyFree(f"Slot {slot} is already free")

    result = ReleaseResult(
        slot=slot,
        released_at=now,
        reason=reason,
        cleared_blocker=blocker,
        cleared_unreadable=unreadable,
    )

    subs = active_subscriptions(db, now.date())
    for session in sessions:
        session.released_manually = True
        result.left.append(close_session(session, now, subscribed=session.plate in subs))
        result.notifications.append(_leave_message(session, reason))

    db.add(
        SlotRelease(
            slot=slot,
            plate=sessions[0].plate if sessions else reading.get("plate"),
            had_car=bool(sessions) or bool(reading.get("occupied")),
            blocker=blocker,
            reason=reason,
            session_id=sessions[0].id if sessions else None,
            released_at=now,
            active=True,
        )
    )

    by_slot = {s["slot"]: dict(s) for s in latest_slots}
    by_slot[slot] = _empty(slot)
    layout = metadata(db.scalars(select(ParkingLayout).options(defer(ParkingLayout.image))).first())
    db.add(
        Snapshot(
            captured_at=now,
            slots=[by_slot.get(s["slot"], _empty(s["slot"])) for s in layout["slots"]],
            raw_model_output={"source": MANUAL_SOURCE, "slot": slot, "reason": reason, "layout_version": layout["version"]},
        )
    )

    result.notifications.append(_available_message(result))
    db.commit()
    return result
