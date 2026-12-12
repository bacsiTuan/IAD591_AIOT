"""Opt-in durable scan evidence. Recording is OFF until a run is explicitly started."""
import hashlib,subprocess
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func,select
from sqlalchemy.orm import defer
from app.config import get_settings
from app.database import SessionLocal
from app.models import CameraControl,ExperimentRun,ExperimentScan

def now():return datetime.now(timezone.utc).replace(tzinfo=None,microsecond=0)
def source_manifest():
    root=Path(__file__).resolve().parents[1]
    sources={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in ['services/tracker.py','services/vision.py','services/billing.py','prompts.py']}
    try:commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True,stderr=subprocess.DEVNULL,timeout=2).strip()
    except (OSError,subprocess.SubprocessError):commit=None
    return {'git_commit':commit,'source_sha256':sources}

def run_out(db,row):
    return {'id':row.id,'name':row.name,'active':row.active,'started_at':row.started_at.isoformat()+'Z',
            'ended_at':row.ended_at.isoformat()+'Z' if row.ended_at else None,'config':row.config,
            'scan_count':db.scalar(select(func.count()).select_from(ExperimentScan).where(ExperimentScan.run_id==row.id))}

def start_scan(image,layout):
    with SessionLocal() as db:
        run=db.scalars(select(ExperimentRun).where(ExperimentRun.active.is_(True)).with_for_update()).first()
        if run is None:return None
        count=db.scalar(select(func.count()).select_from(ExperimentScan).where(ExperimentScan.run_id==run.id))
        if count>=run.config['max_scans']:
            run.active=False;run.ended_at=now();db.commit();return None
        id=uuid4().hex
        db.add(ExperimentScan(id=id,run_id=run.id,started_at=now(),status='started',image=image,
               details={'original_jpeg_sha256':hashlib.sha256(image).hexdigest(),'layout':layout,
                        'tracker_grace_misses':get_settings().tracker_grace_misses,
                        'configuration_matches_run':layout==run.config['layout'] and
                           get_settings().tracker_grace_misses==run.config['tracker_grace_misses'] and
                           get_settings().openai_model==run.config['openai_model']}))
        if count+1>=run.config['max_scans']:
            run.active=False;run.ended_at=now()
        db.commit();return id

def update_scan(id,status,**details):
    if id is None:return
    with SessionLocal() as db:
        row=db.get(ExperimentScan,id)
        row.status=status;row.details={**row.details,**jsonable_encoder(details)};db.commit()
