"""Normalized, convex quadrilateral parking regions in full-image coordinates."""
import math
from sqlalchemy import select
from sqlalchemy.orm import defer
from app.config import SLOT_COUNT
from app.database import SessionLocal
from app.models import ParkingLayout


def cross(a, b, c):
    return (b[0]-a[0])*(c[1]-b[1]) - (b[1]-a[1])*(c[0]-b[0])


def contains(points, x, y):
    signs = [cross(points[i], points[(i+1) % 4], (x, y)) for i in range(4)]
    return all(s >= -1e-9 for s in signs) or all(s <= 1e-9 for s in signs)


def overlaps(a, b):
    # Separating-axis test. Shared edges are allowed; positive-area overlaps are not.
    for poly in (a, b):
        for i, p in enumerate(poly):
            q = poly[(i+1) % 4]
            axis = (q[1]-p[1], p[0]-q[0])
            pa = [x*axis[0]+y*axis[1] for x, y in a]
            pb = [x*axis[0]+y*axis[1] for x, y in b]
            if min(max(pa), max(pb)) - max(min(pa), min(pb)) <= 1e-9:
                return False
    return True


def validate_regions(slots):
    if not 1 <= len(slots) <= 32:
        raise ValueError("Draw between 1 and 32 parking spaces")
    ids, names = set(), set()
    for slot in slots:
        if slot.slot in ids or slot.name.casefold() in names:
            raise ValueError("Space IDs and names must be unique")
        ids.add(slot.slot)
        names.add(slot.name.casefold())
        p = slot.points
        if any(not math.isfinite(v) for point in p for v in point):
            raise ValueError("Coordinates must be finite")
        turns = [cross(p[i], p[(i+1) % 4], p[(i+2) % 4]) for i in range(4)]
        if not (all(v > 1e-6 for v in turns) or all(v < -1e-6 for v in turns)):
            raise ValueError("Each space must be a convex quadrilateral with four distinct corners in order")
        area = abs(sum(p[i][0]*p[(i+1)%4][1]-p[(i+1)%4][0]*p[i][1] for i in range(4))) / 2
        if area < 0.0005:
            raise ValueError("Parking space is too small")
    for i, a in enumerate(slots):
        for b in slots[i+1:]:
            if overlaps(a.points, b.points):
                raise ValueError(f"Spaces {a.name} and {b.name} overlap")


def metadata(row):
    if row is None:
        return {"version": None, "configured": False, "mode": "fixed", "curbside": None, "name": "Model garage", "device_id": "garage-1",
                "image_width": None, "image_height": None,
                "slots": [{"slot": n, "name": f"P{n}", "points": None} for n in range(1, SLOT_COUNT+1)]}
    settings = row.settings or {}
    return {"version": row.version, "configured": True, "mode": settings.get("mode", "fixed"), "curbside": settings.get("curbside"), "name": row.name, "device_id": row.device_id,
            "image_width": row.image_width, "image_height": row.image_height, "slots": row.slots}


def get_layout():
    with SessionLocal() as db:
        # Exclude reference image from ordinary status polling.
        row = db.scalars(select(ParkingLayout).options(defer(ParkingLayout.image))).first()
        return metadata(row)
