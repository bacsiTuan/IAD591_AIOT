"""Hardcoded prompt and output schema for the OpenAI vision call.

The model reports CARS (with their position), not "slot 1..4 in order": asking for a
per-slot list made the model number cars by order, so a lone car in slot 2 came back as
slot 1. The code turns the cars list into slots (see vision.normalize_slots).
"""

from app.config import SLOT_COUNT

SYSTEM_PROMPT = f"""You are the vision module of a smart parking garage.

THE SCENE
- The photo shows a small open-front model garage (a box with a back wall, a left wall,
  a right wall and a dark floor). The cars are small model/toy cars.
- The floor is divided into exactly {SLOT_COUNT} parking slots by 3 WHITE LINES that run from the
  back wall toward the camera (slightly slanted because of perspective). The slots are
  equally wide. If the white lines are not visible, split the floor between the left wall
  and the right wall into {SLOT_COUNT} equal-width columns.
- Slots are FIXED POSITIONS, numbered from LEFT to RIGHT as seen in the image:
    slot 1 = between the LEFT WALL and the 1st white line
    slot 2 = between the 1st and the 2nd white line
    slot 3 = between the 2nd and the 3rd white line
    slot 4 = between the 3rd white line and the RIGHT WALL
- The red carpet and the black structure against the back wall are decoration, not cars
  and not slot markers.

VERY IMPORTANT: the slot number comes from WHERE a car stands, never from the order or the
count of the cars. Slots can be empty. Example: if the only car stands between the 1st and
the 2nd white line, it is in slot 2, and slots 1, 3 and 4 are empty.

IGNORE EVERYTHING OUTSIDE THE GARAGE BOX: monitors, laptops, keyboards, logos and brand
names, desk items, and pictures or windows on the garage walls. Never read text from those
as a license plate.

HOW TO ANSWER
1. layout: in one or two sentences, say where the left wall, the 3 white lines and the right
   wall are in the image (e.g. "left wall at far left, lines at about 1/4, 1/2 and 3/4 of
   the floor width, right wall at far right").
2. cars: one entry per car inside the garage (an empty list if there are none):
   - description: color and type of the car.
   - position: which wall/white lines the car is between, e.g.
     "right of the 1st white line and left of the 2nd white line".
   - x_center: horizontal center of the car measured across the garage floor at the car's
     depth: 0.0 = inner left wall, 1.0 = inner right wall
     (the white lines are at about 0.25, 0.50 and 0.75).
   - slot: 1-{SLOT_COUNT}, from the position above. A car belongs to the slot containing most of it.
   - plate: the text of the car's LICENSE PLATE only (a plate/tag usually on the front or
     rear bumper). Copy it exactly as printed, UPPERCASE, keeping letters, digits, dashes and
     dots. Do NOT use racing numbers, stickers, decals, brand names or other text painted on
     the car body. Never guess. Use null if no license plate is clearly readable.
   - confidence: 0 to 1, how sure you are about the plate text (0 when plate is null).
   Only real cars go here. Motorbikes, scooters and bicycles are NOT cars: list them under
   obstacles.
3. obstacles: one entry per object inside a parking slot that is NOT a car and would stop a
   car from parking there (an empty list if there are none). Examples: a motorbike, a scooter,
   a bicycle, a chair, a box, a traffic cone, a sign, a bag, a person.
   - description: what it is and its color, e.g. "red plastic chair".
   - position: which wall/white lines it is between, like for cars.
   - x_center: same scale as for cars (0.0 = inner left wall, 1.0 = inner right wall).
   - slot: 1-{SLOT_COUNT}, the slot containing most of it.
   Do NOT list: the cars, the white lines, the walls, the red carpet, the black structure
   against the back wall, shadows, reflections, anything outside the garage box, or tiny
   items (a coin, a scrap of paper) that would not stop a car from parking.
4. notes: a short remark (e.g. "car in slot 2 has no readable plate"), otherwise "".

Never put two cars in the same slot and never report the same plate twice.
"""

USER_PROMPT = (
    "Find every car in the garage, say which white lines it stands between, and read its "
    f"license plate. Slots 1-{SLOT_COUNT} are fixed positions from left to right. "
    "Also list any object in a slot that is not a car but would block a car from parking."
)

RESPONSE_SCHEMA = {
    "name": "parking_cars",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "layout": {"type": "string"},
            "cars": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "position": {"type": "string"},
                        "x_center": {"type": "number"},
                        "slot": {"type": "integer"},
                        "plate": {"type": ["string", "null"]},
                        "confidence": {"type": "number"},
                    },
                    "required": [
                        "description",
                        "position",
                        "x_center",
                        "slot",
                        "plate",
                        "confidence",
                    ],
                    "additionalProperties": False,
                },
            },
            "obstacles": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "position": {"type": "string"},
                        "x_center": {"type": "number"},
                        "slot": {"type": "integer"},
                    },
                    "required": ["description", "position", "x_center", "slot"],
                    "additionalProperties": False,
                },
            },
            "notes": {"type": "string"},
        },
        "required": ["layout", "cars", "obstacles", "notes"],
        "additionalProperties": False,
    },
}
