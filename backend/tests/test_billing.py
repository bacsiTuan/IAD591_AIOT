from decimal import Decimal

import pytest

from app.services.billing import calculate_fee, is_parked


@pytest.mark.parametrize(
    "minutes, expected",
    [
        (0, "0.00"),
        (4, "0.00"),
        (5, "0.00"),  # exactly 5 min is still a stop
        (6, "0.50"),  # parked, billed from arrival
        (20, "0.50"),
        (29, "0.50"),
        (30, "1.00"),
        (45, "1.00"),
        (60, "1.00"),
        (70, "1.50"),
        (100, "2.00"),
        (120, "2.00"),
        (150, "3.00"),
    ],
)
def test_calculate_fee(minutes, expected):
    assert calculate_fee(minutes) == Decimal(expected)


def test_is_parked_threshold():
    assert not is_parked(5)
    assert is_parked(6)
