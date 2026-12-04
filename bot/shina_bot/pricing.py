"""Калькулятор: тип авто × радиус × работа + опции → итоговая цена с расшифровкой.

Чистые функции над prices.json. Тот же расчёт в public/site/engine.js (тест сверяет).
"""
from __future__ import annotations

from .config import Config


class PriceError(ValueError):
    pass


def base_price(cfg: Config, job: str, vehicle: str, radius: int) -> int | None:
    """Цена работы из матрицы; None - «уточняется» (нет в прайсе или хранение)."""
    j = cfg.jobs[job]
    if j["price"] is None:
        return None
    return j["price"][vehicle].get(str(radius))


def radii_for(cfg: Config, vehicle: str) -> list[int]:
    """Радиусы, для которых у авто есть хоть одна цена (иначе кнопку не показываем)."""
    out = []
    for r in cfg.radii:
        if any(j["price"] and j["price"][vehicle].get(str(r)) is not None for j in cfg.raw["jobs"]):
            out.append(r)
    return out


def options_for(cfg: Config, job: str) -> list[dict]:
    return [o for o in cfg.raw["options"] if o["add"].get(job)]


def quote(cfg: Config, vehicle: str, radius: int, job: str, options: list[str] | tuple = ()) -> dict:
    """Итог: строки расшифровки, сумма (None = уточняется), что входит / не входит, длительность."""
    if vehicle not in cfg.vehicles:
        raise PriceError("unknown vehicle")
    if job not in cfg.jobs:
        raise PriceError("unknown job")
    if radius not in cfg.radii:
        raise PriceError("unknown radius")
    j = cfg.jobs[job]
    base = base_price(cfg, job, vehicle, radius)
    lines = [{"name": f"{j['name']} ({j['unit']})", "price": base}]
    allowed = {o["id"] for o in options_for(cfg, job)}
    for oid in options:
        if oid not in cfg.options:
            raise PriceError("unknown option")
        if oid in allowed:
            lines.append({"name": cfg.options[oid]["name"], "price": int(cfg.options[oid]["add"][job])})
    total = None if base is None else sum(int(x["price"]) for x in lines)
    return {
        "vehicle": vehicle, "radius": radius, "job": job,
        "options": [o for o in options if o in allowed],
        "lines": lines, "total": total,
        "included": list(j["included"]), "excluded": list(j["excluded"]),
        "duration": cfg.duration(job, vehicle),
    }


def label(cfg: Config, vehicle: str, radius: int, job: str) -> str:
    return f"{cfg.vehicles[vehicle]['name']} R{radius} · {cfg.jobs[job]['short']}"


def extra_price(cfg: Config, extra_id: str, vehicle: str, radius: int) -> tuple[str, int | None]:
    """Готовые доп. работы для мастера: цена берётся из той же матрицы по авто и радиусу клиента."""
    x = next(e for e in cfg.raw["extras"] if e["id"] == extra_id)
    if "job" in x:
        return x["name"], base_price(cfg, x["job"], vehicle, radius)
    return x["name"], int(x["price"])


def money(v: int | None) -> str:
    return "уточняется" if v is None else f"{v} BYN"
