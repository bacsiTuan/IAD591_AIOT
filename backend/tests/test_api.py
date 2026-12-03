from fastapi.testclient import TestClient

from app.main import app
from app.routers import parking
from app.services.vision import normalize_slots


def test_check_then_dashboard(db, monkeypatch):
    sent: list[str] = []

    async def fake_analyze(data, content_type):
        def car(slot, x, plate, conf):
            return {"description": "toy car", "position": "", "x_center": x,
                    "slot": slot, "plate": plate, "confidence": conf}

        raw = {
            "layout": "",
            "cars": [car(1, 0.1, "30A-12345", 0.95), car(3, 0.6, None, 0)],
            "notes": "",
        }
        return normalize_slots(raw), raw

    async def fake_send_many(messages):
        sent.extend(messages)

    monkeypatch.setattr(parking, "analyze_image", fake_analyze)
    monkeypatch.setattr(parking.telegram, "send_many", fake_send_many)

    with TestClient(app) as client:
        r = client.post(
            "/api/parking/check", files={"image": ("garage.jpg", b"\xff\xd8fake", "image/jpeg")}
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["events"]["entered"][0]["plate"] == "30A-12345"
        assert len(body["slots"]) == 4
        assert len(sent) == 1

        status = client.get("/api/parking/status").json()
        assert status["occupied_count"] == 2  # slot 1 known + slot 3 unreadable
        assert status["slots"][0]["plate"] == "30A-12345"
        assert status["slots"][2]["occupied"] is True and status["slots"][2]["plate"] is None

        cars = client.get("/api/cars").json()
        assert cars[0]["plate"] == "30A-12345" and cars[0]["is_here"] is True

        hist = client.get("/api/cars/30a-12345/history").json()
        assert hist["visits"] == 1

        assert client.get("/api/cars/NOPE/history").status_code == 404
        assert len(client.get("/api/sessions").json()) == 1


def test_rejects_non_image(db):
    with TestClient(app) as client:
        r = client.post("/api/parking/check", files={"image": ("a.txt", b"hello", "text/plain")})
        assert r.status_code == 400
