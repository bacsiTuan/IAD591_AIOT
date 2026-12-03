"""Parking fee rules.

- Stay of PARK_THRESHOLD_MINUTES (5) minutes or less: a "stop", free.
- Otherwise billed from arrival: $1 per full hour, plus for the leftover minutes
  $0.50 if under 30 min, $1.00 if 30 min or more.
- A plate with a valid monthly subscription is never billed.
"""

from datetime import datetime
from decimal import Decimal

from app.config import HALF_RATE, HOURLY_RATE, PARK_THRESHOLD_MINUTES


def minutes_between(start: datetime, end: datetime) -> int:
    return max(0, int((end - start).total_seconds() // 60))


def is_parked(minutes: int) -> bool:
    return minutes > PARK_THRESHOLD_MINUTES


def calculate_fee(minutes: int, *, subscribed: bool = False) -> Decimal:
    if subscribed or not is_parked(minutes):
        return Decimal("0.00")
    hours, rem = divmod(minutes, 60)
    amount = Decimal(str(HOURLY_RATE)) * hours
    if rem == 0:
        pass
    elif rem < 30:
        amount += Decimal(str(HALF_RATE))
    else:
        amount += Decimal(str(HOURLY_RATE))
    return amount.quantize(Decimal("0.01"))


def format_duration(minutes: int) -> str:
    hours, rem = divmod(minutes, 60)
    return f"{hours}h {rem}m" if hours else f"{rem}m"
