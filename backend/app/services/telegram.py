"""Telegram notifications. Failures are logged and never raised."""

import logging

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


async def send_message(text: str) -> bool:
    settings = get_settings()
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        log.warning("Telegram not configured; skipping message: %s", text.splitlines()[0])
        return False
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(url, json={"chat_id": settings.telegram_chat_id, "text": text})
        if r.status_code != 200:
            log.error("Telegram error %s: %s", r.status_code, r.text)
            return False
        return True
    except httpx.HTTPError:
        log.exception("Telegram request failed")
        return False


async def send_many(messages: list[str]) -> list[bool]:
    results=[]
    for text in messages:
        results.append(await send_message(text))
    return results
