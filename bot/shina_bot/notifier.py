"""Отправка уведомлений из ops.Notice: клиенту в его чат, мастерам - всем ADMIN_IDS."""
from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from . import keyboards as kb
from . import texts
from .config import Config
from .ops import Notice

log = logging.getLogger(__name__)


async def safe_send(bot: Bot, chat_id: int, text: str, markup=None) -> bool:
    try:
        await bot.send_message(chat_id, text, reply_markup=markup)
        return True
    except TelegramAPIError as exc:  # клиент заблокировал бота и т.п.
        log.warning("send to %s failed: %s", chat_id, exc)
        return False


def render(cfg: Config, n: Notice) -> tuple[str, object | None]:
    b, today = n.booking, cfg.now().date()
    match n.kind:
        case "shifted":
            return texts.shifted(cfg, b, n.data["change"]), kb.shifted(b)
        case "early":
            return texts.early(cfg, b), kb.early(b)
        case "status":
            return texts.status_msg(cfg, b, n.data["status"]), None
        case "extra":
            return texts.extra_offer(cfg, b, n.data["idx"]), kb.extra(b, n.data["idx"])
        case "extra_admin":
            return texts.admin_extra(b, n.data["idx"]), None
        case "new_admin":
            return texts.admin_new(cfg, b, today), None
        case "late_admin":
            return texts.admin_late(cfg, b, n.data["minutes"], n.data["changes"]), None
        case "resched_admin":
            return texts.admin_resched(cfg, b, today), None
        case "cancel_admin":
            return texts.admin_cancel(cfg, b, today), None
    raise ValueError(n.kind)


async def deliver(bot: Bot | None, cfg: Config, notices: list[Notice], skip_user: int | None = None) -> int:
    """Рассылает уведомления. skip_user - кому не слать (он уже видит ответ в своём чате)."""
    if bot is None:
        return 0
    sent = 0
    for n in notices:
        text, markup = render(cfg, n)
        targets = list(cfg.admin_ids) if n.to_admins else ([n.user_id] if n.user_id else [])
        for chat in targets:
            if chat == skip_user and not n.to_admins:
                continue
            sent += await safe_send(bot, chat, text, markup)
    return sent


async def broadcast(bot: Bot | None, chat_ids: list[int], text: str) -> int:
    if bot is None:
        return 0
    sent = 0
    for chat in chat_ids:
        sent += await safe_send(bot, chat, text, kb.main_menu(True))
    return sent
