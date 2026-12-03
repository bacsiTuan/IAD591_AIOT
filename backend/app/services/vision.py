"""Reads the garage photo with OpenAI vision and returns normalized slot data."""

import base64
import json
import logging
import re

from openai import AsyncOpenAI, Timeout

from app.config import SLOT_COUNT, get_settings
from app.prompts import RESPONSE_SCHEMA, SYSTEM_PROMPT, USER_PROMPT

log = logging.getLogger(__name__)


class VisionError(Exception):
    pass


_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    settings = get_settings()
    if not settings.openai_api_key:
        raise VisionError("OPENAI_API_KEY is not set in .env")
    if _client is None:
        _client = AsyncOpenAI(
            api_key=settings.openai_api_key,
            timeout=Timeout(60.0, connect=20.0),
            max_retries=2,
        )
    return _client


def normalize_plate(plate: str | None) -> str | None:
    if not plate:
        return None
    cleaned = re.sub(r"\s+", "", plate).upper()
    cleaned = re.sub(r"[^A-Z0-9\-.]", "", cleaned)
    return cleaned or None


def slot_from_x(x_center: float) -> int:
    """Slot from the car's horizontal position across the floor (0 = left wall, 1 = right wall)."""
    x = min(max(x_center, 0.0), 0.9999)
    return int(x * SLOT_COUNT) + 1


def _to_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_slots(raw: dict) -> list[dict]:
    """Turns the model's `cars` list into exactly SLOT_COUNT slot entries (1..N).

    - slot comes from the model's line-based `slot`; `x_center` is the fallback and the
      cross-check (a disagreement is logged).
    - two cars claiming the same slot: the less confident one moves to its x_center slot
      if that slot is free, otherwise it is dropped (logged).
    - the same plate never appears in two slots (keeps the higher-confidence one).
    - `blocker` describes non-car objects (chair, motorbike, ...) standing in the slot.
    """
    by_slot: dict[int, dict] = {
        n: {"slot": n, "occupied": False, "plate": None, "confidence": 0.0, "blocker": None}
        for n in range(1, SLOT_COUNT + 1)
    }

    cars = []
    for item in raw.get("cars", []) or []:
        x = _to_float(item.get("x_center"))
        x_slot = slot_from_x(x) if x is not None else None
        slot = _to_int(item.get("slot"))
        if slot not in by_slot:
            slot = x_slot
        if slot is None:
            continue
        if x_slot is not None and x_slot != slot:
            log.warning(
                "Slot mismatch for %s: model said slot %s, x_center %.2f suggests slot %s",
                item.get("plate") or item.get("description"), slot, x, x_slot,
            )
        cars.append(
            {
                "slot": slot,
                "x_slot": x_slot,
                "plate": normalize_plate(item.get("plate")),
                "confidence": _to_float(item.get("confidence")) or 0.0,
            }
        )

    taken: set[int] = set()
    for car in sorted(cars, key=lambda c: c["confidence"], reverse=True):
        target = car["slot"]
        if target in taken:
            alt = car["x_slot"]
            if alt is not None and alt not in taken:
                target = alt
            else:
                log.warning("Two cars reported in slot %s; dropping %s", target, car["plate"])
                continue
        taken.add(target)
        by_slot[target].update(
            occupied=True, plate=car["plate"], confidence=car["confidence"]
        )

    blockers: dict[int, list[str]] = {}
    for item in raw.get("obstacles", []) or []:
        x = _to_float(item.get("x_center"))
        slot = _to_int(item.get("slot"))
        if slot not in by_slot:
            slot = slot_from_x(x) if x is not None else None
        if slot is None:
            continue
        desc = (item.get("description") or "").strip() or "unknown object"
        blockers.setdefault(slot, []).append(desc)
    for n, descs in blockers.items():
        by_slot[n]["blocker"] = ", ".join(descs)

    best_for_plate: dict[str, int] = {}
    for n, s in by_slot.items():
        p = s["plate"]
        if not p:
            continue
        other = best_for_plate.get(p)
        if other is None or s["confidence"] > by_slot[other]["confidence"]:
            if other is not None:
                by_slot[other]["plate"] = None
            best_for_plate[p] = n
        else:
            s["plate"] = None
    return [by_slot[n] for n in range(1, SLOT_COUNT + 1)]


async def analyze_image(image_bytes: bytes, content_type: str | None) -> tuple[list[dict], dict]:
    """Returns (normalized_slots, raw_model_output)."""
    client = _get_client()
    mime = content_type if content_type and content_type.startswith("image/") else "image/jpeg"
    data_url = f"data:{mime};base64,{base64.b64encode(image_bytes).decode()}"

    try:
        resp = await client.chat.completions.create(
            model=get_settings().openai_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": USER_PROMPT},
                        {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
                    ],
                },
            ],
            response_format={"type": "json_schema", "json_schema": RESPONSE_SCHEMA},
        )
    except Exception as exc:  # network / auth / rate limit
        log.exception("OpenAI request failed")
        raise VisionError(f"OpenAI request failed: {exc}") from exc

    message = resp.choices[0].message
    if getattr(message, "refusal", None):
        raise VisionError(f"OpenAI refused: {message.refusal}")
    try:
        raw = json.loads(message.content or "")
    except json.JSONDecodeError as exc:
        raise VisionError("OpenAI returned invalid JSON") from exc

    return normalize_slots(raw), raw
