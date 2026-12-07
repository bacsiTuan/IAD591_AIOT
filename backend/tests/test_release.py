from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import STATUS_COMPLETED, ParkingSession, SlotRelease
from app.routers import parking
from app.services.release import SlotAlreadyFree, release_slot
from tests.test_tracker import T0, run


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def test_release_ends_session_bills_and_notifies(db):
    run(db, 0, s2="AAA-111")
    r = release_slot(db, 2, "car towed", now=at(45))

    assert len(r.left) == 1
    left = r.left[0]
    assert left["plate"] == "AAA-111" and left["released_manually"] is True
    assert left["duration_minutes"] == 45 and left["amount"] == 1.0

    s = db.scalars(select(ParkingSession)).one()
    assert s.status == STATUS_COMPLETED and s.exited_at == at(45)
    assert s.released_manually is True and s.amount == Decimal("1.00")

    # "car left" (with the bill) + "slot available"
    assert len(r.notifications) == 2
    assert "🏁 Car left" in r.notifications[0] and "Bill: $1.00" in r.notifications[0]
    assert "Ended manually" in r.notifications[0] and "car towed" in r.notifications[0]
    assert "Slot 2 is available again" in r.notifications[1]


def test_car_still_there_is_not_re_entered(db):
    run(db, 0, s2="AAA-111")
    release_slot(db, 2, now=at(10))

    r = run(db, 11, s2="AAA-111")  # camera still sees it
    assert r.entered == [] and r.notifications == []
    assert r.slots[1]["occupied"] is False
    assert db.scalars(select(SlotRelease)).one().active is True

    r = run(db, 12)  # now it has gone: release ends quietly
    assert r.left == [] and r.notifications == []
    assert db.scalars(select(SlotRelease)).one().active is False

    r = run(db, 30, s2="AAA-111")  # it comes back later: a normal new visit
    assert [e["plate"] for e in r.entered] == ["AAA-111"]


def test_different_car_in_released_slot_is_tracked(db):
    run(db, 0, s2="AAA-111")
    release_slot(db, 2, now=at(10))
    r = run(db, 11, s2="BBB-222")
    assert [e["plate"] for e in r.entered] == ["BBB-222"]
    assert db.scalars(select(SlotRelease)).one().active is False


def test_release_clears_blocker_without_repeat_alert(db):
    run(db, 0, obstacles=[(3, "red plastic chair")])
    r = release_slot(db, 3, now=at(5))
    assert r.left == [] and r.cleared_blocker == "red plastic chair"
    assert len(r.notifications) == 1 and "Cleared: red plastic chair" in r.notifications[0]

    r = run(db, 6, obstacles=[(3, "red plastic chair")])  # chair still there
    assert r.blocked == [] and r.notifications == []
    assert r.slots[2]["blocker"] is None


def test_release_clears_unreadable_car(db):
    raw = {"layout": "", "cars": [], "notes": ""}
    from app.services.tracker import process_scan
    from app.services.vision import normalize_slots

    raw["cars"] = [{"description": "car", "position": "", "x_center": 0.12, "slot": 1,
                    "plate": None, "confidence": 0}]
    process_scan(db, normalize_slots(raw), raw, now=at(0))

    r = release_slot(db, 1, now=at(2))
    assert r.cleared_unreadable is True and r.left == []

    r = process_scan(db, normalize_slots(raw), raw, now=at(3))
    assert r.unreadable == [] and r.notifications == []


def test_release_free_slot_raises(db):
    run(db, 0, s1="AAA-111")
    with pytest.raises(SlotAlreadyFree):
        release_slot(db, 4, now=at(1))


def test_release_endpoint(db, monkeypatch):
    run(db, 0, s1="AAA-111")
    sent: list[str] = []

    async def fake_send_many(messages):
        sent.extend(messages)

    monkeypatch.setattr(parking.telegram, "send_many", fake_send_many)
    with TestClient(app) as client:
        r = client.post("/api/parking/slots/1/release", json={"reason": "test"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["slot"] == 1 and body["left"][0]["plate"] == "AAA-111"
        assert len(sent) == 2

        status = client.get("/api/parking/status").json()
        assert status["slots"][0]["occupied"] is False
        assert status["updated_at"] == T0.isoformat()  # last camera scan, not the release

        hist = client.get("/api/cars/AAA-111/history").json()
        assert hist["sessions"][0]["released_manually"] is True

        assert client.post("/api/parking/slots/1/release").status_code == 409
        assert client.post("/api/parking/slots/5/release").status_code == 422
