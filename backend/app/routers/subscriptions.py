"""Monthly subscriptions (passes): list, add, remove. Used by the React dashboard."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Subscription
from app.schemas import SubscriptionIn, SubscriptionOut
from app.services.subscriptions import subscription_state
from app.services.vision import normalize_plate

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


def _out(s: Subscription, today: date) -> SubscriptionOut:
    return SubscriptionOut(
        id=s.id,
        plate=s.plate,
        owner_name=s.owner_name,
        start_date=s.start_date,
        end_date=s.end_date,
        note=s.note,
        created_at=s.created_at,
        state=subscription_state(s, today),
    )


@router.get("", response_model=list[SubscriptionOut])
def list_subscriptions(q: str | None = None, db: Session = Depends(get_db)):
    stmt = select(Subscription).order_by(Subscription.end_date.desc(), Subscription.id.desc())
    if q:
        stmt = stmt.where(Subscription.plate.like(f"%{q.strip().upper()}%"))
    today = date.today()
    return [_out(s, today) for s in db.scalars(stmt).all()]


@router.post("", response_model=SubscriptionOut, status_code=201)
def add_subscription(body: SubscriptionIn, db: Session = Depends(get_db)):
    # Same cleaning as plates read from the camera, so the two always match.
    plate = normalize_plate(body.plate)
    if not plate or not any(c.isalnum() for c in plate):
        raise HTTPException(422, "Plate must contain letters or digits")
    sub = Subscription(
        plate=plate,
        owner_name=(body.owner_name or "").strip() or None,
        start_date=body.start_date,
        end_date=body.end_date,
        note=(body.note or "").strip() or None,
        created_at=datetime.now().replace(microsecond=0),
    )
    db.add(sub)
    db.commit()
    return _out(sub, date.today())


@router.delete("/{sub_id}", status_code=204)
def delete_subscription(sub_id: int, db: Session = Depends(get_db)):
    sub = db.get(Subscription, sub_id)
    if sub is None:
        raise HTTPException(404, f"Subscription {sub_id} not found")
    db.delete(sub)
    db.commit()
    return Response(status_code=204)
