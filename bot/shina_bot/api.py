"""HTTP API для сайта (калькулятор + запись). Работает в одном процессе с ботом.

nginx: location /demo/shina24/api/ { proxy_pass http://127.0.0.1:8815/api/; }
Если API нет (статический демо-хостинг), сайт сам переключается на мок (public/site/engine.js).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import ops, pricing
from . import schedule as sch
from .config import Config
from .db import Repo
from .notifier import deliver


class QuoteIn(BaseModel):
    vehicle: str
    radius: int
    job: str
    options: list[str] = []


class BookIn(QuoteIn):
    date: date
    time: str = Field(pattern=r"^\d{2}:\d{2}$")
    name: str = Field(min_length=1, max_length=60)
    phone: str = Field(min_length=5, max_length=25)


class LateIn(BaseModel):
    minutes: int = Field(15, ge=5, le=60)


def booking_out(cfg: Config, b: sch.Booking) -> dict:
    return {
        "id": b.id, "code": b.code, "job": b.job, "vehicle": b.vehicle, "radius": b.radius,
        "label": pricing.label(cfg, b.vehicle, b.radius, b.job),
        "start": b.start.isoformat(timespec="minutes"), "end": b.end.isoformat(timespec="minutes"),
        "post": b.post_id, "post_name": cfg.post_name(b.post_id), "status": b.status,
        "price": b.price, "lines": b.lines, "extras": b.extras, "total": b.total,
        "guarantee": cfg.raw["guarantee"],
    }


def _quote(cfg: Config, body: QuoteIn) -> dict:
    try:
        return pricing.quote(cfg, body.vehicle, body.radius, body.job, body.options)
    except (pricing.PriceError, KeyError):
        raise HTTPException(422, "bad quote params") from None


def create_app(cfg: Config, repo: Repo, bot=None) -> FastAPI:
    app = FastAPI(title="Tyre service booking API", docs_url=None, redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])

    @app.get("/api/health")
    def health():
        return {"ok": True, "now": cfg.now().isoformat(timespec="minutes")}

    @app.get("/api/prices")
    def prices():
        return cfg.raw

    @app.post("/api/quote")
    def quote(body: QuoteIn):
        return _quote(cfg, body)

    @app.get("/api/slots")
    def slots(vehicle: str, job: str, date: date):
        if vehicle not in cfg.vehicles or job not in cfg.jobs:
            raise HTTPException(404, "unknown vehicle or job")
        free = sch.free_slots(cfg, repo.window(date), cfg.duration(job, vehicle), date, cfg.now())
        return {"date": date.isoformat(), "slots": [{"time": t.strftime("%H:%M"), "post": p} for t, p in free]}

    @app.get("/api/queue")
    def queue():
        return ops.walkin(repo)

    @app.post("/api/bookings", status_code=201)
    async def create(body: BookIn):
        _quote(cfg, body)
        start = datetime.combine(body.date, datetime.strptime(body.time, "%H:%M").time())
        if start < cfg.now() + timedelta(minutes=cfg.min_lead):
            raise HTTPException(409, "too late for this slot")
        try:
            b, notes = ops.book(repo, body.vehicle, body.radius, body.job, body.options, start, user_id=None,
                                name=body.name.strip(), phone=body.phone.strip(), source="web")
        except ops.SlotBusy:
            raise HTTPException(409, "slot is busy") from None
        await deliver(bot, cfg, notes)
        return booking_out(cfg, b)

    @app.get("/api/bookings/{code}")
    def status(code: str):
        b = repo.by_code(code)
        if not b:
            raise HTTPException(404, "not found")
        return booking_out(cfg, b)

    @app.post("/api/bookings/{code}/late")
    async def late(code: str, body: LateIn):
        b = repo.by_code(code)
        if not b or b.status != "booked":
            raise HTTPException(404, "not found")
        notes = ops.late(repo, b.id, body.minutes)
        await deliver(bot, cfg, notes)
        return {"booking": booking_out(cfg, repo.get(b.id)),
                "changes": [{"id": c.booking_id, "from": c.old_start.strftime("%H:%M"), "to": c.new_start.strftime("%H:%M"),
                             "post": c.new_post} for c in notes[0].data["changes"]]}

    @app.post("/api/bookings/{code}/cancel")
    async def cancel(code: str):
        b = repo.by_code(code)
        if not b or b.status != "booked":
            raise HTTPException(404, "not found")
        await deliver(bot, cfg, ops.cancel(repo, b.id, cfg.now()))
        return {"ok": True}

    return app
