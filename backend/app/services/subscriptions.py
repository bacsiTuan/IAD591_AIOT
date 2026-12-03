"""Monthly subscriptions: a plate with a pass covering today is not billed."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Subscription

STATE_ACTIVE = "active"
STATE_UPCOMING = "upcoming"
STATE_EXPIRED = "expired"


def subscription_state(sub: Subscription, today: date) -> str:
    if today < sub.start_date:
        return STATE_UPCOMING
    if today > sub.end_date:
        return STATE_EXPIRED
    return STATE_ACTIVE


def active_subscriptions(db: Session, today: date) -> dict[str, Subscription]:
    """plate -> the subscription valid today (the one ending last if several overlap)."""
    rows = db.scalars(
        select(Subscription)
        .where(Subscription.start_date <= today, Subscription.end_date >= today)
        .order_by(Subscription.end_date)
    ).all()
    return {s.plate: s for s in rows}
