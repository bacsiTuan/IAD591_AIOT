from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import app
from app.models import ParkingLayout, ParkingSession, SlotRelease, Snapshot
from app.routers import history


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        value = cls(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)


@pytest.fixture()
def visits(db, monkeypatch):
    monkeypatch.setattr(history, "datetime", Clock)
    def add(id, plate, entered, status="completed", minutes=60, amount=1, slot=1, monthly=False, manual=False):
        start=datetime.fromisoformat(entered)
        row=ParkingSession(id=id,plate=plate,slot=slot,entered_at=start,last_seen_at=start,
            exited_at=None if status=="active" else start,status=status,is_parked=minutes>5,
            subscribed=monthly,released_manually=manual,duration_minutes=minutes,amount=Decimal(str(amount)))
        db.add(row)
    add(1,"30A66666","2026-12-12T17:00:00")
    add(2,"30A66666","2026-12-13T23:00:00",status="active")
    add(3,"37K7777","2026-12-12T16:59:59",minutes=6,amount=.5,slot=3)
    add(4,"30M02764","2026-12-13T16:59:59",monthly=True,amount=0,slot=4)
    add(5,"51F12345","2026-12-12T20:00:00",minutes=10,amount=.5,slot=2,manual=True)
    db.flush()
    db.add(SlotRelease(slot=2,plate="51F12345",had_car=True,reason="Demo complete",session_id=5,
                        released_at=datetime(2026,12,12,20),active=False))
    db.commit()


def test_ledger_paginates_but_totals_cover_all_filtered_records(db, visits):
    with TestClient(app) as client:
        result=client.get("/api/history?limit=2").json()
        assert result["total"]==5 and [s["id"] for s in result["items"]]==[2,4]
        assert result["stats"]==dict(visits=5,vehicles=4,active=1,completed=4,closed_fees=2,active_estimate=1)
        assert [s["id"] for s in client.get("/api/history?limit=2&offset=2").json()["items"]]==[5,1]
        assert result["time_zone"]=="Asia/Ho_Chi_Minh" and result["currency"]=="USD"
        assert result["items"][0]["entered_at"].endswith("Z")
        assert result["items"][0]["exited_at"] is None
        assert result["server_time"].endswith("Z")


def test_vietnam_entry_date_boundaries_and_combined_filters(db, visits):
    with TestClient(app) as client:
        result=client.get("/api/history?date_from=2026-12-13&date_to=2026-12-13").json()
        assert {s["id"] for s in result["items"]}=={1,4,5}
        result=client.get("/api/history?date_from=2026-12-13&date_to=2026-12-13&pass_type=monthly").json()
        assert [s["id"] for s in result["items"]]==[4] and result["stats"]["closed_fees"]==0
        result=client.get("/api/history?plate=%2030a66666%20&status=active&pass_type=visitor").json()
        assert [s["id"] for s in result["items"]]==[2]
        assert result["stats"]["closed_fees"]==0 and result["stats"]["active_estimate"]==1


def test_search_manual_reason_and_missing_evidence_are_explicit(db, visits):
    with TestClient(app) as client:
        result=client.get("/api/history?q=51f").json()
        assert result["total"]==1
        visit=result["items"][0]
        assert visit["release_reason"]=="Demo complete" and visit["released_manually"]
        assert visit["first_snapshot_id"] is None and visit["last_snapshot_id"] is None
        assert client.get("/api/history?q=%25").json()["total"]==0
        assert client.get("/api/history?plate=missing").json()["stats"]["visits"]==0
        assert client.get("/api/history?offset=999").json()["items"]==[]


@pytest.mark.parametrize("query",["limit=0","limit=101","offset=-1","status=paid","pass_type=unknown",
                                  "date_from=2026-12-14&date_to=2026-12-13","date_to=not-a-date"])
def test_bad_filters_rejected(db, query):
    with TestClient(app) as client:
        assert client.get("/api/history?"+query).status_code==422


def test_history_read_does_not_create_or_close_sessions(db, visits):
    with TestClient(app) as client:
        for _ in range(2): assert client.get("/api/history").status_code==200
    assert db.scalar(select(func.count()).select_from(ParkingSession))==5
    assert db.get(ParkingSession,2).status=="active"
    assert db.scalar(select(func.count()).select_from(Snapshot))==0


def test_current_space_name_and_scan_ids_are_exposed_without_historical_photo_claim(db, visits):
    from app.services.layouts import metadata
    layout=metadata(None)
    db.add(ParkingLayout(id=1,version="a"*32,name="Garage",device_id="garage-1",slots=layout["slots"],
                         settings={},image_width=100,image_height=100,image=b"unused",updated_at=datetime(2026,12,12)))
    db.commit()
    with TestClient(app) as client:
        result=client.get("/api/history?plate=30A66666").json()
        assert result["items"][0]["space_name"]==layout["slots"][0]["name"]
        assert result["items"][0]["first_snapshot_id"] is None
