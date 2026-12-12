"""Authenticated research recording controls and per-scan exports."""
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter,Depends,HTTPException,Query,Response
from pydantic import BaseModel,Field
from sqlalchemy import select
from sqlalchemy.orm import Session,defer
from app.config import get_settings
from app.database import get_db
from app.models import CameraControl,ExperimentRun,ExperimentScan
from app.routers.cameras import require_camera_token
from app.services.experiments import now,run_out,source_manifest
from app.services.layouts import get_layout

router=APIRouter(prefix='/api/research',tags=['research'],dependencies=[Depends(require_camera_token)])
class RunRequest(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    phase:Literal['development','test']='development'
    camera_setup:str=Field(min_length=3,max_length=2000)
    max_scans:int=Field(default=500,ge=1,le=2000)

@router.get('/runs')
def runs(db:Session=Depends(get_db)):
    return [run_out(db,r) for r in db.scalars(select(ExperimentRun).order_by(ExperimentRun.started_at.desc()).limit(30))]

@router.post('/runs',status_code=201)
def start(body:RunRequest,db:Session=Depends(get_db)):
    if db.scalars(select(ExperimentRun).where(ExperimentRun.active.is_(True))).first():raise HTTPException(409,'A recording is already active')
    layout=get_layout()
    if layout.get('mode')!='fixed':raise HTTPException(409,'This protocol requires fixed parking spaces')
    control=db.get(CameraControl,layout['device_id'])
    config={**body.model_dump(),**source_manifest(),'layout':layout,'openai_model':get_settings().openai_model,
            'tracker_grace_misses':get_settings().tracker_grace_misses,'k_definition':'Tolerate K misses, close on K+1',
            'exit_estimator':'last_seen_at' if get_settings().tracker_grace_misses else 'legacy_confirmation',
            'device_settings':control.settings if control else None,'clock':'UTC; UI Asia/Ho_Chi_Minh'}
    row=ExperimentRun(id=uuid4().hex,name=body.name,active=True,started_at=now(),config=config)
    db.add(row);db.commit();return run_out(db,row)

@router.post('/runs/{id}/stop')
def stop(id:str,db:Session=Depends(get_db)):
    row=db.get(ExperimentRun,id)
    if row is None:raise HTTPException(404,'Recording not found')
    if row.active:row.active=False;row.ended_at=now();db.commit()
    return run_out(db,row)

@router.get('/runs/{id}/scans')
def scans(id:str,limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0),db:Session=Depends(get_db)):
    if db.get(ExperimentRun,id) is None:raise HTTPException(404,'Recording not found')
    rows=db.scalars(select(ExperimentScan).options(defer(ExperimentScan.image)).where(ExperimentScan.run_id==id)
                    .order_by(ExperimentScan.started_at,ExperimentScan.id).offset(offset).limit(limit))
    return [{'id':r.id,'run_id':r.run_id,'started_at':r.started_at.isoformat()+'Z','status':r.status,'details':r.details} for r in rows]

@router.get('/scans/{id}/image.jpg')
def image(id:str,db:Session=Depends(get_db)):
    row=db.get(ExperimentScan,id)
    if row is None:raise HTTPException(404,'Scan not found')
    return Response(row.image,media_type='image/jpeg',headers={'Cache-Control':'no-store'})
