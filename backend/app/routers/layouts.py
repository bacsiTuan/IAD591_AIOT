import io
import warnings
from datetime import datetime, timezone
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.config import MAX_IMAGE_BYTES
from app.database import SessionLocal
from app.models import STATUS_ACTIVE, ParkingLayout, ParkingSession
from app.routers.cameras import require_camera_token
from app.routers.parking import _scan_lock
from app.services.layouts import get_layout, metadata, validate_regions

router = APIRouter(prefix="/api/parking/layout", tags=["parking layout"])


class Region(BaseModel):
    slot: int = Field(ge=1, le=32)
    name: str = Field(min_length=1, max_length=32)
    points: list[tuple[float, float]] = Field(min_length=4, max_length=4)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Name must not be blank")
        return value

    @field_validator("points")
    @classmethod
    def bounds(cls, points):
        if any(not 0 <= v <= 1 for point in points for v in point):
            raise ValueError("Points must be between 0 and 1")
        return points


class CurbsideSettings(BaseModel):
    length_m: float | None = Field(default=None, gt=0.1, le=1000, allow_inf_nan=False)
    vehicle_length_m: float = Field(default=4.5, ge=1, le=20, allow_inf_nan=False)
    clearance_m: float = Field(default=0.5, ge=0, le=5, allow_inf_nan=False)
    include_end_gaps: bool = True


class LayoutInput(BaseModel):
    version: str | None = None
    name: str = Field(min_length=1, max_length=100)
    device_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    slots: list[Region] = Field(min_length=1, max_length=32)
    mode: Literal["fixed", "curbside"] = "fixed"
    curbside: CurbsideSettings | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        if not value.strip():
            raise ValueError("Area name must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def regions(self):
        validate_regions(self.slots)
        if self.mode == "curbside" and len(self.slots) != 1:
            raise ValueError("Curbside mode needs one four-corner strip, not individual parking spaces")
        if self.mode == "curbside" and self.curbside is None:
            self.curbside = CurbsideSettings()
        return self


def decode_reference(data):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 20_000_000:
                    raise ValueError("Use a JPEG, PNG or WebP image up to 20 megapixels")
                image = ImageOps.exif_transpose(image)
                image.load()
                output = io.BytesIO()
                image.convert("RGB").save(output, "JPEG", quality=90)
                if output.tell() > MAX_IMAGE_BYTES:
                    raise ValueError("Converted image exceeds 10 MB")
                return output.getvalue(), image.width, image.height
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(422, "Invalid reference image; use JPEG, PNG or WebP up to 20 megapixels") from exc


def save_layout(config, data):
    with SessionLocal() as db:
        row = db.get(ParkingLayout, 1)
        if config.version != (row.version if row else None):
            raise HTTPException(409, "Layout changed in another window. Reload before saving.")
        ids = {s.slot for s in config.slots}
        active_ids = set(db.scalars(select(ParkingSession.slot).where(ParkingSession.status == STATUS_ACTIVE)))
        old_mode = (row.settings or {}).get("mode", "fixed") if row else "fixed"
        if old_mode != config.mode and active_ids:
            raise HTTPException(409, "Release active fixed-space parking sessions before switching parking mode")
        if active_ids - ids:
            raise HTTPException(409, "Cannot remove spaces with active parking sessions. Release those spaces first.")
        if data is not None:
            jpeg, width, height = decode_reference(data)
        elif row:
            jpeg, width, height = row.image, row.image_width, row.image_height
        else:
            raise HTTPException(422, "Select a camera photo or upload a reference image first")
        if row is None:
            row = ParkingLayout(id=1)
            db.add(row)
        row.version, row.name, row.device_id = uuid4().hex, config.name, config.device_id
        row.slots = [s.model_dump() for s in config.slots]
        row.settings = {"mode": config.mode, "curbside": config.curbside.model_dump() if config.curbside else None}
        row.image, row.image_width, row.image_height = jpeg, width, height
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        return metadata(row)


@router.get("")
def layout():
    return get_layout()


@router.put("", dependencies=[Depends(require_camera_token)])
async def update_layout(config: str = Form(...), image: UploadFile | None = File(default=None)):
    if len(config) > 64000:
        raise HTTPException(422, "Layout configuration is too large")
    try:
        settings = LayoutInput.model_validate_json(config)
    except ValidationError as exc:
        raise HTTPException(422, "; ".join(e["msg"] for e in exc.errors())) from exc
    data = await image.read(MAX_IMAGE_BYTES + 1) if image else None
    if data is not None and len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Reference image exceeds 10 MB")
    async with _scan_lock:
        return await run_in_threadpool(save_layout, settings, data)


@router.get("/image.jpg", dependencies=[Depends(require_camera_token)])
def reference_image(version: str):
    with SessionLocal() as db:
        data = db.scalar(select(ParkingLayout.image).where(ParkingLayout.version == version))
    if data is None:
        raise HTTPException(404, "Reference image was replaced. Reload the layout.")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
