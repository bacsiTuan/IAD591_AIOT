"""Rectify one planar curb strip, merge occupied intervals and find observed gaps."""
import math
import io
from PIL import Image, ImageOps
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import defer
from app.database import SessionLocal
from app.models import CurbsideObservation
from app.config import MAX_IMAGE_BYTES
from app.services.layouts import cross


class Footprint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    footprint: list[tuple[float, float]] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def polygon(self):
        p = self.footprint
        if any(not math.isfinite(v) or not 0 <= v <= 1 for point in p for v in point):
            raise ValueError("Ground footprints need finite full-image coordinates in [0,1]")
        signs = [cross(p[i], p[(i+1)%4], p[(i+2)%4]) for i in range(4)]
        if not (all(v > 1e-10 for v in signs) or all(v < -1e-10 for v in signs)):
            raise ValueError("Ground footprint must be convex with four ordered corners")
        return self


class Detection(Footprint):
    description: str = Field(max_length=200)
    plate: str | None = Field(max_length=32)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    visibility: Literal["clear", "partial"]


class UncertainRegion(Footprint):
    reason: str = Field(max_length=200)


class Detections(BaseModel):
    model_config = ConfigDict(extra="forbid")
    coverage: Literal["complete", "partial", "unusable"]
    cars: list[Detection] = Field(max_length=100)
    obstacles: list[Detection] = Field(max_length=100)
    uncertain_regions: list[UncertainRegion] = Field(max_length=100)
    notes: str = Field(max_length=2000)


