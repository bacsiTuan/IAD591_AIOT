import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import telegram
from app.services.alerts import build_alert_message

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["alerts"])


class AlertRequest(BaseModel):
    type: Literal["fire", "flood"]
    # Optional for now; more fields can be added to this model later.
    location: str | None = Field(default=None, max_length=200)
    details: str | None = Field(default=None, max_length=1000)


class AlertResponse(BaseModel):
    status: str
    type: str
    sent_at: datetime


@router.post("/alerts", response_model=AlertResponse)
async def send_alert(body: AlertRequest):
    """Called by the fire / flood sensors. Posts a message to the Telegram channel."""
    now = datetime.now().replace(microsecond=0)
    log.warning("ALERT received: %s (location=%s)", body.type, body.location)

    text = build_alert_message(body.type, body.location, body.details, now)
    if not await telegram.send_message(text):
        # Tell the sensor it was not delivered so it can retry.
        raise HTTPException(502, "Alert received but could not be sent to Telegram")
    return AlertResponse(status="sent", type=body.type, sent_at=now)
