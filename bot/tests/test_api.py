import pytest
from fastapi.testclient import TestClient

from shina_bot.api import create_app


@pytest.fixture
def api(cfg, repo):
    return TestClient(create_app(cfg, repo))


def body(**kw):
    d = {"vehicle": "crossover", "radius": 18, "job": "season", "options": [], "date": "2026-12-07",
         "time": "20:30", "name": "Андрей", "phone": "+375291234567"}
    d.update(kw)
    return d


def test_health_prices_queue(api, raw, repo):
    assert api.get("/api/health").json()["ok"]
    assert api.get("/api/prices").json() == raw
    repo.set_queue(2)
    assert api.get("/api/queue").json() == {"ahead": 2, "wait_min": 25}


def test_quote(api):
    q = api.post("/api/quote", json={"vehicle": "crossover", "radius": 18, "job": "season", "options": ["tpms"]}).json()
    assert q["total"] == 131 and len(q["lines"]) == 2 and q["included"]
    assert api.post("/api/quote", json={"vehicle": "bus", "radius": 18, "job": "season"}).status_code == 422


def test_slots(api):
    r = api.get("/api/slots", params={"vehicle": "crossover", "job": "season", "date": "2026-12-08"}).json()
    assert len(r["slots"]) == 48 and r["slots"][0] == {"time": "00:00", "post": "p1"}
    assert api.get("/api/slots", params={"vehicle": "x", "job": "season", "date": "2026-12-08"}).status_code == 404


def test_book_fixes_price_until_posts_full(api):
    r1 = api.post("/api/bookings", json=body(options=["tpms"]))
    assert r1.status_code == 201
    j = r1.json()
    assert j["post"] == "p1" and j["price"] == 131 and j["total"] == 131 and "доп. работа" in j["guarantee"]
    assert api.post("/api/bookings", json=body(name="Ольга")).json()["post"] == "p2"
    assert api.post("/api/bookings", json=body(name="Игорь")).status_code == 409
    times = [s["time"] for s in api.get("/api/slots", params={"vehicle": "car", "job": "puncture", "date": "2026-12-07"}).json()["slots"]]
    assert "20:30" not in times and "21:00" not in times and "21:30" in times


def test_validation_and_lead_time(api):
    assert api.post("/api/bookings", json=body(time="8pm")).status_code == 422
    assert api.post("/api/bookings", json=body(job="wash")).status_code == 422
    assert api.post("/api/bookings", json=body(time="12:00")).status_code == 409


def test_status_late_cancel(api):
    code = api.post("/api/bookings", json=body()).json()["code"]
    api.post("/api/bookings", json=body(time="21:30", name="B"))  # p1
    api.post("/api/bookings", json=body(time="21:30", name="C"))  # p2
    st = api.get(f"/api/bookings/{code}").json()
    assert st["start"].endswith("20:30") and st["label"] == "Кроссовер R18 · Переобувка"
    r = api.post(f"/api/bookings/{code}/late", json={"minutes": 15}).json()
    assert r["booking"]["start"].endswith("20:45")
    assert r["changes"] == [{"id": 2, "from": "21:30", "to": "21:45", "post": "p1"}]
    assert api.post(f"/api/bookings/{code}/cancel").json()["ok"]
    assert api.get("/api/bookings/XXXXX").status_code == 404
