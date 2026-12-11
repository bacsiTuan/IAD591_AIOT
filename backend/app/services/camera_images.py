"""Store one latest photo per camera, without modifying parking data."""

from datetime import datetime, timezone

from sqlalchemy import select, update

from app.database import SessionLocal
from app.models import CameraImage


def save_latest(device_id: str, request_id: str, jpeg: bytes, source: str) -> dict:
    received_at = datetime.now(timezone.utc).replace(tzinfo=None)
    values = dict(request_id=request_id, received_at=received_at, image_bytes=len(jpeg),
                  source=source, jpeg=jpeg)
    with SessionLocal() as db:
        changed = db.execute(update(CameraImage).where(CameraImage.device_id == device_id).values(**values))
        if not changed.rowcount:
            db.add(CameraImage(device_id=device_id, **values))
        db.commit()
    return {"request_id": request_id, "received_at": received_at.replace(tzinfo=timezone.utc).isoformat(),
            "image_bytes": len(jpeg), "source": source}


def latest_metadata(device_id: str) -> dict | None:
    # Poll metadata without fetching the potentially large image blob.
    with SessionLocal() as db:
        row = db.execute(select(CameraImage.request_id, CameraImage.received_at,
                                CameraImage.image_bytes, CameraImage.source)
                         .where(CameraImage.device_id == device_id)).mappings().one_or_none()
        if row is None:
            return None
        return {**row, "received_at": row["received_at"].replace(tzinfo=timezone.utc).isoformat()}


def latest_jpeg(device_id: str, request_id: str) -> bytes | None:
    with SessionLocal() as db:
        return db.scalar(select(CameraImage.jpeg).where(
            CameraImage.device_id == device_id, CameraImage.request_id == request_id
        ))
