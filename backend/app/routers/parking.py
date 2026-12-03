import asyncio
import logging

from fastapi import APIRouter, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import MAX_IMAGE_BYTES
from app.database import SessionLocal
from app.schemas import CheckResponse
from app.services import telegram
from app.services.tracker import ScanResult, process_scan
from app.services.vision import VisionError, analyze_image

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/parking", tags=["parking"])

# Scans must be processed one at a time so two requests can't open the same session twice.
_scan_lock = asyncio.Lock()


def _process(slots: list[dict], raw: dict) -> ScanResult:
    with SessionLocal() as db:
        return process_scan(db, slots, raw)


@router.post("/check", response_model=CheckResponse)
async def check_parking_slot(image: UploadFile = File(..., description="Photo of the garage")):
    ctype = image.content_type or ""
    if ctype and not (ctype.startswith("image/") or ctype == "application/octet-stream"):
        raise HTTPException(400, f"File must be an image, got {image.content_type}")
    data = await image.read()
    if not data:
        raise HTTPException(400, "Empty image")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Image too large (max 10 MB)")

    try:
        slots, raw = await analyze_image(data, image.content_type)
    except VisionError as exc:
        raise HTTPException(502, str(exc)) from exc

    async with _scan_lock:
        result = await run_in_threadpool(_process, slots, raw)

    # Sent after the DB commit; a Telegram failure never loses parking data.
    await telegram.send_many(result.notifications)

    return CheckResponse(
        snapshot_id=result.snapshot_id,
        captured_at=result.captured_at,
        slots=result.slots,
        events={
            "entered": result.entered,
            "still_parked": result.still_parked,
            "left": result.left,
            "blocked": result.blocked,
            "cleared": result.cleared,
            "unreadable": result.unreadable,
        },
    )
