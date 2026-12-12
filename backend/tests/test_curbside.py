import io
import json
from types import SimpleNamespace
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text
from app.config import get_settings
from app.database import SessionLocal, engine, ensure_schema
from app.main import app
from app.models import CurbsideObservation, ParkingSession, Snapshot
from app.routers import parking
from app.services import vision
from app.services.curbside import RECT, evaluate, homography, project
from app.services.layouts import get_layout
from app.services.tracker import process_scan

HEADERS={"X-Camera-Token":"curb-test-key"}
LANE=[[.2,.1],[.8,.1],[.9,.9],[.1,.9]]


def image():
    out=io.BytesIO();Image.new("RGB",(800,600),"#243c4b").save(out,"JPEG");return out.getvalue()


def config(length=20,edges=True):
    return {"version":None,"mode":"curbside","name":"Curb survey","device_id":"garage-1",
            "slots":[{"slot":1,"name":"Curb","points":LANE}],
            "curbside":{"length_m":length,"vehicle_length_m":4.5,"clearance_m":.5,"include_end_gaps":edges}}


def layout(length=20,edges=True):
    return {**config(length,edges),"configured":True,"image_width":800,"image_height":600,"version":"test"}


def detection(start,end,**extra):
    matrix=homography(RECT,LANE)
    return {"description":"parked car","plate":"30A-12345","confidence":.95,"visibility":"clear",
            "footprint":[project(matrix,p) for p in [[.1,start],[.9,start],[.9,end],[.1,end]]],**extra}


def raw():
    return {"coverage":"complete","cars":[detection(.1,.25),detection(.55,.7,plate=None)],"obstacles":[],"uncertain_regions":[],"notes":""}


def save(client,value):
    return client.put("/api/parking/layout",headers=HEADERS,data={"config":json.dumps(value)},files={"image":("curb.jpg",image(),"image/jpeg")})


@pytest.fixture(autouse=True)
def key(monkeypatch):monkeypatch.setattr(get_settings(),"camera_ws_token","curb-test-key")


def test_projective_calibration_uses_ground_plane_not_linear_image_distance():
    matrix=homography(LANE,RECT)
    x,y=project(matrix,(.5,.4428571428571429))
    assert x==pytest.approx(.5) and y==pytest.approx(.5)
    for p,q in zip(LANE,RECT):assert project(matrix,p)==pytest.approx(q)
    with pytest.raises(ValueError):homography([[0,0]]*4,RECT)


def test_calibrated_gaps_and_clearance_between_cars_and_ends():
    result=evaluate(raw(),layout())
    assert [g["length_m"] for g in result["gaps"]]==pytest.approx([2,6,6])
    assert [g["suitable"] for g in result["gaps"]]==[False,True,True]
    assert result["summary"]["suitable_gaps"]==2
    assert result["required_length_m"]==5.5
    internal=evaluate(raw(),layout(edges=False))
    assert len(internal["gaps"])==1 and internal["gaps"][0]["length_m"]==6


def test_uncalibrated_results_never_invent_metres_or_fit():
    result=evaluate(raw(),layout(length=None))
    assert result["calibrated"] is False
    assert result["gaps"][1]["fraction"]==pytest.approx(.3)
    assert all(g["length_m"] is None and g["suitable"] is None and g["estimated_capacity"] is None for g in result["gaps"])
    assert result["summary"]["suitable_gaps"] is None


def test_overlapping_objects_are_merged_and_obstacles_split_candidate_intervals():
    value=raw();value["cars"]=[detection(.1,.4),detection(.3,.6)]
    result=evaluate(value,layout())
    assert [g["length_m"] for g in result["gaps"]]==pytest.approx([2,8])
    value=raw();value["obstacles"]=[detection(.32,.36,plate=None,description="Cone")]
    result=evaluate(value,layout())
    assert [g["length_m"] for g in result["gaps"]]==pytest.approx([2,1.4,3.8,6])
    assert result["summary"]["suitable_gaps"]==1


@pytest.mark.parametrize("change",["partial","unusable","partial_car","low_confidence"])
def test_hidden_or_uncertain_road_is_not_reported_as_empty(change):
    value=raw()
    if change in {"partial","unusable"}:value["coverage"]=change
    if change=="partial_car":value["cars"][0]["visibility"]="partial"
    if change=="low_confidence":value["cars"][0]["confidence"]=.3
    result=evaluate(value,layout())
    assert result["gaps"]==[] and result["summary"]["suitable_gaps"]==0
    assert result["unknown_regions"]


def test_explicit_occlusion_excludes_only_unobserved_longitudinal_intervals():
    value=raw();value["coverage"]="partial"
    value["uncertain_regions"]=[{"footprint":detection(.4,.8)["footprint"],"reason":"Hidden behind foreground car"}]
    result=evaluate(value,layout())
    assert [g["length_m"] for g in result["gaps"]]==pytest.approx([2,3,4])
    assert all(not g["suitable"] for g in result["gaps"])


def test_empty_visible_curb_and_threshold_boundaries():
    value={**raw(),"cars":[]}
    result=evaluate(value,layout())
    assert len(result["gaps"])==1 and result["gaps"][0]["length_m"]==20
    assert result["gaps"][0]["estimated_capacity"]==3
    result=evaluate(raw(),layout(length=5.5/.3,edges=False))
    assert result["gaps"][0]["suitable"] is True
    result=evaluate(raw(),layout(length=5.5/.3-.01,edges=False))
    assert result["gaps"][0]["suitable"] is False


