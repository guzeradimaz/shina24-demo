"""Клиент: калькулятор цены → запись с зафиксированной ценой, «без записи сейчас», мои записи,
напоминание (Еду / Опаздываю / Перенести), «можно раньше», согласование доп. работ, подписка."""
from __future__ import annotations

from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import keyboards as kb
from .. import ops, pricing, texts
from .. import schedule as sch
from ..config import Config
from ..db import Repo
from ..notifier import deliver
from ..states import BookFlow
from .common import edit_or_send, parse_d, parse_dt

router = Router(name="client")


def _mine(cfg: Config, b, user_id: int) -> bool:
    return b is not None and (b.user_id == user_id or cfg.is_admin(user_id))


async def _quote(state: FSMContext, cfg: Config) -> dict | None:
    d = await state.get_data()
    if not (d.get("veh") and d.get("rad") and d.get("job")):
        return None
    return pricing.quote(cfg, d["veh"], int(d["rad"]), d["job"], d.get("opts", []))


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(m: Message, cfg: Config, repo: Repo, state: FSMContext):
    await state.clear()
    await m.answer(texts.welcome(cfg), reply_markup=kb.main_menu(repo.is_subscribed(m.from_user.id)))


@router.callback_query(F.data == "menu")
async def menu(cb: CallbackQuery, cfg: Config, repo: Repo, state: FSMContext):
    await state.set_state(None)
    await edit_or_send(cb, texts.welcome(cfg), kb.main_menu(repo.is_subscribed(cb.from_user.id)))
    await cb.answer()


@router.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery):
    await cb.answer("👌")


@router.callback_query(F.data == "contacts")
async def contacts(cb: CallbackQuery, cfg: Config):
    await edit_or_send(cb, texts.contacts(cfg), kb.back_menu())
    await cb.answer()


@router.callback_query(F.data == "sub")
async def subscribe(cb: CallbackQuery, cfg: Config, repo: Repo):
    on = not repo.is_subscribed(cb.from_user.id)
    repo.subscribe(cb.from_user.id, cb.from_user.full_name or "", on)
    await edit_or_send(cb, texts.sub_state(on), kb.main_menu(on))
    await cb.answer()


# ---------- калькулятор ----------
@router.message(Command("price"))
async def calc_cmd(m: Message, cfg: Config, state: FSMContext):
    await state.update_data(veh=None, rad=None, job=None, opts=[])
    await m.answer(texts.ask_vehicle(), reply_markup=kb.vehicles(cfg))


@router.callback_query(F.data == "calc")
async def calc(cb: CallbackQuery, cfg: Config, state: FSMContext):
    await state.update_data(veh=None, rad=None, job=None, opts=[])
    await edit_or_send(cb, texts.ask_vehicle(), kb.vehicles(cfg))
    await cb.answer()


@router.callback_query(F.data.startswith("veh:"))
async def pick_vehicle(cb: CallbackQuery, cfg: Config, state: FSMContext):
    v = cb.data.split(":")[1]
    if v not in cfg.vehicles:
        return await cb.answer()
    await state.update_data(veh=v, rad=None, job=None, opts=[])
    await edit_or_send(cb, texts.ask_radius(cfg, v), kb.radii(cfg, v))
    await cb.answer()


@router.callback_query(F.data.startswith("rad:"))
async def pick_radius(cb: CallbackQuery, cfg: Config, state: FSMContext):
    d = await state.get_data()
    if not d.get("veh"):
        return await calc(cb, cfg, state)
    r = int(cb.data.split(":")[1])
    await state.update_data(rad=r, job=None, opts=[])
    await edit_or_send(cb, texts.ask_job(cfg, d["veh"], r), kb.jobs(cfg, d["veh"], r))
    await cb.answer()


@router.callback_query(F.data.startswith("job:"))
async def pick_job(cb: CallbackQuery, cfg: Config, state: FSMContext):
    d = await state.get_data()
    job = cb.data.split(":")[1]
    if not d.get("rad") or job not in cfg.jobs:
        return await calc(cb, cfg, state)
    await state.update_data(job=job, opts=[])
    if pricing.options_for(cfg, job):
        await edit_or_send(cb, texts.ask_options(cfg, d["veh"], int(d["rad"]), job), kb.options(cfg, job, []))
    else:
        q = await _quote(state, cfg)
        await edit_or_send(cb, texts.quote_card(cfg, q), kb.quote(q))
    await cb.answer()


