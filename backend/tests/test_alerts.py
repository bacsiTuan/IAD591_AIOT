import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import alerts
from app.services.alerts import build_alert_message


@pytest.fixture()
def sent(monkeypatch):
    messages: list[str] = []

    async def fake_send(text):
        messages.append(text)
        return True

    monkeypatch.setattr(alerts.telegram, "send_message", fake_send)
    return messages


@pytest.mark.parametrize("kind, marker", [("fire", "🔥"), ("flood", "🌊")])
def test_alert_sends_telegram(sent, kind, marker):
    with TestClient(app) as client:
        r = client.post("/api/alerts", json={"type": kind, "location": "Garage A", "details": "lots"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["type"] == kind
    assert len(sent) == 1
    assert marker in sent[0]
    assert "Garage A" in sent[0] and "lots" in sent[0]


def test_alert_works_with_type_only(sent):
    with TestClient(app) as client:
        r = client.post("/api/alerts", json={"type": "fire"})
    assert r.status_code == 200
    assert "Where" not in sent[0] and "Details" not in sent[0]


def test_unknown_type_rejected(sent):
    with TestClient(app) as client:
        r = client.post("/api/alerts", json={"type": "earthquake"})
    assert r.status_code == 422
    assert sent == []


def test_telegram_failure_returns_502(monkeypatch):
    async def fail(text):
        return False

    monkeypatch.setattr(alerts.telegram, "send_message", fail)
    with TestClient(app) as client:
        r = client.post("/api/alerts", json={"type": "flood"})
    assert r.status_code == 502


def test_every_message_variant_builds():
    for kind in ("fire", "flood"):
        for _ in range(30):
            assert build_alert_message(kind).strip()