@pytest.mark.parametrize("bad",["missing_coverage","crossing","nan","outside","negative_confidence"])
def test_invalid_detections_fail_instead_of_claiming_empty_space(bad):
    value=raw()
    if bad=="missing_coverage":value.pop("coverage")
    if bad=="crossing":value["cars"][0]["footprint"][1],value["cars"][0]["footprint"][2]=value["cars"][0]["footprint"][2],value["cars"][0]["footprint"][1]
    if bad=="nan":value["cars"][0]["confidence"]=float("nan")
    if bad=="outside":value["cars"][0]["footprint"][0]=[-.1,.1]
    if bad=="negative_confidence":value["cars"][0]["confidence"]=-1
    with pytest.raises(ValueError):evaluate(value,layout())


def test_curbside_configuration_validation_and_active_session_guard(db):
    with TestClient(app) as client:
        value=config();value["slots"]*=2
        assert save(client,value).status_code==422
        for length in [-1,0,2000,float("nan")]:
            value=config(length);assert save(client,value).status_code==422
        process_scan(db,[{"slot":2,"occupied":True,"plate":"ACTIVE","confidence":1}],{})
        assert save(client,config()).status_code==409
        assert client.get("/api/parking/layout").json()["mode"]=="fixed"


def test_real_pipeline_persists_exact_image_and_results_without_billing_or_telegram(db,monkeypatch):
    calls=[];output=raw()
    async def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(output),refusal=None),finish_reason="stop")],usage=None,model="fixture",id="fixture",model_dump=lambda **kw:{"output":output})
    monkeypatch.setattr(vision,"_get_client",lambda:SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    async def forbidden(*args):raise AssertionError("Gap surveys must not change billing or notify Telegram")
    monkeypatch.setattr(parking.telegram,"send_many",forbidden)
    with TestClient(app) as client:
        response=save(client,config());assert response.status_code==200,response.text
        saved=response.json()
        assert client.post("/api/parking/slots/1/release").status_code==409
        before=client.get("/api/parking/status").json()
        assert before["mode"]=="curbside" and before["curbside"] is None and before["slots"]==[]
        def analyze():return client.post("/api/parking/check",files={"image":("curb.jpg",image(),"image/jpeg")})
        response=analyze();assert response.status_code==200,response.text
        first=response.json()["curbside"]
        assert response.json()["snapshot_id"] is None and response.json()["events"]["entered"]==[]
        assert first["summary"]["suitable_gaps"]==2
        assert calls[0]["response_format"]["json_schema"]["name"]=="curbside_objects"
        assert "prefixItems" not in json.dumps(calls[0]["response_format"])
        status=client.get("/api/parking/status").json()
        assert status["free_count"]==2 and status["occupied_count"]==2
        path="/api/parking/curbside/image.jpg"
        assert client.get(path,params={"analysis_id":first["analysis_id"]}).status_code==401
        response=client.get(path,params={"analysis_id":first["analysis_id"]},headers=HEADERS)
        assert response.status_code==200 and response.content.startswith(b"\xff\xd8")
        assert response.headers["cache-control"]=="no-store"
        output["coverage"]="partial"
        second=analyze().json()["curbside"]
        assert second["gaps"]==[]
        assert client.get(path,params={"analysis_id":first["analysis_id"]},headers=HEADERS).status_code==404
        output["cars"][0]["footprint"]=[[0,0]]*4
        assert analyze().status_code==502
        assert client.get("/api/parking/status").json()["curbside"]["analysis_id"]==second["analysis_id"]
        value=config();value["version"]=saved["version"];value["curbside"]["length_m"]=30
        assert save(client,value).status_code==200
        assert client.get("/api/parking/status").json()["curbside"] is None
        assert client.get(path,params={"analysis_id":second["analysis_id"]},headers=HEADERS).status_code==404
    assert db.scalar(select(func.count()).select_from(CurbsideObservation))==1
    assert db.scalar(select(func.count()).select_from(ParkingSession))==0
    assert db.scalar(select(func.count()).select_from(Snapshot))==0


def test_schema_upgrade_adds_nullable_settings_to_existing_layout_table(db):
    db.execute(text("ALTER TABLE parking_layouts DROP COLUMN settings"));db.commit()
    ensure_schema()
    assert "settings" in {c["name"] for c in inspect(engine).get_columns("parking_layouts")}
    assert get_layout()["mode"]=="fixed"


def test_websocket_capture_uses_the_same_curbside_pipeline(db,monkeypatch):
    async def analyze(data,ctype):return [],{"curbside":evaluate(raw(),get_layout())}
    monkeypatch.setattr(parking,"analyze_image",analyze)
    with TestClient(app) as client:
        assert save(client,config()).status_code==200
        with client.websocket_connect("/api/cameras/garage-1/ws",headers=HEADERS) as ws:
            ws.receive_json()
            assert client.post("/api/cameras/garage-1/capture",headers=HEADERS).status_code==202
            assert ws.receive_json()["type"]=="capture"
            ws.send_bytes(image())
            assert ws.receive_json()["type"]=="processing"
            result=ws.receive_json()
            assert result["status"]=="completed" and result["snapshot_id"] is None
        assert client.get("/api/parking/status").json()["curbside"]["summary"]["suitable_gaps"]==2
