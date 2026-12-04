"""Тексты бота (HTML). Коротко: 2-3 строки на сообщение, кроме чека с расшифровкой цены."""
from __future__ import annotations

from datetime import date, datetime
from html import escape as e

from . import pricing
from .config import Config
from .schedule import Booking, Change

WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
          "октября", "ноября", "декабря"]


def hm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def day_label(d: date, today: date) -> str:
    if d == today:
        return "сегодня"
    if (d - today).days == 1:
        return "завтра"
    return f"{WD[d.weekday()]}, {d.day} {MONTHS[d.month - 1]}"


def when(b: Booking, today: date) -> str:
    return f"{day_label(b.start.date(), today)} в {hm(b.start)}"


def plural(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return few
    return many


def addr(cfg: Config) -> str:
    b = cfg.business
    return f"{b['address']} ({b['district']})"


def booking_label(cfg: Config, b: Booking) -> str:
    return pricing.label(cfg, b.vehicle, b.radius, b.job)


# ---------- клиент ----------
def welcome(cfg: Config) -> str:
    return (f"🛞 <b>{e(cfg.name)}</b> · круглосуточно\n"
            "Цена - до начала работ. Запись на точное время.")


def contacts(cfg: Config) -> str:
    b = cfg.business
    return (f"📍 {e(addr(cfg))}\n🕒 {e(b['hours_text'])}\n📞 {e(b['phone'])}\n"
            f"<a href=\"{b['maps']['google']}\">Google Карты</a> · <a href=\"{b['maps']['yandex']}\">Яндекс Карты</a>")


def ask_vehicle() -> str:
    return "🧮 <b>Расчёт цены</b>\nКакая машина?"


def ask_radius(cfg: Config, vehicle: str) -> str:
    v = cfg.vehicles[vehicle]
    return f"{v['emoji']} {e(v['name'])}\nРадиус дисков?"


def ask_job(cfg: Config, vehicle: str, radius: int) -> str:
    return f"{e(cfg.vehicles[vehicle]['name'])} R{radius}\nЧто делаем?"


def ask_options(cfg: Config, vehicle: str, radius: int, job: str) -> str:
    return f"{e(pricing.label(cfg, vehicle, radius, job))}\nЕсть что-то из этого? Отметьте и нажмите «Готово»."


def quote_card(cfg: Config, q: dict) -> str:
    out = [f"🧾 <b>{e(pricing.label(cfg, q['vehicle'], q['radius'], q['job']))}</b>"]
    for i, ln in enumerate(q["lines"]):
        out.append(f"{'' if i == 0 else '+ '}{e(ln['name'])} - {pricing.money(ln['price'])}")
    out.append(f"<b>Итого: {pricing.money(q['total'])}</b> · ~{q['duration']} мин")
    out.append("✅ Входит: " + e(" · ".join(q["included"])))
    out.append("➖ Не входит: " + e(" · ".join(q["excluded"])))
    out.append(f"<i>{e(cfg.raw['price_note'])}</i>")
    return "\n".join(out)


def ask_day(cfg: Config, q: dict) -> str:
    return f"🗓 {e(pricing.label(cfg, q['vehicle'], q['radius'], q['job']))} · {pricing.money(q['total'])}\nКакой день? Работаем 24/7."


def ask_period(d: date, today: date) -> str:
    return f"Время суток на {day_label(d, today)}?"


def ask_slot(d: date, today: date) -> str:
    return f"Свободное время на {day_label(d, today)}.\nПост подберём сами."


def no_slots() -> str:
    return "Свободных окон нет. Выберите другое время."


def confirm(cfg: Config, q: dict, start: datetime, today: date) -> str:
    return (f"<b>Проверьте запись</b>\n🕒 {day_label(start.date(), today)} в {hm(start)}\n"
            f"🧾 {e(pricing.label(cfg, q['vehicle'], q['radius'], q['job']))}: <b>{pricing.money(q['total'])}</b>")


def booked(cfg: Config, b: Booking, today: date) -> str:
    fixed = "цена зафиксирована" if b.price is not None else "цену мастер назовёт до начала"
    return (f"✅ Записали: <b>{when(b, today)}</b>, {e(cfg.post_name(b.post_id))}\n"
            f"📍 {e(addr(cfg))}\n"
            f"🧾 {e(booking_label(cfg, b))}: <b>{pricing.money(b.price)}</b> - {fixed}\n"
            f"{e(cfg.raw['guarantee'])}")


def reminder(cfg: Config, b: Booking, offset: int, today: date) -> str:
    head = "Через час" if offset <= 60 else day_label(b.start.date(), today).capitalize()
    return (f"⏰ {head} ждём вас: <b>{hm(b.start)}</b>, {e(cfg.post_name(b.post_id))}\n"
            f"🧾 {e(booking_label(cfg, b))} · {pricing.money(b.price)}\n"
            f"📍 {e(addr(cfg))}")


def late_ok(b: Booking) -> str:
    return f"👌 Ждём к <b>{hm(b.start)}</b>. Очередь пересчитали, пост за вами."


def shifted(cfg: Config, b: Booking, ch: Change) -> str:
    if ch.moved_post and ch.shifted_min == 0:
        return f"ℹ️ Ваше время не меняется: <b>{hm(b.start)}</b>.\nПримем на «{e(cfg.post_name(b.post_id))}»."
    return (f"ℹ️ Можно чуть позже: к <b>{hm(b.start)}</b> вместо {hm(ch.old_start)}.\n"
            "Клиент перед вами задерживается. Неудобно - перенесите.")


def early(cfg: Config, b: Booking) -> str:
    return (f"🟢 Пост освободился. Можно чуть раньше: к <b>{hm(b.offer_start)}</b> вместо {hm(b.start)}.\n"
            "Успеваете?")


def early_ok(b: Booking) -> str:
    return f"✅ Ждём к <b>{hm(b.start)}</b>."


def early_no() -> str:
    return "Хорошо, остаётся прежнее время."


def extra_offer(cfg: Config, b: Booking, idx: int) -> str:
    x = b.extras[idx]
    new_total = None if b.total is None or x["price"] is None else b.total + int(x["price"])
    tail = f" Итог станет {new_total} BYN." if new_total is not None else ""
    return (f"🔧 <b>Мастер предлагает доп. работу</b>\n{e(x['name'])} - <b>{pricing.money(x['price'])}</b>\n"
            f"Без вашего согласия не делаем.{tail}")


def extra_answer(decision: str) -> str:
    return "✅ Согласовано. Мастер продолжает." if decision == "approved" else "👌 Не делаем. Цена прежняя."


def receipt(cfg: Config, b: Booking) -> str:
    parts = [f"{e(cfg.jobs[b.job]['short'])} {pricing.money(b.price)}"]
    parts += [f"{e(x['name'])} {pricing.money(x['price'])}" for x in b.approved_extras]
    return " + ".join(parts) + f" = <b>{pricing.money(b.total)}</b>"


def status_msg(cfg: Config, b: Booking, status: str) -> str:
    if status == "in_work":
        return f"🔧 <b>Машина в работе</b> · {e(cfg.post_name(b.post_id))}\nЦена зафиксирована: {pricing.money(b.price)}."
    return f"✅ <b>Готово!</b> Можно забирать.\n🧾 {receipt(cfg, b)}\nНичего сверх согласованного."


def walkin(cfg: Config, ahead: int, wait: int) -> str:
    if ahead <= 0:
        return f"🟢 <b>Сейчас свободно</b> - можно подъезжать.\n📍 {e(addr(cfg))}"
    return (f"🚗 Сейчас перед вами <b>{ahead} {plural(ahead, 'машина', 'машины', 'машин')}, ~{wait} мин</b>.\n"
            "Очередь обновляет мастер. Без ожидания - запишитесь на время.")


def my_list_empty() -> str:
    return "Записей пока нет."


def booking_card(cfg: Config, b: Booking, today: date) -> str:
    st = next(s for s in cfg.raw["statuses"] if s["id"] == b.status) if b.status != "cancelled" else {"emoji": "❌", "title": "Отменена"}
    return (f"{st['emoji']} <b>{when(b, today)}</b> · {e(cfg.post_name(b.post_id))} · {e(st['title'])}\n"
            f"🧾 {e(booking_label(cfg, b))}: {pricing.money(b.total)}\nКод: <code>{b.code}</code>")


def sub_state(on: bool) -> str:
    return ("🔔 Подписка включена: напишем, когда в сезон появятся свободные окна." if on
            else "🔕 Подписка выключена.")


# ---------- мастер ----------
def _who(b: Booking) -> str:
    return " · ".join(x for x in (b.name, b.phone) if x)


def admin_new(cfg: Config, b: Booking, today: date) -> str:
    src = {"web": "с сайта", "admin": "по телефону"}.get(b.source, "из бота")
    return (f"🆕 Запись {src}: <b>{when(b, today)}</b>, {e(cfg.post_name(b.post_id))}\n"
            f"{e(booking_label(cfg, b))} · {pricing.money(b.price)}\n{e(_who(b))}")


def admin_late(cfg: Config, b: Booking, minutes: int, changes: list[Change]) -> str:
    out = f"⏱ {e(b.name or 'Клиент')} опаздывает на {minutes} мин → {hm(b.start)}"
    for c in changes:
        out += f"\n↪ #{c.booking_id}: {hm(c.old_start)} → {hm(c.new_start)}" + (" (другой пост)" if c.moved_post else "")
    return out


def admin_resched(cfg: Config, b: Booking, today: date) -> str:
    return f"🔁 {e(b.name or 'Клиент')} перенёс запись: <b>{when(b, today)}</b>, {e(cfg.post_name(b.post_id))}"


def admin_cancel(cfg: Config, b: Booking, today: date) -> str:
    return f"❌ {e(b.name or 'Клиент')} отменил запись {when(b, today)}"


def admin_extra(b: Booking, idx: int) -> str:
    x = b.extras[idx]
    if x["status"] == "approved":
        return f"✅ Клиент согласовал: {e(x['name'])} - {pricing.money(x['price'])}. Итог {pricing.money(b.total)}."
    return f"✖️ Клиент отказался: {e(x['name'])}. Не делаем, цена {pricing.money(b.total)}."


def admin_extra_sent(b: Booking, idx: int) -> str:
    x = b.extras[idx]
    return f"📨 Отправили клиенту: {e(x['name'])} - {pricing.money(x['price'])}. Ждём ответ."


def admin_board(cfg: Config, bs: list[Booking], d: date, today: date, load: dict[str, int]) -> str:
    head = f"📋 <b>{day_label(d, today).capitalize()}</b> · " + " · ".join(
        f"{e(cfg.post_name(p))} {load[p]}%" for p in cfg.post_ids)
    lines = [head]
    icon = {"booked": "🗓", "in_work": "🔧", "done": "✅"}
    for pid in cfg.post_ids:
        rows = [b for b in bs if b.post_id == pid and b.status != "cancelled"]
        lines.append(f"\n<b>{e(cfg.post_name(pid))}</b>")
        if not rows:
            lines.append("свободно")
        for b in rows:
            lines.append(f"{icon.get(b.status, '')} {hm(b.start)}-{hm(b.end)} {e(booking_label(cfg, b))} · {pricing.money(b.total)}")
    return "\n".join(lines)


def admin_card(cfg: Config, b: Booking, today: date) -> str:
    st = next((s["title"] for s in cfg.raw["statuses"] if s["id"] == b.status), b.status)
    out = [f"<b>#{b.id} · {when(b, today)}</b> · {e(cfg.post_name(b.post_id))} · {e(st)}",
           f"{e(booking_label(cfg, b))} · {e(_who(b))}"]
    out += [f"{'' if i == 0 else '+ '}{e(ln['name'])} - {pricing.money(ln['price'])}" for i, ln in enumerate(b.lines)]
    mark = {"pending": "⏳", "approved": "✅", "declined": "✖️"}
    out += [f"{mark[x['status']]} {e(x['name'])} - {pricing.money(x['price'])}" for x in b.extras]
    out.append(f"<b>Итого: {pricing.money(b.total)}</b>")
    return "\n".join(out)


def ask_extra_custom() -> str:
    return "Напишите работу и цену одной строкой:\n<i>Замена вентиля, 4</i>"


def queue_admin(cfg: Config, n: int, wait: int) -> str:
    return f"🚗 Живая очередь без записи: <b>{n}</b> (~{wait} мин)\nКлиенты видят это в боте и на сайте."


def broadcast_text(cfg: Config, d: date, today: date, windows) -> str:
    out = [f"📣 <b>Сезон переобувки: свободные окна на {day_label(d, today)}</b>"]
    for p, ts in windows:
        out.append(f"{e(p['name'])}: " + ", ".join(hm(t) for t in ts))
    if not windows:
        out.append("Окон нет - всё занято.")
    out.append("Цена - до начала работ. Записаться: /start")
    return "\n".join(out)
