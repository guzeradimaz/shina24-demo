"""Демо-записи: вечер и ночь сегодня (одна - через полночь), чтобы /today, сдвиг очереди
и «можно раньше» было на чём показать. Тот же список (день 0) в public/site/engine.js."""
from __future__ import annotations

from datetime import datetime, timedelta

from . import pricing
from .db import Repo
from .schedule import Booking

# (день +N, пост, авто, радиус, работа, время, имя)
DEMO = [
    (0, "p1", "car", 15, "balance", "18:00", "Ольга (демо)"),
    (0, "p1", "car", 16, "season", "21:30", "Игорь (демо)"),
    (0, "p2", "car", 17, "puncture", "20:00", "Сергей (демо)"),
    (0, "p2", "suv", 19, "season", "21:00", "Павел (демо)"),
    (0, "p2", "van", 16, "season", "23:30", "Виктор (демо)"),
    (1, "p1", "crossover", 17, "puncture", "00:30", "Денис (демо)"),
    (1, "p1", "car", 15, "season", "09:00", "Наталья (демо)"),
]


def seed(repo: Repo) -> int:
    cfg = repo.cfg
    today = cfg.now().date()
    for plus, pid, veh, rad, job, t, name in DEMO:
        d = today + timedelta(days=plus)
        h, m = map(int, t.split(":"))
        q = pricing.quote(cfg, veh, rad, job)
        repo.add(Booking(id=0, post_id=pid, job=job, vehicle=veh, radius=rad,
                         start=datetime(d.year, d.month, d.day, h, m), duration=q["duration"],
                         price=q["total"], lines=q["lines"], name=name, phone="+375 29 000-00-00",
                         source="admin", reminders_sent=[60]))
    repo.set_queue(2)
    return len(DEMO)


def seed_if_empty(repo: Repo) -> int:
    return 0 if repo.count() else seed(repo)