@router.callback_query(F.data.startswith("opt:"))
async def toggle_option(cb: CallbackQuery, cfg: Config, state: FSMContext):
    d = await state.get_data()
    if not d.get("job"):
        return await calc(cb, cfg, state)
    oid = cb.data.split(":")[1]
    if oid == "done":
        q = await _quote(state, cfg)
        await edit_or_send(cb, texts.quote_card(cfg, q), kb.quote(q))
        return await cb.answer()
    opts = list(d.get("opts") or [])
    opts.remove(oid) if oid in opts else opts.append(oid)
    await state.update_data(opts=opts)
    await edit_or_send(cb, texts.ask_options(cfg, d["veh"], int(d["rad"]), d["job"]), kb.options(cfg, d["job"], opts))
    await cb.answer()


# ---------- запись ----------
@router.callback_query(F.data == "book")
async def book(cb: CallbackQuery, cfg: Config, state: FSMContext):
    q = await _quote(state, cfg)
    if not q:
        await state.update_data(veh=None, rad=None, job=None, opts=[])
        await edit_or_send(cb, "Сначала посчитаем цену - её и зафиксируем в записи.\n" + texts.ask_vehicle(), kb.vehicles(cfg))
        return await cb.answer()
    await edit_or_send(cb, texts.ask_day(cfg, q), kb.days(cfg, cfg.now().date()))
    await cb.answer()


def _period_counts(cfg: Config, repo: Repo, d, minutes: int, ignore: int | None = None) -> dict[str, int]:
    win = [x for x in repo.window(d) if x.id != ignore]
    return {p["id"]: len(sch.free_slots(cfg, win, minutes, d, cfg.now(), p)) for p in cfg.periods}


@router.callback_query(F.data.startswith("day:"))
async def pick_day(cb: CallbackQuery, cfg: Config, repo: Repo, state: FSMContext):
    q = await _quote(state, cfg)
    if not q:
        return await book(cb, cfg, state)
    d = parse_d(cb.data.split(":")[1])
    counts = _period_counts(cfg, repo, d, q["duration"])
    if not any(counts.values()):
        return await cb.answer(texts.no_slots(), show_alert=True)
    await edit_or_send(cb, texts.ask_period(d, cfg.now().date()), kb.periods(cfg, d, counts))
    await cb.answer()


@router.callback_query(F.data.startswith("per:"))
async def pick_period(cb: CallbackQuery, cfg: Config, repo: Repo, state: FSMContext):
    q = await _quote(state, cfg)
    if not q:
        return await book(cb, cfg, state)
    _, ds, pid = cb.data.split(":")
    d = parse_d(ds)
    period = next(p for p in cfg.periods if p["id"] == pid)
    times = [t for t, _ in sch.free_slots(cfg, repo.window(d), q["duration"], d, cfg.now(), period)]
    if not times:
        return await cb.answer(texts.no_slots(), show_alert=True)
    await edit_or_send(cb, texts.ask_slot(d, cfg.now().date()), kb.slots(times, back=f"day:{ds}"))
    await cb.answer()


@router.callback_query(F.data.startswith("slot:"))
async def pick_slot(cb: CallbackQuery, cfg: Config, state: FSMContext):
    q = await _quote(state, cfg)
    if not q:
        return await book(cb, cfg, state)
    start = parse_dt(cb.data.split(":")[1])
    await state.update_data(start=start.isoformat())
    await edit_or_send(cb, texts.confirm(cfg, q, start, cfg.now().date()), kb.confirm())
    await cb.answer()


@router.callback_query(F.data == "bk:ok")
async def confirm(cb: CallbackQuery, cfg: Config, repo: Repo, state: FSMContext, bot: Bot):
    data = await state.get_data()
    if not data.get("start"):
        return await book(cb, cfg, state)
    if not data.get("phone"):
        await state.set_state(BookFlow.phone)
        await cb.message.answer("📞 Номер для связи? Позвоним, только если что-то изменится.",
                                reply_markup=kb.phone_request())
        return await cb.answer()
    await _do_book(cb.message, cb.from_user, cfg, repo, state, bot)
    await cb.answer()


