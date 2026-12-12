"""Read-only visit ledger; timestamps in existing deployment DB rows are UTC."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, defer

from app.database import get_db
from app.models import STATUS_ACTIVE, STATUS_COMPLETED, ParkingLayout, ParkingSession, SlotRelease
from app.routers.dashboard import _last_scan_time, _session_out
from app.schemas import SessionOut
from app.services.layouts import metadata

router = APIRouter(prefix="/api/history", tags=["history"])
VIETNAM = timezone(timedelta(hours=7))


def utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class HistoryVisit(SessionOut):
    space_name: str | None = None
    first_snapshot_id: int | None = None
    last_snapshot_id: int | None = None
    release_reason: str | None = None


class HistoryStats(BaseModel):
    visits: int
    vehicles: int
    active: int
    completed: int
    closed_fees: float
    active_estimate: float


class HistoryPage(BaseModel):
    items: list[HistoryVisit]
    total: int
    limit: int
    offset: int
    stats: HistoryStats
    server_time: datetime
    last_analyzed_at: datetime | None
    time_zone: str = "Asia/Ho_Chi_Minh"
    currency: str = "USD"
    current_mode: str


@router.get("", response_model=HistoryPage)
def visit_history(
    q: str = Query("", max_length=32),
    plate: str | None = Query(None, max_length=32),
    status: Literal["all", "active", "completed"] = "all",
    pass_type: Literal["all", "monthly", "visitor"] = "all",
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Entry date from must be on or before entry date to")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    db_now = now.replace(tzinfo=None)
    filters = []
    if q.strip():
        filters.append(ParkingSession.plate.contains(q.strip().upper(), autoescape=True))
    if plate and plate.strip():
        filters.append(ParkingSession.plate == plate.strip().upper())
    if status != "all":
        filters.append(ParkingSession.status == status)
    if pass_type != "all":
        filters.append(ParkingSession.subscribed.is_(pass_type == "monthly"))
    # Date controls represent ENTRY dates in Vietnam, even when the UTC date is the previous day.
    if date_from:
        start = datetime.combine(date_from, time.min, VIETNAM).astimezone(timezone.utc).replace(tzinfo=None)
        filters.append(ParkingSession.entered_at >= start)
    if date_to:
        end = datetime.combine(date_to, time.min, VIETNAM).astimezone(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
        filters.append(ParkingSession.entered_at < end)

    total, vehicles, active, completed, closed_fees = db.execute(select(
        func.count(ParkingSession.id), func.count(func.distinct(ParkingSession.plate)),
        func.sum(case((ParkingSession.status == STATUS_ACTIVE, 1), else_=0)),
        func.sum(case((ParkingSession.status == STATUS_COMPLETED, 1), else_=0)),
        func.sum(case((ParkingSession.status == STATUS_COMPLETED, ParkingSession.amount), else_=0)),
    ).where(*filters)).one()
    active_rows = db.scalars(select(ParkingSession).where(*filters, ParkingSession.status == STATUS_ACTIVE)).all()
    estimate = sum(_session_out(s, db_now).amount for s in active_rows)
    rows = db.scalars(select(ParkingSession).where(*filters)
                      .order_by(ParkingSession.entered_at.desc(), ParkingSession.id.desc())
                      .offset(offset).limit(limit)).all()
    layout = metadata(db.scalars(select(ParkingLayout).options(defer(ParkingLayout.image))).first())
    names = {space["slot"]: space["name"] for space in layout.get("slots", [])}
    reasons = {}
    if rows:
        releases = db.scalars(select(SlotRelease).where(SlotRelease.session_id.in_([s.id for s in rows]))
                              .order_by(SlotRelease.released_at.desc(), SlotRelease.id.desc())).all()
        for release in releases:
            reasons.setdefault(release.session_id, release.reason)
    visits = []
    for row in rows:
        item = _session_out(row, db_now).model_dump()
        for field in ("entered_at", "last_seen_at", "exited_at"):
            item[field] = utc(item[field])
        visits.append(HistoryVisit(**item, space_name=names.get(row.slot),
                                   first_snapshot_id=row.first_snapshot_id, last_snapshot_id=row.last_snapshot_id,
                                   release_reason=reasons.get(row.id) if row.released_manually else None))
    return HistoryPage(items=visits, total=total, limit=limit, offset=offset,
                       stats=HistoryStats(visits=total, vehicles=vehicles, active=active or 0,
                                          completed=completed or 0, closed_fees=round(float(closed_fees or 0), 2),
                                          active_estimate=round(estimate, 2)),
                       server_time=now, last_analyzed_at=utc(_last_scan_time(db)), current_mode=layout.get("mode", "fixed"))
