from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from app.database import SessionLocal
from app.models import CurbsideObservation, ParkingLayout
from app.routers.cameras import require_camera_token

router=APIRouter(prefix="/api/parking/curbside",tags=["curbside"])


@router.get("/image.jpg",dependencies=[Depends(require_camera_token)])
def observation_image(analysis_id: str):
    with SessionLocal() as db:
        version=db.scalar(select(ParkingLayout.version).where(ParkingLayout.id==1))
        image=db.scalar(select(CurbsideObservation.image).where(CurbsideObservation.analysis_id==analysis_id,
                         CurbsideObservation.layout_version==version))
    if image is None:raise HTTPException(404,"Curbside image was replaced; refresh parking status")
    return Response(image,media_type="image/jpeg",headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
