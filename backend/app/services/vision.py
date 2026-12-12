"""Reads the garage photo with OpenAI vision and returns normalized slot data."""

import base64
import json
import logging
import re
import io
import hashlib
import time
from copy import deepcopy
from PIL import Image, ImageDraw, ImageOps
from starlette.concurrency import run_in_threadpool

from openai import AsyncOpenAI, Timeout

from app.config import SLOT_COUNT, get_settings
from app.prompts import PLATE_RULES, RESPONSE_SCHEMA, SYSTEM_PROMPT, USER_PROMPT
from app.services.layouts import contains, get_layout
from app.services.curbside import Detections, evaluate as evaluate_curbside

log = logging.getLogger(__name__)


class VisionError(Exception):
    def __init__(self,message,metadata=None):
        super().__init__(message)
        self.metadata=metadata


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


def normalize_slots(raw: dict, regions: list[dict] | None = None, diagnostics=None) -> list[dict]:
    """Turns the model's `cars` list into exactly SLOT_COUNT slot entries (1..N).

    - slot comes from the model's line-based `slot`; `x_center` is the fallback and the
      cross-check (a disagreement is logged).
    - two cars claiming the same slot: the less confident one moves to its x_center slot
      if that slot is free, otherwise it is dropped (logged).
    - the same plate never appears in two slots (keeps the higher-confidence one).
    - `blocker` describes non-car objects (chair, motorbike, ...) standing in the slot.
    """
    if regions is not None:
        return normalize_regions(raw, regions, diagnostics)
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
            if diagnostics is not None:diagnostics.append({'rule':'coordinate_fallback','plate':item.get('plate'),'to_slot':slot})
        if slot is None:
            continue
        if x_slot is not None and x_slot != slot:
            if diagnostics is not None:diagnostics.append({'rule':'coordinate_disagreement_logged_only','slot':slot,'x_slot':x_slot})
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
                if diagnostics is not None:diagnostics.append({'rule':'collision_move','from_slot':target,'to_slot':alt,'plate':car['plate']})
                target = alt
            else:
                if diagnostics is not None:diagnostics.append({'rule':'collision_drop','slot':target,'plate':car['plate']})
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
                if diagnostics is not None:diagnostics.append({'rule':'duplicate_plate_removed','slot':other,'plate':p})
                by_slot[other]["plate"] = None
            best_for_plate[p] = n
        else:
            if diagnostics is not None:diagnostics.append({'rule':'duplicate_plate_removed','slot':n,'plate':p})
            s["plate"] = None
    return [by_slot[n] for n in range(1, SLOT_COUNT + 1)]


def normalize_regions(raw, regions, diagnostics=None):
    """Assign detections by both full-image coordinates, never left-to-right order."""
    by_slot = {r["slot"]: {"slot": r["slot"], "occupied": False, "plate": None,
                            "confidence": 0.0, "blocker": None} for r in regions}
    def region_for(item):
        x, y = _to_float(item.get("x_center")), _to_float(item.get("y_center"))
        if x is None or y is None or not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        matches = [r["slot"] for r in regions if contains(r["points"], x, y)]
        # A point exactly on a shared boundary is ambiguous: do not invent a slot.
        return matches[0] if len(matches) == 1 else None
    seen_plates = set()
    for item in sorted(raw.get("cars", []) or [], key=lambda c: _to_float(c.get("confidence")) or 0, reverse=True):
        slot = region_for(item)
        if slot is None or by_slot[slot]["occupied"]:
            if diagnostics is not None:diagnostics.append({'rule':'region_detection_drop','reported_slot':item.get('slot'),'assigned_slot':slot})
            continue
        if diagnostics is not None:diagnostics.append({'rule':'region_assignment','reported_slot':item.get('slot'),'assigned_slot':slot})
        plate = normalize_plate(item.get("plate"))
        if plate in seen_plates:
            if diagnostics is not None:diagnostics.append({'rule':'duplicate_plate_removed','slot':slot,'plate':plate})
            plate = None
        if plate:
            seen_plates.add(plate)
        by_slot[slot].update(occupied=True, plate=plate,
                             confidence=max(0.0, min(1.0, _to_float(item.get("confidence")) or 0)))
    for item in raw.get("obstacles", []) or []:
        slot = region_for(item)
        if slot is not None:
            description = (item.get("description") or "unknown object").strip()[:200]
            previous = by_slot[slot]["blocker"]
            by_slot[slot]["blocker"] = f"{previous}, {description}"[:200] if previous else description
    return list(by_slot.values())


