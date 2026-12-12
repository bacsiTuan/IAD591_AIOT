import io
import json
from types import SimpleNamespace
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from app.main import app
from app.config import get_settings
from app.database import SessionLocal
from app.models import ParkingLayout, ParkingSession, Snapshot
from app.services import vision
from app.routers import parking
from app.services.layouts import get_layout

HEADERS = {"X-Camera-Token": "layout-test-key"}


def jpeg():
    output = io.BytesIO()
    Image.new("RGB", (800,600), "#183649").save(output, "JPEG")
    return output.getvalue()


def config(count=6, vertical=True):
    slots = []
    for i in range(count):
        a,b = i/count, (i+1)/count
        points = [[.1,a+.01],[.8,a+.01],[.8,b-.01],[.1,b-.01]] if vertical else [[a+.01,.1],[b-.01,.1],[b-.01,.8],[a+.01,.8]]
        slots.append({"slot": i+1,"name":f"A{i+1}","points":points})
    return {"version":None,"name":"Curbside area","device_id":"garage-1","slots":slots}


def save(client, value, image=True, headers=HEADERS):
    return client.put("/api/parking/layout", headers=headers, data={"config":json.dumps(value)},
                      files={"image":("area.jpg",jpeg(),"image/jpeg")} if image else None)


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "camera_ws_token", "layout-test-key")


def test_save_reload_reference_and_optimistic_lock(db):
    with TestClient(app) as client:
        assert client.get("/api/parking/layout").json()["configured"] is False
        assert save(client,config(),headers={}).status_code == 401
        response=save(client,config())
        assert response.status_code == 200, response.text
        result=response.json()
        assert len(result["slots"]) == 6 and result["image_width"] == 800
        assert save(client,config()).status_code == 409
        assert client.get("/api/parking/layout/image.jpg",params={"version":result["version"]}).status_code == 401
        assert client.get("/api/parking/layout/image.jpg",params={"version":result["version"]},headers=HEADERS).content.startswith(b"\xff\xd8")
        value=config(); value["version"]=result["version"]; value["name"]="Renamed"
        newer=save(client,value,image=False).json()
        assert newer["version"] != result["version"]
        assert client.get("/api/parking/layout/image.jpg",params={"version":result["version"]},headers=HEADERS).status_code == 404
    with TestClient(app) as restarted:
        assert restarted.get("/api/parking/layout").json()["name"] == "Renamed"
        status=restarted.get("/api/parking/status").json()
        assert len(status["slots"]) == 6 and status["free_count"] == 6
        assert status["slots"][5]["name"] == "A6"


@pytest.mark.parametrize("invalid", ["overlap","crossing","outside","duplicate_id","duplicate_name","tiny","nan"])
def test_invalid_polygons_are_rejected_without_changing_layout(db,invalid):
    value=config(2)
    if invalid == "overlap": value["slots"][1]["points"]=value["slots"][0]["points"]
    if invalid == "crossing": value["slots"][0]["points"][1],value["slots"][0]["points"][2]=value["slots"][0]["points"][2],value["slots"][0]["points"][1]
    if invalid == "outside": value["slots"][0]["points"][0][0]=-0.1
    if invalid == "duplicate_id": value["slots"][1]["slot"]=1
    if invalid == "duplicate_name": value["slots"][1]["name"]="a1"
    if invalid == "tiny": value["slots"][0]["points"]=[[0,0],[.001,0],[.001,.001],[0,.001]]
    if invalid == "nan": value["slots"][0]["points"][0][0]=float("nan")
    with TestClient(app) as client:
        assert save(client,value).status_code == 422
        assert client.get("/api/parking/layout").json()["version"] is None


@pytest.mark.parametrize("vertical", [True,False])
def test_regions_assign_by_two_coordinates_ignore_wrong_model_slot_and_outside(vertical):
    regions=config(6,vertical)["slots"]
    def item(index,plate):
        p=regions[index]["points"]
        return {"slot":1,"x_center":sum(x for x,y in p)/4,"y_center":sum(y for x,y in p)/4,"plate":plate,"confidence":.9}
    raw={"cars":[item(5,"30a-66666"),item(1,"30a-22222"),{"slot":3,"x_center":.99,"y_center":.99,"plate":"OUTSIDE","confidence":1}],
         "obstacles":[{**item(3,None),"description":"Box"}]}
    result=vision.normalize_slots(raw,regions)
    assert result[5]["plate"] == "30A-66666" and result[1]["plate"] == "30A-22222"
    assert result[0]["occupied"] is False and result[3]["blocker"] == "Box"
    assert all(s["plate"] != "OUTSIDE" for s in result)


def test_configured_postman_analysis_dynamic_status_release_and_active_removal(db,monkeypatch):
    calls=[]
    async def create(**kwargs):
        calls.append(kwargs)
        raw={"cars":[{"slot":1,"x_center":.4,"y_center":.92,"plate":"30A-66666","confidence":.95}],"obstacles":[],"notes":"","layout":"vertical"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(raw),refusal=None),finish_reason="stop")],usage=None,model="fixture",id="fixture",model_dump=lambda **kw:{"output":raw})
    monkeypatch.setattr(vision,"_get_client",lambda:SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    async def notify(messages): pass
    monkeypatch.setattr(parking.telegram,"send_many",notify)
    with TestClient(app) as client:
        saved=save(client,config()).json()
        response=client.post("/api/parking/check", files={"image":("photo.jpg",jpeg(),"image/jpeg")})
        assert response.status_code == 200,response.text
        assert response.json()["events"]["entered"][0]["slot"] == 6
        assert len(calls[0]["messages"][1]["content"]) == 3  # original + annotated image
        assert "y_center" in calls[0]["response_format"]["json_schema"]["schema"]["properties"]["cars"]["items"]["required"]
        status=client.get("/api/parking/status").json()
        assert status["occupied_count"] == 1 and status["slots"][5]["plate"] == "30A-66666"
        changed=config(5); changed["version"]=saved["version"]
        assert save(client,changed,image=False).status_code == 409
        assert client.post("/api/parking/slots/7/release").status_code == 422
        assert client.post("/api/parking/slots/6/release").status_code == 200
        assert len(client.get("/api/parking/status").json()["slots"]) == 6
        assert save(client,changed,image=False).status_code == 200


def test_layout_change_during_analysis_cannot_commit_old_regions(db,monkeypatch):
    async def analyze(data,ctype):
        with SessionLocal() as session:
            row=session.get(ParkingLayout,1); row.version="changed"; session.commit()
        return vision.normalize_slots({"cars":[]}),{}
    monkeypatch.setattr(parking,"analyze_image",analyze)
    with TestClient(app) as client:
        save(client,config())
        assert client.post("/api/parking/check",files={"image":("test.jpg",jpeg(),"image/jpeg")}).status_code == 409
    assert db.scalar(select(func.count()).select_from(Snapshot)) == 0


def test_aspect_ratio_change_rejected_before_ai_call(db):
    with TestClient(app) as client:
        save(client,config())
        output=io.BytesIO(); Image.new("RGB",(600,800)).save(output,"JPEG")
        with pytest.raises(vision.VisionError,match="aspect ratio"):
            vision.region_request(output.getvalue(),get_layout())


def test_invalid_reference_and_missing_reference(db):
    with TestClient(app) as client:
        assert save(client,config(),image=False).status_code == 422
        response=client.put("/api/parking/layout",headers=HEADERS,data={"config":json.dumps(config())},files={"image":("bad.jpg",b"not a photo","image/jpeg")})
        assert response.status_code == 422
