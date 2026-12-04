"""Расписание постов 24/7: свободные 30-минутные окна по числу постов (в т.ч. через полночь),
сдвиг очереди при опоздании, «можно чуть раньше/позже», живая очередь без записи.

Чистые функции над списком Booking, без БД и Telegram. Время - местное, без tzinfo.
Записи передаются окном вокруг дня (вчера..послезавтра), чтобы ловить пересечение полуночи.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .config import Config

ACTIVE = ("booked", "in_work")  # занимают пост


@dataclass
class Booking:
    id: int
    post_id: str
    job: str
    vehicle: str
    radius: int
    start: datetime
    duration: int
    options: list[str] = field(default_factory=list)
    price: int | None = None  # зафиксированная цена (None = уточняется)
    lines: list[dict] = field(default_factory=list)  # расшифровка на момент записи
    extras: list[dict] = field(default_factory=list)  # [{name, price, status: pending|approved|declined}]
    status: str = "booked"  # booked | in_work | done | cancelled
    user_id: int | None = None
    name: str = ""
    phone: str = ""
    source: str = "tg"
    reminders_sent: list[int] = field(default_factory=list)
    offer_start: datetime | None = None  # действующее предложение «можно раньше»
    offer_post: str | None = None
    code: str = ""

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.duration)

    @property
    def active(self) -> bool:
        return self.status in ACTIVE

    @property
    def approved_extras(self) -> list[dict]:
        return [x for x in self.extras if x.get("status") == "approved"]

    @property
    def total(self) -> int | None:
        if self.price is None:
            return None
        return self.price + sum(int(x["price"] or 0) for x in self.approved_extras)


@dataclass
class Change:
    booking_id: int
    old_start: datetime
    new_start: datetime
    old_post: str
    new_post: str

    @property
    def shifted_min(self) -> int:
        return int((self.new_start - self.old_start).total_seconds() // 60)

    @property
    def moved_post(self) -> bool:
        return self.old_post != self.new_post


@dataclass
class EarlyOffer:
    booking_id: int
    old_start: datetime
    new_start: datetime
    post_id: str


def _overlap(a0, a1, b0, b1) -> bool:
    return a0 < b1 and b0 < a1


def post_is_free(bookings: list[Booking], post_id: str, start: datetime, minutes: int,
                 ignore: int | None = None) -> bool:
    end = start + timedelta(minutes=minutes)
    return not any(
        b.id != ignore and b.post_id == post_id and b.active and _overlap(start, end, b.start, b.end)
        for b in bookings
    )


def pick_post(cfg: Config, bookings: list[Booking], start: datetime, minutes: int,
              ignore: int | None = None) -> str | None:
    return next((pid for pid in cfg.post_ids if post_is_free(bookings, pid, start, minutes, ignore)), None)


def free_slots(cfg: Config, bookings: list[Booking], minutes: int, day: date,
               now: datetime | None = None, period: dict | None = None) -> list[tuple[datetime, str]]:
    """Свободные начала окон за сутки (00:00-23:30, работаем 24/7). Окно может заканчиваться
    уже завтра: 23:30 + 90 мин проверяется по записям следующих суток."""
    now = now or cfg.now()
    earliest = now + timedelta(minutes=cfg.min_lead)
    t = datetime.combine(day, datetime.min.time())
    last = t + timedelta(days=1)
    if period:
        a, b = period["from"], period["to"]
        t = t + timedelta(hours=int(a[:2]), minutes=int(a[3:]))
        last = datetime.combine(day, datetime.min.time()) + timedelta(hours=int(b[:2]), minutes=int(b[3:]))
    out = []
    step = timedelta(minutes=cfg.step)
    while t < last:
        if t >= earliest:
            pid = pick_post(cfg, bookings, t, minutes)
            if pid:
                out.append((t, pid))
        t += step
    return out


def day_load(cfg: Config, bookings: list[Booking], day: date) -> dict[str, int]:
    """Загрузка постов за сутки, % от 24 часов (учитывается только часть записи внутри суток)."""
    a = datetime.combine(day, datetime.min.time())
    b = a + timedelta(days=1)
    out = {}
    for pid in cfg.post_ids:
        busy = 0.0
        for x in bookings:
            if x.post_id == pid and x.active:
                s, e = max(x.start, a), min(x.end, b)
                if e > s:
                    busy += (e - s).total_seconds() / 60
        out[pid] = round(100 * busy / 1440)
    return out


def _cascade(cfg: Config, bookings: list[Booking], moved: Booking, changes: list[Change], since: datetime) -> None:
    """Расталкиваем следующие записи на посту `moved`: сначала пробуем другой свободный пост
    на то же время, иначе сдвигаем на конец предыдущей. По цепочке."""
    prev = moved
    followers = sorted(
        (b for b in bookings if b.id != moved.id and b.post_id == moved.post_id
         and b.status == "booked" and b.start >= since),
        key=lambda b: b.start,
    )
    for b in followers:
        if b.start >= prev.end:
            break
        old_start, old_post = b.start, b.post_id
        alt = next((pid for pid in cfg.post_ids
                    if pid != b.post_id and post_is_free(bookings, pid, b.start, b.duration, ignore=b.id)), None)
        if alt:
            b.post_id = alt
            changes.append(Change(b.id, old_start, b.start, old_post, alt))
            continue
        b.start = prev.end
        changes.append(Change(b.id, old_start, b.start, old_post, b.post_id))
        prev = b


def apply_late(cfg: Config, bookings: list[Booking], booking_id: int, minutes: int) -> list[Change]:
    """Клиент опаздывает: его запись сдвигается, очередь пересчитывается. Первый элемент - он сам."""
    b = next(x for x in bookings if x.id == booking_id)
    old = b.start
    b.start = b.start + timedelta(minutes=minutes)
    changes = [Change(b.id, old, b.start, b.post_id, b.post_id)]
    _cascade(cfg, bookings, b, changes, since=old)
    return changes


def _round_up(t: datetime, step: int) -> datetime:
    mins = t.hour * 60 + t.minute
    return t + timedelta(minutes=(-mins) % step)


def early_offer(cfg: Config, bookings: list[Booking], post_id: str, free_from: datetime,
                now: datetime | None = None) -> EarlyOffer | None:
    """Пост свободен с `free_from`: следующему клиенту на посту (в пределах 12 часов)
    предлагаем приехать раньше, если выигрыш не меньше early_notice_min."""
    now = now or cfg.now()
    free_from = _round_up(max(free_from, now), cfg.step)
    horizon = free_from + timedelta(hours=12)
    nxt = sorted((b for b in bookings if b.post_id == post_id and b.status == "booked"
                  and free_from <= b.start < horizon), key=lambda b: b.start)
    if not nxt:
        return None
    b = nxt[0]
    ends = [x.end for x in bookings if x.post_id == post_id and x.active and free_from < x.end <= b.start]
    gap = max([free_from] + ends)
    if (b.start - gap) < timedelta(minutes=cfg.early_notice):
        return None
    if not post_is_free(bookings, post_id, gap, b.duration, ignore=b.id):
        return None
    return EarlyOffer(b.id, b.start, gap, post_id)


def reschedule(cfg: Config, bookings: list[Booking], booking_id: int, new_start: datetime,
               now: datetime | None = None) -> tuple[Change, EarlyOffer | None]:
    b = next(x for x in bookings if x.id == booking_id)
    pid = pick_post(cfg, bookings, new_start, b.duration, ignore=b.id)
    if not pid:
        raise ValueError("slot is busy")
    old_start, old_post = b.start, b.post_id
    b.start, b.post_id = new_start, pid
    offer = early_offer(cfg, bookings, old_post, old_start, now)
    return Change(b.id, old_start, new_start, old_post, pid), offer


def cancel(cfg: Config, bookings: list[Booking], booking_id: int, now: datetime | None = None) -> EarlyOffer | None:
    b = next(x for x in bookings if x.id == booking_id)
    b.status = "cancelled"
    return early_offer(cfg, bookings, b.post_id, b.start, now)


def finish(cfg: Config, bookings: list[Booking], booking_id: int, at: datetime) -> EarlyOffer | None:
    """Мастер нажал «Готово»: если раньше плана - следующему на посту предлагаем приехать раньше."""
    b = next(x for x in bookings if x.id == booking_id)
    b.status = "done"
    if at >= b.end:
        return None
    return early_offer(cfg, bookings, b.post_id, at, now=at)


def accept_early(bookings: list[Booking], offer: EarlyOffer) -> Change:
    b = next(x for x in bookings if x.id == offer.booking_id)
    if not post_is_free(bookings, offer.post_id, offer.new_start, b.duration, ignore=b.id):
        raise ValueError("slot is busy")
    ch = Change(b.id, b.start, offer.new_start, b.post_id, offer.post_id)
    b.start, b.post_id = offer.new_start, offer.post_id
    return ch


def due_reminder(start: datetime, now: datetime, offsets: list[int], sent: list[int]) -> int | None:
    left = (start - now).total_seconds() / 60
    if left <= 0:
        return None
    due = [o for o in offsets if left <= o and o not in sent and all(x > o for x in sent)]
    return min(due) if due else None


def passed_reminders(start: datetime, now: datetime, offsets: list[int]) -> list[int]:
    left = (start - now).total_seconds() / 60
    return sorted(o for o in offsets if left <= o)


def walkin_wait(cfg: Config, cars_ahead: int) -> int:
    """Ожидание без записи: машин перед вами × минут на машину (с запасом, вверх до 5 мин)."""
    per = int(cfg.raw["walkin"]["min_per_car"])
    if cars_ahead <= 0:
        return 0
    return int(math.ceil(cars_ahead * per / 5) * 5)