@router.message(BookFlow.phone)
async def got_phone(m: Message, cfg: Config, repo: Repo, state: FSMContext, bot: Bot):
    phone = m.contact.phone_number if m.contact else ("" if (m.text or "") == "Пропустить" else (m.text or "")[:20])
    await state.update_data(phone=phone or "-")
    await state.set_state(None)
    await _do_book(m, m.from_user, cfg, repo, state, bot)


async def _do_book(msg: Message, user, cfg: Config, repo: Repo, state: FSMContext, bot: Bot):
    d = await state.get_data()
    try:
        b, notes = ops.book(repo, d["veh"], int(d["rad"]), d["job"], d.get("opts", []),
                            datetime.fromisoformat(d["start"]), user_id=user.id, name=user.full_name or "Клиент",
                            phone="" if d.get("phone") == "-" else d.get("phone", ""))
    except ops.SlotBusy:
        await msg.answer("Это время только что заняли 😕 Выберите другое.", reply_markup=kb.REMOVE)
        await msg.answer(texts.ask_day(cfg, await _quote(state, cfg)), reply_markup=kb.days(cfg, cfg.now().date()))
        return
    await state.update_data(start=None)
    await msg.answer(texts.booked(cfg, b, cfg.now().date()), reply_markup=kb.REMOVE)
    await msg.answer("Что дальше?", reply_markup=kb.main_menu(repo.is_subscribed(user.id)))
    await deliver(bot, cfg, notes)


# ---------- без записи ----------
@router.message(Command("queue"))
async def walkin_cmd(m: Message, cfg: Config, repo: Repo):
    w = ops.walkin(repo)
    await m.answer(texts.walkin(cfg, w["ahead"], w["wait_min"]), reply_markup=kb.walkin())


@router.callback_query(F.data == "walkin")
async def walkin(cb: CallbackQuery, cfg: Config, repo: Repo):
    w = ops.walkin(repo)
    await edit_or_send(cb, texts.walkin(cfg, w["ahead"], w["wait_min"]), kb.walkin())
    await cb.answer("Обновлено")


# ---------- мои записи ----------
@router.message(Command("my"))
async def my_cmd(m: Message, cfg: Config, repo: Repo):
    bs = repo.of_user(m.from_user.id, cfg.now())
    await m.answer("Ваши записи:" if bs else texts.my_list_empty(), reply_markup=kb.my_list(cfg, bs, cfg.now().date()))


@router.callback_query(F.data == "my")
async def my(cb: CallbackQuery, cfg: Config, repo: Repo):
    bs = repo.of_user(cb.from_user.id, cfg.now())
    await edit_or_send(cb, "Ваши записи:" if bs else texts.my_list_empty(), kb.my_list(cfg, bs, cfg.now().date()))
    await cb.answer()


@router.callback_query(F.data.startswith("mb:"))
async def my_booking(cb: CallbackQuery, cfg: Config, repo: Repo):
    b = repo.get(int(cb.data.split(":")[1]))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer("Запись не найдена")
    await edit_or_send(cb, texts.booking_card(cfg, b, cfg.now().date()), kb.my_card(b))
    await cb.answer()


