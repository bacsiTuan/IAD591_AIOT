from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models import STATUS_ACTIVE, STATUS_COMPLETED, ParkingSession, Snapshot
from app.services.tracker import process_scan
from app.services.vision import normalize_slots

T0 = datetime(2026, 12, 3, 9, 0, 0)
X_CENTER = {1: 0.12, 2: 0.37, 3: 0.62, 4: 0.88}


def car(slot, plate, confidence=0.9, x_center=None):
    return {
        "description": "toy car",
        "position": f"slot {slot}",
        "x_center": X_CENTER[slot] if x_center is None else x_center,
        "slot": slot,
        "plate": plate,
        "confidence": confidence,
    }


def scan(**plates_by_slot):
    """scan(s1="30A-123") -> model output with that car in slot 1, normalized."""
    raw = {
        "layout": "lines at 1/4, 1/2, 3/4",
        "cars": [car(int(k[1:]), plate) for k, plate in plates_by_slot.items()],
        "notes": "",
    }
    return normalize_slots(raw), raw


def run(db, at_minutes, **plates):
    slots, raw = scan(**plates)
    return process_scan(db, slots, raw, now=T0 + timedelta(minutes=at_minutes))


def test_parked_car_lifecycle(db):
    r = run(db, 0, s2="30A-12345")
    assert [e["plate"] for e in r.entered] == ["30A-12345"]
    assert len(r.notifications) == 1 and "entered" in r.notifications[0]

    r = run(db, 3, s2="30A-12345")
    assert r.still_parked[0]["is_parked"] is False
    assert r.notifications == []

    r = run(db, 10, s2="30A-12345")
    assert r.still_parked[0]["is_parked"] is True

    run(db, 75, s2="30A-12345")
    r = run(db, 80)  # car gone; trigger came late
    assert len(r.left) == 1
    left = r.left[0]
    assert left["duration_minutes"] == 80  # exit = system time of the scan that misses the car
    assert left["amount"] == 1.50
    assert "Bill: $1.50" in r.notifications[0]
    assert "Out: 2026-12-03 10:20:00" in r.notifications[0]

    sessions = db.scalars(select(ParkingSession)).all()
    assert len(sessions) == 1
    s = sessions[0]
    assert s.status == STATUS_COMPLETED
    assert s.amount == Decimal("1.50")
    assert s.exited_at == T0 + timedelta(minutes=80)
    assert db.query(Snapshot).count() == 5


def test_short_stop_not_charged(db):
    run(db, 0, s1="51F-99999")
    run(db, 3, s1="51F-99999")
    r = run(db, 4)
    assert r.left[0]["duration_minutes"] == 4
    assert r.left[0]["amount"] == 0
    assert r.left[0]["is_parked"] is False
    assert "no charge" in r.notifications[0]


def test_car_leaves_slot1_while_other_enters_slot2(db):
    """Regression: new car in slot 2 must not be reported as slot 1."""
    run(db, 0, s1="AAA-111")
    r = run(db, 30, s2="BBB-222")
    assert r.entered == [{"plate": "BBB-222", "slot": 2, "entered_at": T0 + timedelta(minutes=30)}]
    assert r.left[0]["plate"] == "AAA-111" and r.left[0]["slot"] == 1
    assert r.slots[0]["occupied"] is False
    assert r.slots[1]["plate"] == "BBB-222"


def test_multiple_cars_and_slot_move(db):
    run(db, 0, s1="AAA-1", s3="BBB-2")
    r = run(db, 1, s2="AAA-1", s3="BBB-2", s4="CCC-3")
    assert [e["plate"] for e in r.entered] == ["CCC-3"]
    active = {s.plate: s for s in db.scalars(select(ParkingSession)).all()}
    assert active["AAA-1"].slot == 2
    assert all(s.status == STATUS_ACTIVE for s in active.values())


def test_unreadable_plate_gets_no_session(db):
    raw = {"layout": "", "cars": [car(3, None, confidence=0)], "notes": "blurry"}
    slots = normalize_slots(raw)
    r = process_scan(db, slots, raw, now=T0)
    assert r.entered == []
    assert len(slots) == 4
    assert slots[2]["occupied"] is True and slots[0]["occupied"] is False


def test_lone_car_keeps_its_position_slot():
    slots = normalize_slots({"cars": [car(2, "BBB-222")]})
    assert [s["occupied"] for s in slots] == [False, True, False, False]


def test_slot_falls_back_to_x_center():
    slots = normalize_slots({"cars": [car(2, "BBB-222") | {"slot": 0, "x_center": 0.6}]})
    assert slots[2]["plate"] == "BBB-222"


def test_two_cars_same_slot_resolved_by_x_center():
    raw = {
        "cars": [
            car(1, "AAA-111", confidence=0.95, x_center=0.1),
            car(1, "BBB-222", confidence=0.6, x_center=0.4),  # really in slot 2
        ]
    }
    slots = normalize_slots(raw)
    assert slots[0]["plate"] == "AAA-111"
    assert slots[1]["plate"] == "BBB-222"


def test_normalize_dedupes_and_cleans_plates():
    raw = {
        "cars": [
            car(1, "30a 123.45", confidence=0.5),
            car(2, "30A-123.45 ", confidence=0.9),
            car(3, "30A12345", confidence=0.9),
            car(4, "30A-123.45", confidence=0.4),  # same plate as slot 2, less sure
        ]
    }
    slots = normalize_slots(raw)
    assert slots[0]["plate"] == "30A123.45"
    assert slots[1]["plate"] == "30A-123.45"
    assert slots[2]["plate"] == "30A12345"
    assert slots[3]["plate"] is None and slots[3]["occupied"] is True
