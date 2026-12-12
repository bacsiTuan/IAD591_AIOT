from datetime import datetime,timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.models import ParkingSession
from app.services.tracker import process_scan

T0=datetime(2026,12,13,0)
def frame(plate="30A66666",occupied=True):
    return [{"slot":1,"occupied":occupied,"plate":plate if occupied else None,"confidence":.9 if plate else 0,"blocker":None}]
def scan(db,minute,plate="30A66666",occupied=True,k=2):
    return process_scan(db,frame(plate,occupied),{},T0+timedelta(minutes=minute),grace_misses=k)

def test_two_misses_are_tolerated_and_recognition_resets_counter(db):
    scan(db,0);scan(db,10)
    assert scan(db,11,None).left==[] and scan(db,12,None).left==[]
    row=db.scalars(select(ParkingSession)).one()
    assert row.missing_scans==2 and row.last_seen_at==T0+timedelta(minutes=10)
    assert scan(db,13).entered==[]
    assert row.missing_scans==0 and row.last_seen_at==T0+timedelta(minutes=13)
    assert scan(db,14,None).left==[] and scan(db,15,None).left==[]
    result=scan(db,16,None)
    assert len(result.left)==1 and result.left[0]["duration_minutes"]==13
    assert result.left[0]["exited_at"]==T0+timedelta(minutes=13)
    assert result.left[0]["amount"]==.5 and row.status=="completed"

def test_missed_vehicle_uses_the_same_rule_and_state_survives_new_db_session(db):
    scan(db,0);scan(db,35)
    scan(db,36,occupied=False)
    with Session(db.get_bind()) as other:
        assert scan(other,37,occupied=False).left==[]
        assert scan(other,38,occupied=False).left[0]["duration_minutes"]==35

def test_default_policy_uses_config_and_unreadable_message_does_not_claim_identity_was_lost(db,monkeypatch):
    monkeypatch.setattr(get_settings(),"tracker_grace_misses",2)
    process_scan(db,frame(),{},T0)
    result=process_scan(db,frame(None),{},T0+timedelta(minutes=1))
    assert result.left==[] and "retained provisionally" in result.notifications[0]

def test_wrong_read_is_not_silently_merged_into_another_plate(db):
    scan(db,0);result=scan(db,1,"30A66665")
    assert result.entered[0]["plate"]=="30A66665"
    assert result.left[0]["plate"]=="30A66666"
    # A different readable plate is replacement evidence, not an identity match.
    # This deliberately documents the substitution-error limitation.
    rows=db.scalars(select(ParkingSession)).all()
    assert len(rows)==2 and sum(r.status=="active" for r in rows)==1