@router.callback_query(F.data.startswith("cx:"))
async def cancel(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    bid = int(cb.data.split(":")[1])
    b = repo.get(bid)
    if not _mine(cfg, b, cb.from_user.id) or b.status != "booked":
        return await cb.answer("Нельзя отменить")
    notes = ops.cancel(repo, bid, cfg.now())
    await edit_or_send(cb, "❌ Запись отменена.", kb.back_menu())
    await deliver(bot, cfg, notes)
    await cb.answer()


# ---------- напоминание: Еду / Опаздываю / Перенести ----------
@router.callback_query(F.data.startswith("go:"))
async def going(cb: CallbackQuery, cfg: Config, repo: Repo):
    b = repo.get(int(cb.data.split(":")[1]))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(f"👍 Ждём к {texts.hm(b.start)}. Пост за вами.")
    await cb.answer()


@router.callback_query(F.data.startswith("late:"))
async def late(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    _, bid, mins = cb.data.split(":")
    b = repo.get(int(bid))
    if not _mine(cfg, b, cb.from_user.id) or b.status != "booked":
        return await cb.answer("Запись уже не активна")
    notes = ops.late(repo, b.id, int(mins))
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(texts.late_ok(repo.get(b.id)))
    await deliver(bot, cfg, notes)
    await cb.answer()


@router.callback_query(F.data.startswith("rs:"))
async def resched_start(cb: CallbackQuery, cfg: Config, repo: Repo):
    b = repo.get(int(cb.data.split(":")[1]))
    if not _mine(cfg, b, cb.from_user.id) or b.status != "booked":
        return await cb.answer("Запись уже не активна")
    await cb.message.answer("🔁 На какой день перенести?", reply_markup=kb.days(cfg, cfg.now().date(), prefix=f"rsd:{b.id}"))
    await cb.answer()


@router.callback_query(F.data.startswith("rsd:"))
async def resched_day(cb: CallbackQuery, cfg: Config, repo: Repo):
    _, bid, ds = cb.data.split(":")
    b = repo.get(int(bid))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer()
    d = parse_d(ds)
    counts = _period_counts(cfg, repo, d, b.duration, ignore=b.id)
    if not any(counts.values()):
        return await cb.answer(texts.no_slots(), show_alert=True)
    await edit_or_send(cb, texts.ask_period(d, cfg.now().date()), kb.periods(cfg, d, counts, prefix=f"rsp:{b.id}", back=f"rs:{b.id}"))
    await cb.answer()


@router.callback_query(F.data.startswith("rsp:"))
async def resched_period(cb: CallbackQuery, cfg: Config, repo: Repo):
    _, bid, ds, pid = cb.data.split(":")
    b = repo.get(int(bid))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer()
    d = parse_d(ds)
    period = next(p for p in cfg.periods if p["id"] == pid)
    win = [x for x in repo.window(d) if x.id != b.id]
    times = [t for t, _ in sch.free_slots(cfg, win, b.duration, d, cfg.now(), period) if t != b.start]
    if not times:
        return await cb.answer(texts.no_slots(), show_alert=True)
    await edit_or_send(cb, texts.ask_slot(d, cfg.now().date()), kb.slots(times, prefix=f"rst:{b.id}", back=f"rsd:{b.id}:{ds}"))
    await cb.answer()


@router.callback_query(F.data.startswith("rst:"))
async def resched_slot(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    _, bid, ts = cb.data.split(":")
    b = repo.get(int(bid))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer()
    try:
        me, notes = ops.reschedule(repo, b.id, parse_dt(ts), cfg.now())
    except ops.SlotBusy:
        return await cb.answer("Это время уже заняли", show_alert=True)
    await edit_or_send(cb, "✅ Перенесли: <b>" + texts.when(me, cfg.now().date()) + "</b>. Цена та же.", kb.back_menu())
    await deliver(bot, cfg, notes)
    await cb.answer()


# ---------- «можно чуть раньше» ----------
@router.callback_query(F.data.startswith("ea:"))
async def early_yes(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    b = repo.get(int(cb.data.split(":")[1]))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer()
    try:
        me = ops.accept_early(repo, b.id)
    except ops.SlotBusy:
        await edit_or_send(cb, "Окно уже заняли, остаётся прежнее время.")
        return await cb.answer()
    await edit_or_send(cb, texts.early_ok(me))
    await deliver(bot, cfg, [ops.Notice("resched_admin", me, to_admins=True)])
    await cb.answer()


@router.callback_query(F.data.startswith("en:"))
async def early_no(cb: CallbackQuery, cfg: Config, repo: Repo):
    b = repo.get(int(cb.data.split(":")[1]))
    if _mine(cfg, b, cb.from_user.id):
        ops.decline_early(repo, b.id)
    await edit_or_send(cb, texts.early_no())
    await cb.answer()


# ---------- доп. работа: Согласовать / Отказаться ----------
@router.callback_query(F.data.startswith(("xa:", "xd:")))
async def extra_decision(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    kind, bid, idx = cb.data.split(":")
    b = repo.get(int(bid))
    if not _mine(cfg, b, cb.from_user.id):
        return await cb.answer()
    decision = "approved" if kind == "xa" else "declined"
    try:
        notes = ops.decide_extra(repo, b.id, int(idx), decision)
    except (ValueError, IndexError):
        return await cb.answer("Уже отвечено")
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(texts.extra_answer(decision))
    await deliver(bot, cfg, notes)
    await cb.answer()
    if cfg.demo_mode and b.source == "demo" and decision == "approved":
        import asyncio

        from .demo import continue_flow
        asyncio.create_task(continue_flow(bot, cfg, repo, b.id))
