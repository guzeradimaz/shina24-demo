"""Мастер: посты на день (/today) с загрузкой, карточка записи «В работе / Готово»,
«Предложить доп. работу» (клиент согласует до начала), живая очередь, рассылка окон на завтра."""
from __future__ import annotations

from datetime import timedelta

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import keyboards as kb
from .. import ops, texts
from .. import schedule as sch
from ..config import Config
from ..db import Repo
from ..notifier import broadcast, deliver
from ..states import AdminFlow
from .common import IsAdmin, edit_or_send

router = Router(name="admin")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

PANEL = "🛠 <b>Панель мастера</b>"


@router.message(Command("admin"))
async def admin(m: Message, state: FSMContext):
    await state.set_state(None)
    await m.answer(PANEL, reply_markup=kb.admin_menu())


@router.callback_query(F.data == "adm:menu")
async def admin_cb(cb: CallbackQuery, state: FSMContext):
    await state.set_state(None)
    await edit_or_send(cb, PANEL, kb.admin_menu())
    await cb.answer()


def _board(cfg: Config, repo: Repo, plus_days: int = 0):
    today = cfg.now().date()
    d = today + timedelta(days=plus_days)
    day = repo.day(d)
    load = sch.day_load(cfg, repo.window(d), d)
    return texts.admin_board(cfg, day, d, today, load), kb.admin_day(cfg, day)


@router.message(Command("today"))
async def today_cmd(m: Message, cfg: Config, repo: Repo):
    text, markup = _board(cfg, repo)
    await m.answer(text, reply_markup=markup)


@router.callback_query(F.data.in_({"adm:today", "adm:tomorrow"}))
async def today_cb(cb: CallbackQuery, cfg: Config, repo: Repo):
    text, markup = _board(cfg, repo, 1 if cb.data == "adm:tomorrow" else 0)
    await edit_or_send(cb, text, markup)
    await cb.answer()


async def _show_card(cb: CallbackQuery, cfg: Config, repo: Repo, bid: int):
    b = repo.get(bid)
    if not b:
        return await cb.answer("Нет записи")
    await edit_or_send(cb, texts.admin_card(cfg, b, cfg.now().date()), kb.admin_card(b))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:b:"))
async def card(cb: CallbackQuery, cfg: Config, repo: Repo):
    await _show_card(cb, cfg, repo, int(cb.data.split(":")[2]))


@router.callback_query(F.data.startswith("aw:"))
async def in_work(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    bid = int(cb.data.split(":")[1])
    try:
        notes = ops.start_work(repo, bid)
    except ValueError:
        return await cb.answer("Уже в работе")
    await deliver(bot, cfg, notes)
    await _show_card(cb, cfg, repo, bid)


@router.callback_query(F.data.startswith("af:"))
async def done(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    bid = int(cb.data.split(":")[1])
    b = repo.get(bid)
    if not b or b.status not in sch.ACTIVE:
        return await cb.answer("Запись не активна")
    await deliver(bot, cfg, ops.finish(repo, bid, cfg.now()))
    await _show_card(cb, cfg, repo, bid)


@router.callback_query(F.data.startswith("alate:"))
async def client_late(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    _, bid, mins = cb.data.split(":")
    b = repo.get(int(bid))
    if not b or b.status != "booked":
        return await cb.answer("Запись не активна")
    notes = ops.late(repo, b.id, int(mins))
    # мастер видит итог в карточке, уведомление «late_admin» ему не нужно
    await deliver(bot, cfg, [n for n in notes if not n.to_admins])
    await cb.message.answer(texts.admin_late(cfg, repo.get(b.id), int(mins), notes[0].data["changes"]))
    await cb.answer("Очередь пересчитана")


# ---------- доп. работа ----------
@router.callback_query(F.data.startswith("ax:"))
async def extra_menu(cb: CallbackQuery, cfg: Config, repo: Repo):
    b = repo.get(int(cb.data.split(":")[1]))
    if not b or b.status not in sch.ACTIVE:
        return await cb.answer("Запись не активна")
    await edit_or_send(cb, "➕ <b>Какую работу предложить?</b>\nКлиент получит цену и кнопки «Согласовать / Отказаться».",
                       kb.admin_extras(cfg, b))
    await cb.answer()


async def _send_extra(bot: Bot, cfg: Config, repo: Repo, bid: int, idx: int, notes, answer) -> None:
    await deliver(bot, cfg, notes)
    await answer(texts.admin_extra_sent(repo.get(bid), idx))


@router.callback_query(F.data.startswith("axp:"))
async def extra_preset(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    _, bid, xid = cb.data.split(":")
    try:
        idx, notes = ops.propose_preset(repo, int(bid), xid)
    except (ValueError, StopIteration):
        return await cb.answer("Нельзя")
    await _send_extra(bot, cfg, repo, int(bid), idx, notes, cb.message.answer)
    await cb.answer("Отправлено клиенту")


@router.callback_query(F.data.startswith("axc:"))
async def extra_custom(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminFlow.extra_custom)
    await state.update_data(extra_bid=int(cb.data.split(":")[1]))
    await cb.message.answer(texts.ask_extra_custom())
    await cb.answer()


@router.message(AdminFlow.extra_custom, F.text)
async def extra_custom_text(m: Message, cfg: Config, repo: Repo, state: FSMContext, bot: Bot):
    bid = (await state.get_data()).get("extra_bid")
    name, _, price = m.text.rpartition(",")
    try:
        p = int(price.strip().split()[0])
    except (ValueError, IndexError):
        return await m.answer(texts.ask_extra_custom())
    await state.set_state(None)
    idx, notes = ops.propose_extra(repo, bid, name or "Доп. работа", p)
    await _send_extra(bot, cfg, repo, bid, idx, notes, m.answer)


# ---------- живая очередь ----------
@router.callback_query(F.data == "adm:q")
async def queue(cb: CallbackQuery, cfg: Config, repo: Repo):
    w = ops.walkin(repo)
    await edit_or_send(cb, texts.queue_admin(cfg, w["ahead"], w["wait_min"]), kb.admin_queue())
    await cb.answer()


@router.callback_query(F.data.startswith("q:"))
async def queue_set(cb: CallbackQuery, cfg: Config, repo: Repo):
    op = cb.data.split(":")[1]
    n = repo.queue()
    repo.set_queue({"+": n + 1, "-": n - 1, "0": 0}[op])
    await queue(cb, cfg, repo)


# ---------- рассылка ----------
def _broadcast_text(cfg: Config, repo: Repo) -> str:
    d = ops.tomorrow(repo)
    return texts.broadcast_text(cfg, d, cfg.now().date(), ops.free_windows(repo, d, cfg.now()))


@router.message(Command("broadcast"))
async def broadcast_cmd(m: Message, cfg: Config, repo: Repo):
    await m.answer(_broadcast_text(cfg, repo), reply_markup=kb.admin_broadcast(len(repo.subscribers())))


@router.callback_query(F.data == "adm:bc")
async def broadcast_preview(cb: CallbackQuery, cfg: Config, repo: Repo):
    await edit_or_send(cb, _broadcast_text(cfg, repo), kb.admin_broadcast(len(repo.subscribers())))
    await cb.answer()


@router.callback_query(F.data == "bc:send")
async def broadcast_send(cb: CallbackQuery, cfg: Config, repo: Repo, bot: Bot):
    n = await broadcast(bot, repo.subscribers(), _broadcast_text(cfg, repo))
    await cb.message.answer(f"📣 Отправлено: {n}")
    await cb.answer()
