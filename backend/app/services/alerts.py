"""Builds the (funny) Telegram text for fire / flood sensor alerts."""

import random
from datetime import datetime

ALERT_TYPES = ("fire", "flood")

_HEADLINES = {
    "fire": [
        "🔥🚨 FIRE ALERT! The garage is now hotter than a Hot Wheels race finale. "
        "Grab the humans first, the toy cars can wait!",
        "🔥🚨 Something is burning, and it is NOT my career. "
        "Sensor says FIRE in the garage. Run, don't walk!",
        "🔥🚨 Smoke detector just yelled 'I'M NOT A TOASTER!' "
        "Fire alert in the garage. Go check, then grab the marshmallows.",
        "🔥🚨 It's getting HOT in here (so hot)... literally. "
        "Fire sensor triggered. Please do not bring gasoline. Bring a fire extinguisher.",
        "🔥🚨 Breaking news: your parking garage is trying to become a barbecue. "
        "Fire alert! Call the fire brigade, not a food critic.",
    ],
    "flood": [
        "🌊🚨 FLOOD ALERT! Your garage just became an indoor swimming pool. "
        "Cars have been upgraded to submarines. Please bring a mop!",
        "🌊🚨 Water, water everywhere, and not a drop to park on. "
        "Flood sensor triggered in the garage. Time to find the plug!",
        "🌊🚨 The flood sensor got its feet wet and is screaming about it. "
        "Garage flooding detected. Rubber ducks are optional, a pump is not.",
        "🌊🚨 Plot twist: the garage is now a water park. "
        "Flood alert! Turn off the water and the electricity first, selfies later.",
        "🌊🚨 Splish splash, your garage is taking a bath! "
        "Flood detected. Somebody call the plumber (and maybe Noah).",
    ],
}

_TIPS = {
    "fire": [
        "Tip: get out first, be a hero later.",
        "Tip: call the fire brigade, no pun intended.",
        "Tip: if it is bigger than a trash can, leave it to the pros.",
    ],
    "flood": [
        "Tip: cut the power before you touch anything wet.",
        "Tip: do not wade through water near sockets. Shocking, we know.",
        "Tip: move the cars (and the humans) to higher ground.",
    ],
}


def build_alert_message(
    alert_type: str,
    location: str | None = None,
    details: str | None = None,
    now: datetime | None = None,
) -> str:
    now = (now or datetime.now()).replace(microsecond=0)
    lines = [
        random.choice(_HEADLINES[alert_type]),
        "",
        f"🕒 Time: {now.strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    if location:
        lines.append(f"📍 Where: {location}")
    if details:
        lines.append(f"📝 Details: {details}")
    lines += ["", random.choice(_TIPS[alert_type])]
    return "\n".join(lines)
