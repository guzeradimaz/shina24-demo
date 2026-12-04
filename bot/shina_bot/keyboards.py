"""Инлайн-клавиатуры. callback_data короткие: префикс:аргументы."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from aiogram.types import (InlineKeyboardButton as B, InlineKeyboardMarkup as M, KeyboardButton,
                           ReplyKeyboardMarkup, ReplyKeyboardRemove)

from . import pricing
from .config import Config
from .schedule import Booking
from .texts import WD, day_label, hm

REMOVE = ReplyKeyboardRemove()
MENU = [B(text="‹ Меню", callback_data="menu")]


def _rows(btns: list[B], n: int) -> list[list[B]]:
    return [btns[i:i + n] for i in range(0, len(btns), n)]


def main_menu(subscribed: bool = False) -> M:
    return M(inline_keyboard=[
        [B(text="🧮 Рассчитать цену", callback_data="calc"), B(text="🗓 Записаться", callback_data="book")],
        [B(text="🚗 Без записи сейчас", callback_data="walkin")],
        [B(text="📋 Мои записи", callback_data="my"), B(text="📍 Как доехать", callback_data="contacts")],
        [B(text="🔕 Не писать об окнах" if subscribed else "🔔 Сообщать о свободных окнах", callback_data="sub")],
    ])


def back_menu() -> M:
    return M(inline_keyboard=[MENU])


def vehicles(cfg: Config) -> M:
    btns = [B(text=f"{v['emoji']} {v['name']}", callback_data=f"veh:{v['id']}") for v in cfg.raw["vehicles"]]
    return M(inline_keyboard=_rows(btns, 2) + [MENU])


def radii(cfg: Config, vehicle: str) -> M:
    btns = [B(text=f"R{r}", callback_data=f"rad:{r}") for r in pricing.radii_for(cfg, vehicle)]
    return M(inline_keyboard=_rows(btns, 5) + [[B(text="‹ Тип авто", callback_data="calc")]])


def jobs(cfg: Config, vehicle: str, radius: int) -> M:
    btns = []
    for j in cfg.raw["jobs"]:
        p = pricing.base_price(cfg, j["id"], vehicle, radius)
        if p is None and j["price"] is not None:
            continue  # нет в прайсе для этого радиуса
        btns.append(B(text=f"{j['short']} · {pricing.money(p)}" if p is not None else f"{j['short']} · уточняется",
                      callback_data=f"job:{j['id']}"))
    return M(inline_keyboard=_rows(btns, 1) + [[B(text="‹ Радиус", callback_data=f"veh:{vehicle}")]])


def options(cfg: Config, job: str, chosen: list[str]) -> M:
    rows = [[B(text=("☑️ " if o["id"] in chosen else "◻️ ") + f"{o['name']} +{o['add'][job]} BYN",
               callback_data=f"opt:{o['id']}")] for o in pricing.options_for(cfg, job)]
    return M(inline_keyboard=rows + [[B(text="Готово →", callback_data="opt:done")]])


def quote(q: dict) -> M:
    return M(inline_keyboard=[
        [B(text=f"🗓 Записаться за {pricing.money(q['total'])}", callback_data="book")],
        [B(text="🔁 Пересчитать", callback_data="calc"), *MENU],
    ])


def days(cfg: Config, today: date, prefix: str = "day") -> M:
    btns = []
    for i in range(cfg.booking_days):
        d = today + timedelta(days=i)
        label = day_label(d, today).capitalize() if i < 2 else f"{WD[d.weekday()]} {d.day:02d}.{d.month:02d}"
        btns.append(B(text=label, callback_data=f"{prefix}:{d:%Y%m%d}"))
    return M(inline_keyboard=_rows(btns, 3) + [MENU])


def periods(cfg: Config, d: date, counts: dict[str, int], prefix: str = "per", back: str = "book") -> M:
    btns = [B(text=f"{p['name']} {p['from']}-{p['to']} · {counts.get(p['id'], 0)}", callback_data=f"{prefix}:{d:%Y%m%d}:{p['id']}")
            for p in cfg.periods if counts.get(p["id"])]
    return M(inline_keyboard=_rows(btns, 2) + [[B(text="‹ Другой день", callback_data=back)]])


def slots(times: list[datetime], prefix: str = "slot", back: str = "book") -> M:
    btns = [B(text=hm(t), callback_data=f"{prefix}:{t:%Y%m%d%H%M}") for t in times[:24]]
    return M(inline_keyboard=_rows(btns, 4) + [[B(text="‹ Другое время", callback_data=back)]])


def confirm() -> M:
    return M(inline_keyboard=[[B(text="✅ Записаться", callback_data="bk:ok")],
                              [B(text="‹ Другое время", callback_data="book")]])


def phone_request() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📞 Отправить номер", request_contact=True)],
                                         [KeyboardButton(text="Пропустить")]],
                               resize_keyboard=True, one_time_keyboard=True)


def walkin() -> M:
    return M(inline_keyboard=[[B(text="🔄 Обновить", callback_data="walkin"), B(text="🗓 Записаться", callback_data="book")],
                              MENU])


def reminder(b: Booking, late_min: int = 15) -> M:
    return M(inline_keyboard=[
        [B(text="🚗 Еду", callback_data=f"go:{b.id}"), B(text=f"⏱ Опаздываю", callback_data=f"late:{b.id}:{late_min}")],
        [B(text="🔁 Перенести", callback_data=f"rs:{b.id}")],
    ])


def early(b: Booking) -> M:
    return M(inline_keyboard=[[B(text=f"✅ Приеду к {hm(b.offer_start)}", callback_data=f"ea:{b.id}"),
                               B(text="Оставить", callback_data=f"en:{b.id}")]])


def shifted(b: Booking) -> M:
    return M(inline_keyboard=[[B(text="👌 Ок", callback_data="noop"), B(text="🔁 Перенести", callback_data=f"rs:{b.id}")]])


def extra(b: Booking, idx: int) -> M:
    return M(inline_keyboard=[[B(text="✅ Согласовать", callback_data=f"xa:{b.id}:{idx}"),
                               B(text="✖️ Отказаться", callback_data=f"xd:{b.id}:{idx}")]])


def my_list(cfg: Config, bs: list[Booking], today: date) -> M:
    rows = [[B(text=f"{day_label(b.start.date(), today)} {hm(b.start)} · {cfg.jobs[b.job]['short']}",
               callback_data=f"mb:{b.id}")] for b in bs]
    return M(inline_keyboard=rows + [MENU])


def my_card(b: Booking) -> M:
    rows = []
    if b.status == "booked":
        rows.append([B(text="⏱ Опаздываю", callback_data=f"late:{b.id}:15"), B(text="🔁 Перенести", callback_data=f"rs:{b.id}")])
        rows.append([B(text="❌ Отменить", callback_data=f"cx:{b.id}")])
    rows.append([B(text="‹ Мои записи", callback_data="my")])
    return M(inline_keyboard=rows)


# ---------- мастер ----------
def admin_menu() -> M:
    return M(inline_keyboard=[
        [B(text="📋 Посты сегодня", callback_data="adm:today"), B(text="Завтра", callback_data="adm:tomorrow")],
        [B(text="🚗 Живая очередь", callback_data="adm:q"), B(text="📣 Окна на завтра", callback_data="adm:bc")],
    ])


def admin_day(cfg: Config, bs: list[Booking]) -> M:
    rows = [[B(text=f"{hm(b.start)} · {pricing.label(cfg, b.vehicle, b.radius, b.job)}"[:60], callback_data=f"adm:b:{b.id}")]
            for b in bs if b.status != "cancelled"]
    return M(inline_keyboard=rows[:24] + [[B(text="‹ Панель", callback_data="adm:menu")]])


def admin_card(b: Booking) -> M:
    rows = []
    if b.status == "booked":
        rows.append([B(text="🔧 В работе", callback_data=f"aw:{b.id}"), B(text="✅ Готово", callback_data=f"af:{b.id}")])
        rows.append([B(text="⏱ Опаздывает 15 мин", callback_data=f"alate:{b.id}:15")])
    elif b.status == "in_work":
        rows.append([B(text="✅ Готово", callback_data=f"af:{b.id}")])
    if b.status in ("booked", "in_work"):
        rows.insert(0, [B(text="➕ Предложить доп. работу", callback_data=f"ax:{b.id}")])
    rows.append([B(text="‹ Посты", callback_data="adm:today")])
    return M(inline_keyboard=rows)


def admin_extras(cfg: Config, b: Booking) -> M:
    rows = []
    for x in cfg.raw["extras"]:
        name, price = pricing.extra_price(cfg, x["id"], b.vehicle, b.radius)
        rows.append([B(text=f"{name} · {pricing.money(price)}", callback_data=f"axp:{b.id}:{x['id']}")])
    rows.append([B(text="✍️ Своя работа и цена", callback_data=f"axc:{b.id}")])
    rows.append([B(text="‹ Карточка", callback_data=f"adm:b:{b.id}")])
    return M(inline_keyboard=rows)


def admin_queue() -> M:
    return M(inline_keyboard=[[B(text="➖", callback_data="q:-"), B(text="➕", callback_data="q:+"),
                               B(text="0", callback_data="q:0")],
                              [B(text="‹ Панель", callback_data="adm:menu")]])


def admin_broadcast(n: int) -> M:
    return M(inline_keyboard=[[B(text=f"📣 Отправить подписчикам ({n})", callback_data="bc:send")],
                              [B(text="‹ Панель", callback_data="adm:menu")]])