def homography(source, target):
    """8x8 Gaussian solve: normalized image plane to normalized ground rectangle."""
    rows=[]
    for (x,y),(u,v) in zip(source,target):
        rows += [[x,y,1,0,0,0,-u*x,-u*y,u], [0,0,0,x,y,1,-v*x,-v*y,v]]
    for col in range(8):
        pivot=max(range(col,8),key=lambda r:abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError("Curbside calibration is degenerate")
        rows[col],rows[pivot]=rows[pivot],rows[col]
        divisor=rows[col][col]
        rows[col]=[v/divisor for v in rows[col]]
        for r in range(8):
            if r != col:
                factor=rows[r][col]
                rows[r]=[a-factor*b for a,b in zip(rows[r],rows[col])]
    return [rows[i][-1] for i in range(8)] + [1.0]


def project(matrix, point):
    x,y=point;d=matrix[6]*x+matrix[7]*y+matrix[8]
    if abs(d)<1e-12:
        raise ValueError("Point projects to the horizon")
    result=((matrix[0]*x+matrix[1]*y+matrix[2])/d,(matrix[3]*x+matrix[4]*y+matrix[5])/d)
    if not all(math.isfinite(v) for v in result):
        raise ValueError("Invalid projected point")
    return result


RECT=[(0,0),(1,0),(1,1),(0,1)]


def clip_rectangle(points):
    out=list(points)
    for axis,bound,sign in [(0,0,1),(0,1,-1),(1,0,1),(1,1,-1)]:
        before,out=out,[]
        if not before:break
        for a,b in zip(before,before[1:]+before[:1]):
            ina, inb=sign*(a[axis]-bound)>=0,sign*(b[axis]-bound)>=0
            if ina:out.append(a)
            if ina != inb:
                t=(bound-a[axis])/(b[axis]-a[axis])
                out.append(tuple(a[i]+t*(b[i]-a[i]) for i in range(2)))
    return out


def merge_intervals(intervals):
    merged=[]
    for start,end in sorted(intervals):
        if end-start <= 1e-7:continue
        if merged and start <= merged[-1][1]+1e-7:merged[-1][1]=max(merged[-1][1],end)
        else:merged.append([start,end])
    return merged


def evaluate(raw, layout):
    detections=Detections.model_validate(raw)
    lane=layout["slots"][0]["points"]
    to_ground=homography(lane,RECT);to_image=homography(RECT,lane)
    options=layout.get("curbside") or {}
    length=options.get("length_m")
    required=options.get("vehicle_length_m",4.5)+2*options.get("clearance_m",.5)
    occupied=[];vehicles=[];obstacles=[];unknown=[]

    def interval(footprint):
        ground=clip_rectangle([project(to_ground,p) for p in footprint])
        if len(ground)<3:return None
        area=abs(sum(ground[i][0]*ground[(i+1)%len(ground)][1]-ground[(i+1)%len(ground)][0]*ground[i][1] for i in range(len(ground))))/2
        if area < 1e-7:return None
        return max(0,min(p[1] for p in ground)),min(1,max(p[1] for p in ground))

    def segment(start,end):
        points=[(0,start),(1,start),(1,end),(0,end)]
        return {"start":start,"end":end,"fraction":end-start,
                "length_m":round((end-start)*length,3) if length is not None else None,
                "image_points":[project(to_image,p) for p in points],"ground_points":points}

    for kind,items,target in [("vehicle",detections.cars,vehicles),("obstacle",detections.obstacles,obstacles)]:
        for item in items:
            bounds=interval(item.footprint)
            if bounds is None:continue
            start,end=bounds;occupied.append([start,end])
            target.append({**segment(start,end),"id":f"{kind}-{len(target)+1}","description":item.description,
                           "plate":item.plate if kind=="vehicle" else None,"confidence":item.confidence,"visibility":item.visibility,
                           "footprint":item.footprint,"ground_footprint":clip_rectangle([project(to_ground,p) for p in item.footprint])})
            if item.visibility=="partial" or item.confidence<.6:
                # Hidden front/rear extents are unbounded; do not claim free space behind them.
                unknown.append({**segment(0,1),"reason":"A partial or uncertain object prevents reliable gap boundaries"})
    for item in detections.uncertain_regions:
        bounds=interval(item.footprint)
        if bounds:unknown.append({**segment(*bounds),"reason":item.reason})
    if detections.coverage=="unusable" or (detections.coverage=="partial" and not unknown):
        unknown.append({**segment(0,1),"reason":"The visible image does not establish complete curb coverage"})
    blocked=merge_intervals(occupied+[[r["start"],r["end"]] for r in unknown])
    candidates=[];cursor=0
    for start,end in blocked:
        if start-cursor>1e-5:candidates.append((cursor,start))
        cursor=max(cursor,end)
    if 1-cursor>1e-5:candidates.append((cursor,1))
    gaps=[]
    for start,end in candidates:
        edge=start<1e-6 or end>1-1e-6
        if edge and not options.get("include_end_gaps",True):continue
        measured=(end-start)*length if length is not None else None
        capacity=max(0,int((measured+1e-8)//required)) if measured is not None else None
        gaps.append({**segment(start,end),"id":f"gap-{len(gaps)+1}","at_boundary":edge,
                     "suitable":measured+1e-8>=required if measured is not None else None,"estimated_capacity":capacity})
    return {"estimated":True,"calibrated":length is not None,"coverage":detections.coverage,
            "lane_points":lane,"length_m":length,"required_length_m":required if length is not None else None,
            "vehicles":vehicles,"obstacles":obstacles,"unknown_regions":unknown,"gaps":gaps,"notes":detections.notes,
            "summary":{"vehicles":len(vehicles),"observed_gaps":len(gaps),"suitable_gaps":sum(g["suitable"] is True for g in gaps) if length is not None else None,
                       "estimated_capacity":sum(g["estimated_capacity"] or 0 for g in gaps) if length is not None else None,
                       "uncertain_regions":len(unknown)}}


def save_observation(layout, result, raw, image):
    with Image.open(io.BytesIO(image)) as opened:
        normalized=ImageOps.exif_transpose(opened).convert("RGB")
        output=io.BytesIO();normalized.save(output,"JPEG",quality=90);image=output.getvalue()
        if len(image)>MAX_IMAGE_BYTES:
            output=io.BytesIO();normalized.save(output,"JPEG",quality=70);image=output.getvalue()
        if len(image)>MAX_IMAGE_BYTES:
            from fastapi import HTTPException
            raise HTTPException(413,"Converted curbside image exceeds the 10 MB storage limit")
    now=datetime.now(timezone.utc).replace(tzinfo=None,microsecond=0);analysis_id=uuid4().hex
    with SessionLocal() as db:
        row=db.get(CurbsideObservation,1)
        if row is None:row=CurbsideObservation(id=1);db.add(row)
        row.analysis_id=analysis_id;row.layout_version=layout["version"];row.captured_at=now
        row.result=result;row.raw=raw;row.image=image;db.commit()
    return {**result,"analysis_id":analysis_id,"captured_at":now.replace(tzinfo=timezone.utc).isoformat()}


def latest_observation(db, layout):
    row=db.scalars(select(CurbsideObservation).where(CurbsideObservation.layout_version==layout["version"]).options(defer(CurbsideObservation.image),defer(CurbsideObservation.raw))).first()
    return {**row.result,"analysis_id":row.analysis_id,"captured_at":row.captured_at.replace(tzinfo=timezone.utc).isoformat()} if row else None
