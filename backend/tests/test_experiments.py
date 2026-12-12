from datetime import datetime
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.config import get_settings
from app.main import app
from app.models import ExperimentRun,ExperimentScan,Snapshot
from app.routers import parking
from app.services.experiments import start_scan
from app.services.layouts import metadata

HEADERS={'X-Camera-Token':'research-test-only'}
def test_opt_in_and_authorization_keep_images_out_of_public_reads(db,monkeypatch):
    monkeypatch.setattr(get_settings(),'camera_ws_token',HEADERS['X-Camera-Token'])
    assert start_scan(b'original',metadata(None)) is None
    with TestClient(app) as client:
        assert client.get('/api/research/runs').status_code==401
        response=client.post('/api/research/runs',headers=HEADERS,json={'name':'Demo','camera_setup':'Fixed at 45 cm','max_scans':1})
        assert response.status_code==201
        id=response.json()['id']
        assert response.json()['config']['tracker_grace_misses']==0
        assert client.post('/api/research/runs',headers=HEADERS,json={'name':'Second','camera_setup':'Fixed'}).status_code==409
        scan_id=start_scan(b'original',metadata(None))
        assert start_scan(b'do not retain',metadata(None)) is None # quota ends recording
        assert client.get(f'/api/research/scans/{scan_id}/image.jpg').status_code==401
        assert client.get(f'/api/research/scans/{scan_id}/image.jpg',headers=HEADERS).content==b'original'
        scans=client.get(f'/api/research/runs/{id}/scans',headers=HEADERS).json()
        assert len(scans)==1 and 'image' not in scans[0]
        assert client.post(f'/api/research/runs/{id}/stop',headers=HEADERS).status_code==200

def test_real_http_pipeline_records_original_image_tokens_events_and_delivery_results(db,monkeypatch):
    monkeypatch.setattr(get_settings(),'camera_ws_token',HEADERS['X-Camera-Token'])
    async def analyze(data,content_type):
        return [{'slot':1,'occupied':True,'plate':'30A66666','confidence':.9,'blocker':None}],{'cars':[],
            '_inference':{'requested_model':'fixture','usage':{'prompt_tokens':100,'completion_tokens':20},'api_latency_seconds':.25}}
    async def notify(messages):return [True for _ in messages]
    monkeypatch.setattr(parking,'analyze_image',analyze);monkeypatch.setattr(parking.telegram,'send_many',notify)
    with TestClient(app) as client:
        id=client.post('/api/research/runs',headers=HEADERS,json={'name':'Pipeline','camera_setup':'Fixed fixture'}).json()['id']
        photo=b'\xff\xd8original-unmodified'
        response=client.post('/api/parking/check',files={'image':('photo.jpg',photo,'image/jpeg')})
        assert response.status_code==200
        row=client.get(f'/api/research/runs/{id}/scans',headers=HEADERS).json()[0]
        assert row['status']=='complete'
        assert row['details']['events']['entered'][0]['plate']=='30A66666'
        assert row['details']['telegram_delivery_results']==[True]
        assert row['details']['raw_model_output']['_inference']['usage']['prompt_tokens']==100
        assert client.get(f'/api/research/scans/{row["id"]}/image.jpg',headers=HEADERS).content==photo

def test_failed_vision_is_recorded_without_creating_parking_sessions(db,monkeypatch):
    from app.services.vision import VisionError
    monkeypatch.setattr(get_settings(),'camera_ws_token',HEADERS['X-Camera-Token'])
    async def fail(*args):raise VisionError('fixture failure')
    monkeypatch.setattr(parking,'analyze_image',fail)
    with TestClient(app) as client:
        id=client.post('/api/research/runs',headers=HEADERS,json={'name':'Failure','camera_setup':'Fixed fixture'}).json()['id']
        assert client.post('/api/parking/check',files={'image':('photo.jpg',b'\xff\xd8original','image/jpeg')}).status_code==502
        row=client.get(f'/api/research/runs/{id}/scans',headers=HEADERS).json()[0]
        assert row['status']=='failed' and row['details']['error']=='vision_failed'
    assert db.scalars(select(Snapshot)).all()==[]
