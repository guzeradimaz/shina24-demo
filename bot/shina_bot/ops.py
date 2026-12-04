"""Операции над записями: БД + расписание + прайс. Возвращают уведомления (Notice), которые
рендерит texts.py и отправляет notifier.py. Используется и ботом, и HTTP API."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import pricing
from . import schedule as sch
from .db import Repo
from .schedule import Booking


class SlotBusy(Exception):
    pass


@dataclass
class Notice:
    kind: str  # new_admin | late_admin | shifted | early | resched_admin | cancel_admin | status | extra | extra_admin
    booking: Booking
    to_admins: bool = False
    data: dict = field(default_factory=dict)

    @property
    def user_id(self) -> int | None:
        return None if self.to_admins else self.booking.user_id


def book(repo: Repo, vehicle: str, radius: int, job: str, options: list[str], start: datetime, *,
         user_id: int | None, name: str, phone: str = "", source: str = "tg") -> tuple[Booking, list[Notice]]:
    """Запись: цена считается и ФИКСИРУЕТСЯ в записи вместе с расшифровкой."""
    cfg = repo.cfg
    q = pricing.quote(cfg, vehicle, radius, job, options)
    win = repo.window(start.date())
    pid = sch.pick_post(cfg, win, start, q["duration"])
    if not pid:
        raise SlotBusy()
    b = repo.add(Booking(id=0, post_id=pid, job=job, vehicle=vehicle, radius=radius, start=start,
                         duration=q["duration"], options=q["options"], price=q["total"], lines=q["lines"],
                         user_id=user_id, name=name, phone=phone, source=source,
                         reminders_sent=sch.passed_reminders(start, cfg.now(), cfg.reminders)))
    return b, [Notice("new_admin", b, to_admins=True)]


def _offer_notice(repo: Repo, win: list[Booking], offer: sch.EarlyOffer | None) -> list[Notice]:
    if not offer:
        return []
    nb = next(x for x in win if x.id == offer.booking_id)
    nb.offer_start, nb.offer_post = offer.new_start, offer.post_id
    repo.save(nb)
    return [Notice("early", nb, data={"offer": offer})]


def late(repo: Repo, bid: int, minutes: int) -> list[Notice]:
    b = repo.get(bid)
    win = repo.window(b.start.date())
    changes = sch.apply_late(repo.cfg, win, bid, minutes)
    ids = {c.booking_id for c in changes}
    repo.save(*[x for x in win if x.id in ids])
    by_id = {x.id: x for x in win}
    notes = [Notice("late_admin", by_id[bid], to_admins=True, data={"minutes": minutes, "changes": changes[1:]})]
    notes += [Notice("shifted", by_id[c.booking_id], data={"change": c}) for c in changes[1:]]
    return notes


def reschedule(repo: Repo, bid: int, new_start: datetime, now: datetime | None = None) -> tuple[Booking, list[Notice]]:
    cfg = repo.cfg
    now = now or cfg.now()
    b = repo.get(bid)
    old_win = repo.window(b.start.date())
    me = next(x for x in old_win if x.id == bid)
    old_start, old_post = me.start, me.post_id
    target = [x for x in repo.window(new_start.date()) if x.id != bid]
    pid = sch.pick_post(cfg, target, new_start, me.duration)
    if not pid:
        raise SlotBusy()
    me.start, me.post_id = new_start, pid
    me.offer_start = me.offer_post = None
    me.reminders_sent = sch.passed_reminders(new_start, now, cfg.reminders)
    repo.save(me)
    win = repo.window(old_start.date())
    offer = sch.early_offer(cfg, win, old_post, old_start, now)
    return me, [Notice("resched_admin", me, to_admins=True)] + _offer_notice(repo, win, offer)


def cancel(repo: Repo, bid: int, now: datetime | None = None) -> list[Notice]:
    b = repo.get(bid)
    win = repo.window(b.start.date())
    offer = sch.cancel(repo.cfg, win, bid, now)
    repo.save(next(x for x in win if x.id == bid))
    return [Notice("cancel_admin", b, to_admins=True)] + _offer_notice(repo, win, offer)


def accept_early(repo: Repo, bid: int) -> Booking:
    b = repo.get(bid)
    if not b or not b.offer_start:
        raise SlotBusy()
    win = repo.window(b.start.date())
    try:
        sch.accept_early(win, sch.EarlyOffer(bid, b.start, b.offer_start, b.offer_post))
    except ValueError:
        raise SlotBusy() from None
    me = next(x for x in win if x.id == bid)
    me.offer_start = me.offer_post = None
    me.reminders_sent = sch.passed_reminders(me.start, repo.cfg.now(), repo.cfg.reminders)
    repo.save(me)
    return me


def decline_early(repo: Repo, bid: int) -> None:
    b = repo.get(bid)
    b.offer_start = b.offer_post = None
    repo.save(b)


# ---------- работа мастера ----------
def start_work(repo: Repo, bid: int) -> list[Notice]:
    b = repo.get(bid)
    if b.status != "booked":
        raise ValueError("not booked")
    b.status = "in_work"
    repo.save(b)
    return [Notice("status", b, data={"status": "in_work"})]


def finish(repo: Repo, bid: int, now: datetime | None = None) -> list[Notice]:
    """«Готово»: клиенту итог (цена записи + согласованные доп. работы). Ждущие ответа доп. работы
    отменяются - без согласия не делаем. Если закончили раньше - следующему «можно раньше»."""
    now = now or repo.cfg.now()
    b = repo.get(bid)
    win = repo.window(b.start.date())
    offer = sch.finish(repo.cfg, win, bid, now)
    me = next(x for x in win if x.id == bid)
    for x in me.extras:
        if x["status"] == "pending":
            x["status"] = "declined"
    repo.save(me)
    return [Notice("status", me, data={"status": "done"})] + _offer_notice(repo, win, offer)


def propose_extra(repo: Repo, bid: int, name: str, price: int | None) -> tuple[int, list[Notice]]:
    """Мастер предлагает доп. работу. Клиент получает «Согласовать / Отказаться». Без ответа не делаем."""
    b = repo.get(bid)
    if b.status not in sch.ACTIVE:
        raise ValueError("booking is not active")
    b.extras.append({"name": name.strip()[:80], "price": price, "status": "pending"})
    repo.save(b)
    idx = len(b.extras) - 1
    return idx, [Notice("extra", b, data={"idx": idx})]


def propose_preset(repo: Repo, bid: int, extra_id: str) -> tuple[int, list[Notice]]:
    b = repo.get(bid)
    name, price = pricing.extra_price(repo.cfg, extra_id, b.vehicle, b.radius)
    return propose_extra(repo, bid, name, price)


def decide_extra(repo: Repo, bid: int, idx: int, decision: str) -> list[Notice]:
    if decision not in ("approved", "declined"):
        raise ValueError("bad decision")
    b = repo.get(bid)
    x = b.extras[idx]
    if x["status"] != "pending":
        raise ValueError("already decided")
    x["status"] = decision
    repo.save(b)
    return [Notice("extra_admin", b, to_admins=True, data={"idx": idx})]


# ---------- рассылка «свободные окна на завтра» ----------
def free_windows(repo: Repo, day, now: datetime | None = None, limit_per_period: int = 3) -> list[tuple[dict, list[datetime]]]:
    """Свободные окна под переобувку легкового (самая частая работа) по периодам суток."""
    cfg = repo.cfg
    minutes = cfg.duration("season", "car")
    win = repo.window(day)
    out = []
    for p in cfg.periods:
        ts = [t for t, _ in sch.free_slots(cfg, win, minutes, day, now, p)]
        if ts:
            out.append((p, ts[:limit_per_period]))
    return out


def walkin(repo: Repo) -> dict:
    n = repo.queue()
    return {"ahead": n, "wait_min": sch.walkin_wait(repo.cfg, n)}


def tomorrow(repo: Repo):
    return repo.cfg.now().date() + timedelta(days=1)
