from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models import STATUS_ACTIVE, STATUS_COMPLETED, ParkingSession, Snapshot, Subscription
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


def run(db, at_minutes, obstacles=(), **plates):
    """obstacles: [(slot, "description"), ...]"""
    slots, raw = scan(**plates)
    if obstacles:
        raw["obstacles"] = [
            {"description": d, "position": "", "x_center": X_CENTER[n], "slot": n}
            for n, d in obstacles
        ]
        slots = normalize_slots(raw)
    return process_scan(db, slots, raw, now=T0 + timedelta(minutes=at_minutes))


def add_pass(db, plate, start, end):
    db.add(Subscription(plate=plate, start_date=start, end_date=end, created_at=T0))
    db.commit()


def test_subscribed_car_is_not_billed(db):
    add_pass(db, "30A-12345", date(2026, 12, 1), date(2026, 12, 31))
    r = run(db, 0, s1="30A-12345", s2="51F-99999")
    assert {e["plate"]: e["subscribed"] for e in r.entered} == {
        "30A-12345": True,
        "51F-99999": False,
    }
    assert "Monthly pass, valid until 2026-12-31" in r.notifications[0]

    r = run(db, 90, s1="30A-12345", s2="51F-99999")
    fees = {e["plate"]: e["current_fee"] for e in r.still_parked}
    assert fees == {"30A-12345": 0.0, "51F-99999": 2.0}

    r = run(db, 100)
    left = {e["plate"]: e for e in r.left}
    assert left["30A-12345"]["amount"] == 0 and left["30A-12345"]["subscribed"] is True
    assert left["51F-99999"]["amount"] == 2.0
    assert any("Monthly pass — no charge" in m for m in r.notifications)


def test_expired_or_future_pass_is_billed(db):
    add_pass(db, "AAA-111", date(2026, 11, 1), date(2026, 11, 30))  # ended yesterday
    add_pass(db, "BBB-222", date(2026, 12, 4), date(2027, 1, 3))  # starts tomorrow
    run(db, 0, s1="AAA-111", s2="BBB-222")
    r = run(db, 60)
    assert [e["amount"] for e in r.left] == [1.0, 1.0]
    assert not any(e["subscribed"] for e in r.left)


def test_pass_ending_today_still_covers_today(db):
    add_pass(db, "AAA-111", date(2026, 11, 3), date(2026, 12, 3))
    run(db, 0, s1="AAA-111")
    r = run(db, 120)
    assert r.left[0]["amount"] == 0


def test_blocker_alert_sent_once_then_cleared(db):
    r = run(db, 0, obstacles=[(3, "red plastic chair")], s1="AAA-111")
    assert r.blocked == [{"slot": 3, "blocker": "red plastic chair"}]
    assert r.slots[2]["blocker"] == "red plastic chair" and r.slots[2]["occupied"] is False
    assert any("🚧 Slot 3 is blocked" in m and "red plastic chair" in m for m in r.notifications)

    r = run(db, 1, obstacles=[(3, "red plastic chair")], s1="AAA-111")
    assert r.blocked == [] and r.notifications == []  # no repeat while it stays

    r = run(db, 2, s1="AAA-111")
    assert r.cleared == [{"slot": 3, "blocker": "red plastic chair"}]
    assert any("Slot 3 is clear again" in m for m in r.notifications)


def test_several_obstacles_in_one_slot_are_joined():
    raw = {
        "cars": [],
        "obstacles": [
            {"description": "motorbike", "position": "", "x_center": 0.9, "slot": 4},
            {"description": "helmet", "position": "", "x_center": 0.85, "slot": 0},
        ],
    }
    slots = normalize_slots(raw)
    assert slots[3]["blocker"] == "motorbike, helmet"
    assert [s["blocker"] for s in slots[:3]] == [None, None, None]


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
    assert r.entered == [
        {"plate": "BBB-222", "slot": 2, "entered_at": T0 + timedelta(minutes=30), "subscribed": False}
    ]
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
    assert r.unreadable == [{"slot": 3}]
    assert len(r.notifications) == 1
    assert "Unreadable plate in slot 3" in r.notifications[0]
    assert "Note: blurry" in r.notifications[0]


def test_unreadable_plate_alert_sent_once_until_slot_changes(db):
    r = run(db, 0, s2=None)
    assert r.unreadable == [{"slot": 2}]

    r = run(db, 1, s2=None)
    assert r.unreadable == [] and r.notifications == []  # no repeat while it stays

    r = run(db, 2, s2="BBB-222")  # plate now readable: normal entry, no unreadable alert
    assert r.unreadable == [] and [e["plate"] for e in r.entered] == ["BBB-222"]

    r = run(db, 3, s2=None)  # unreadable again -> alert again
    assert r.unreadable == [{"slot": 2}]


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