def region_request(image_bytes, layout):
    try:
        with Image.open(io.BytesIO(image_bytes)) as opened:
            if opened.width * opened.height > 20_000_000:
                raise ValueError("Image exceeds 20 megapixels")
            image = ImageOps.exif_transpose(opened).convert("RGB")
    except Exception as exc:
        raise VisionError("Cannot decode the parking photo (maximum 20 megapixels)") from exc
    expected = layout["image_width"] / layout["image_height"]
    if abs((image.width / image.height) / expected - 1) > 0.03:
        raise VisionError("Photo aspect ratio differs from the calibrated image. Reconfigure the parking area.")
    original = io.BytesIO()
    image.save(original, "JPEG", quality=90)
    draw = ImageDraw.Draw(image)
    for r in layout["slots"]:
        points = [(round(x*image.width), round(y*image.height)) for x, y in r["points"]]
        draw.line(points + [points[0]], fill="#00e5ff", width=max(2, image.width//250))
        x, y = points[0]
        draw.rectangle((x, y, x+38, y+17), fill="black")
        draw.text((x+3, y+2), f'P{r["slot"]}', fill="white")
    output = io.BytesIO()
    image.save(output, "JPEG", quality=90)
    schema = deepcopy(RESPONSE_SCHEMA)
    for kind in ("cars", "obstacles"):
        item = schema["schema"]["properties"][kind]["items"]
        item["properties"]["y_center"] = {"type": "number"}
        item["required"].append("y_center")
    system = """You analyze parking photos of real or toy cars, including garages and curbside parking.
The user supplies fixed parking polygons in full-image coordinates. Use ONLY those regions.
They can be horizontal, vertical, diagonal, or in perspective. Never split the image into columns
or assign slots by car order. Ignore vehicles and objects outside all configured polygons.
The first image is original; the second is the SAME photo with cyan polygons and P<number> labels.
Report every car and blocking obstacle within the regions using the supplied schema.
x_center and y_center are the center of its ground footprint in the ORIGINAL FULL IMAGE,
normalized from 0 to 1 (x left-to-right, y top-to-bottom), NOT coordinates within a region.
slot is the configured numeric ID containing that point. Choose the region holding most of the vehicle.
Motorcycles and non-car objects blocking a car are obstacles; plate cards are never obstacles.
Ignore road markings, walls, decorations, shadows and reflections. Never duplicate plates or cars.
layout describes the configured arrangement; notes gives uncertainty, or an empty string.

""" + PLATE_RULES
    text = "Configured parking regions (names are labels, not license plates): " + json.dumps(layout["slots"], ensure_ascii=False)
    return system, text, schema, output.getvalue(), original.getvalue()


async def analyze_image(image_bytes: bytes, content_type: str | None, *, model=None, layout=None,
                        client=None, api_mode="chat", reasoning_effort=None, max_output_tokens=None,
                        prompt_override=None, postprocess=True) -> tuple[list[dict], dict]:
    """Returns (normalized_slots, raw_model_output)."""
    client = client or _get_client()
    layout = layout if layout is not None else await run_in_threadpool(get_layout)
    selected_model = model or get_settings().openai_model
    source_hash = hashlib.sha256(image_bytes).hexdigest()
    system, text, schema = SYSTEM_PROMPT, USER_PROMPT, RESPONSE_SCHEMA
    annotated = None
    if layout["configured"]:
        system, text, schema, annotated, image_bytes = await run_in_threadpool(region_request, image_bytes, layout)
    if layout.get("mode") == "curbside":
        system = """You detect parallel parked vehicles and visible free roadway in ONE straight planar curbside strip.
There are NO fixed parking bays. The first image is original; the second outlines the monitored strip in cyan.
Return ground-contact footprints (four convex corners around the projected road footprint, in boundary order)
for every car and blocking object overlapping the strip. Coordinates are normalized to the FULL original image.
Do NOT report a vehicle-body image bounding box as a ground footprint. Ignore moving traffic outside the strip.
Read only clearly visible front/rear license plates; use null when unreadable. Obstacle plates must be null.
confidence is confidence in the object's ground footprint and presence, independent of plate readability.
visibility must be partial if its front/rear extent is hidden, cut off or ambiguous. Never invent hidden extents.
Use uncertain_regions for road that is hidden behind vehicles, trees, glare, buildings or outside the view.
Mark coverage partial or unusable if you cannot establish visibility of all road in the strip.
Never claim that hidden road is empty. A low street-level view with overlapping cars normally has partial coverage.
Report cars, obstacles and uncertainty, NOT gap lengths; the server computes intervals and lengths geometrically.
Do not assume real-world dimensions, parking legality, or that a visually empty interval is safe to park in."""
        text = "Monitor this curbside ground strip. Corner order is end A left, end A right, end B right, end B left: " + json.dumps(layout["slots"][0]["points"])
        wire = Detections.model_json_schema()
        def array_schema(node):
            if isinstance(node,dict):
                if "prefixItems" in node:
                    node.pop("prefixItems");node["items"]={"type":"number"}
                for value in node.values():array_schema(value)
            elif isinstance(node,list):
                for value in node:array_schema(value)
        array_schema(wire)
        schema = {"name":"curbside_objects","strict":True,"schema":wire}
    if prompt_override is not None:
        if layout.get("mode") == "curbside":
            raise VisionError("Prompt ablation supports fixed spaces only")
        if set(prompt_override) != {"system", "user", "schema"}:
            raise VisionError("Prompt override must specify system, user and schema")
        system, text, schema = prompt_override["system"], prompt_override["user"], prompt_override["schema"]
    mime = content_type if content_type and content_type.startswith("image/") else "image/jpeg"
    if layout["configured"]:
        mime = "image/jpeg"
    data_url = f"data:{mime};base64,{base64.b64encode(image_bytes).decode()}"
    content = [{"type": "text", "text": text},
               {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}}]
    if annotated:
        content.append({"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(annotated).decode(), "detail": "high"}})

    started = time.perf_counter()
    try:
        if api_mode == "responses":
            converted = [{"type":"input_text","text":text}]
            for part in content[1:]:
                converted.append({"type":"input_image","image_url":part["image_url"]["url"],"detail":"high"})
            params = {"model":selected_model,"input":[{"role":"system","content":system},{"role":"user","content":converted}],
                      "text":{"format":{"type":"json_schema",**schema}},"store":False}
            if reasoning_effort:params["reasoning"]={"effort":reasoning_effort}
            if max_output_tokens:params["max_output_tokens"]=max_output_tokens
            resp = await client.responses.create(**params)
            response_ok = resp.status == "completed"
            output_text = resp.output_text
            usage = resp.usage.model_dump(mode="json") if resp.usage else None
        elif api_mode == "chat":
            params = dict(model=selected_model,messages=[{"role":"system","content":system},{"role":"user","content":content}],
                          response_format={"type":"json_schema","json_schema":schema})
            if reasoning_effort:params["reasoning_effort"]=reasoning_effort
            if max_output_tokens:params["max_completion_tokens"]=max_output_tokens
            resp = await client.chat.completions.create(**params)
            message = resp.choices[0].message
            response_ok = not getattr(message,"refusal",None) and resp.choices[0].finish_reason == "stop"
            output_text = message.content
            usage = resp.usage.model_dump(mode="json") if resp.usage else None
        else:
            raise ValueError("Unknown API mode")
    except Exception as exc:  # network / auth / rate limit
        log.exception("OpenAI request failed")
        raise VisionError("OpenAI request failed",{"error_type":type(exc).__name__,"http_status":getattr(exc,"status_code",None)}) from exc

    try:
        raw = json.loads(output_text or "")
    except json.JSONDecodeError as exc:
        raise VisionError("OpenAI returned invalid JSON",{"usage":usage,"provider_response":resp.model_dump(mode="json"),"api_latency_seconds":time.perf_counter()-started}) from exc
    inference = {"requested_model":selected_model,"resolved_model":resp.model,"response_id":resp.id,
                 "api_mode":api_mode,"usage":usage,"api_latency_seconds":time.perf_counter()-started,
                 "reasoning_effort":reasoning_effort,"max_output_tokens":max_output_tokens,
                 "original_jpeg_sha256":source_hash,"model_image_sha256":hashlib.sha256(image_bytes).hexdigest(),
                 "annotated_image_sha256":hashlib.sha256(annotated).hexdigest() if annotated else None,
                 "prompt_sha256":hashlib.sha256(json.dumps([system,text,schema],sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
                 "provider_response":resp.model_dump(mode="json")}
    if not response_ok:raise VisionError("OpenAI response incomplete or refused",inference)
    if not isinstance(raw,dict):raise VisionError("OpenAI response is not a JSON object",inference)

    if layout["configured"]:
        raw["layout_version"] = layout["version"]
        raw["parking_regions"] = layout["slots"]
    if layout.get("mode") == "curbside":
        payload={k:v for k,v in raw.items() if k not in {"layout_version","parking_regions"}}
        try:
            raw["curbside"] = evaluate_curbside(payload,layout)
        except (ValueError,TypeError,KeyError) as exc:
            raise VisionError("AI returned invalid curbside footprints; previous results were kept") from exc
        raw["_inference"] = inference
        return [], raw
    slots = normalize_slots(raw, layout["slots"] if layout["configured"] else None) if postprocess else []
    raw["_inference"] = inference
    return slots, raw
