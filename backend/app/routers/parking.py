import asyncio
import logging

from fastapi import APIRouter, File, HTTPException, Path, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import MAX_IMAGE_BYTES, SLOT_COUNT
from app.database import SessionLocal
from app.schemas import CheckResponse, ReleaseRequest, ReleaseResponse
from app.services import telegram
from app.services.release import ReleaseResult, SlotAlreadyFree, release_slot
from app.services.tracker import ScanResult, process_scan
from app.services.vision import VisionError, analyze_image
from app.services.layouts import get_layout
from app.services.curbside import save_observation
from app.services.experiments import start_scan,update_scan

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/parking", tags=["parking"])

# Scans must be processed one at a time so two requests can't open the same session twice.
_scan_lock = asyncio.Lock()
_analysis_lock = asyncio.Lock()


def _process(slots: list[dict], raw: dict) -> ScanResult:
    with SessionLocal() as db:
        return process_scan(db, slots, raw)


@router.post("/check", response_model=CheckResponse)
async def check_parking_slot(image: UploadFile = File(..., description="Photo of the garage")):
    data = await image.read()
    return await process_parking_image(data, image.content_type)


async def process_parking_image(data: bytes, content_type: str | None) -> CheckResponse:
    """Shared HTTP/WebSocket path: analyze, commit tracking, then notify."""
    # Do not queue an older image behind a new automatic or manual scan.
    if _analysis_lock.locked():
        raise HTTPException(409, "An image is already being analyzed; wait for completion")
    async with _analysis_lock:
        return await _analyze_and_commit(data, content_type)


async def _analyze_and_commit(data: bytes, content_type: str | None) -> CheckResponse:
    ctype = content_type or ""
    if ctype and not (ctype.startswith("image/") or ctype == "application/octet-stream"):
        raise HTTPException(400, f"File must be an image, got {content_type}")
    if not data:
        raise HTTPException(400, "Empty image")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Image too large (max 10 MB)")

    layout = await run_in_threadpool(get_layout)
    audit_id = await run_in_threadpool(start_scan,data,layout)
    try:
        slots, raw = await analyze_image(data, content_type)
    except VisionError as exc:
        await run_in_threadpool(update_scan,audit_id,'failed',error='vision_failed',failure_metadata=exc.metadata)
        raise HTTPException(502, str(exc)) from exc
    await run_in_threadpool(update_scan,audit_id,'analyzed',raw_model_output=raw,normalized_slots=slots)

    async with _scan_lock:
        if (await run_in_threadpool(get_layout))["version"] != layout["version"]:
            await run_in_threadpool(update_scan,audit_id,'failed',error='layout_changed')
            raise HTTPException(409, "Parking layout changed during analysis. Analyze a new photo with the updated layout.")
        if layout.get("mode") == "curbside":
            if "curbside" not in raw:
                raise HTTPException(502, "Curbside analysis did not produce a valid observation")
            observation = await run_in_threadpool(save_observation,layout,raw["curbside"],raw,data)
            return CheckResponse(snapshot_id=None,mode="curbside",curbside=observation,
                                 captured_at=observation["captured_at"],slots=[],
                                 events={k:[] for k in ("entered","still_parked","left","blocked","cleared","unreadable")})
        result = await run_in_threadpool(_process, slots, raw)
    event_data={name:getattr(result,name) for name in ('entered','still_parked','left','blocked','cleared','unreadable')}
    await run_in_threadpool(update_scan,audit_id,'committed',snapshot_id=result.snapshot_id,
                           tracker_captured_at=result.captured_at,events=event_data,notification_texts=result.notifications)

    # Sent after the DB commit; a Telegram failure never loses parking data.
    deliveries=await telegram.send_many(result.notifications)
    await run_in_threadpool(update_scan,audit_id,'complete',telegram_delivery_results=deliveries)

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


def _release(slot: int, reason: str | None) -> ReleaseResult:
    with SessionLocal() as db:
        return release_slot(db, slot, reason)


@router.post("/slots/{slot}/release", response_model=ReleaseResponse)
async def release_parking_slot(
    slot: int = Path(..., ge=1, le=32, description="Configured parking space ID"),
    body: ReleaseRequest | None = None,
):
    """Manually make a slot available: ends the car's session (billed now), clears an object
    or an unreadable car, and sends the "car left" + "slot available" Telegram messages."""
    reason = body.reason if body else None
    try:
        # Same lock as scans, so a release never interleaves with a scan being processed.
        async with _scan_lock:
            layout = await run_in_threadpool(get_layout)
            if layout.get("mode") == "curbside":
                raise HTTPException(409, "Curbside surveys have no fixed parking spaces to release")
            if slot not in {s["slot"] for s in layout["slots"]}:
                raise HTTPException(422, "Unknown parking space")
            result = await run_in_threadpool(_release, slot, reason)
    except SlotAlreadyFree as exc:
        raise HTTPException(409, str(exc)) from exc

    await telegram.send_many(result.notifications)

    return ReleaseResponse(
        slot=result.slot,
        released_at=result.released_at,
        reason=result.reason,
        left=result.left,
        cleared_blocker=result.cleared_blocker,
        cleared_unreadable=result.cleared_unreadable,
    )
