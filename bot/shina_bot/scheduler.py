"""Фоновые напоминания: раз в 30 секунд ищет записи, которым пора напомнить (за 1 ч)."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot

from . import keyboards as kb
from . import texts
from .config import Config
from .db import Repo
from .notifier import safe_send
from .schedule import due_reminder

log = logging.getLogger(__name__)


async def tick(bot: Bot, cfg: Config, repo: Repo) -> int:
    sent = 0
    now = cfg.now()
    for b in repo.upcoming(now):
        if not b.user_id:
            continue
        off = due_reminder(b.start, now, cfg.reminders, b.reminders_sent)
        if off is None:
            continue
        repo.mark_reminder(b, off)  # сначала помечаем, чтобы не задублировать при сбое сети
        late = (cfg.raw.get("late_options_min") or [15])[0]
        if await safe_send(bot, b.user_id, texts.reminder(cfg, b, off, now.date()), kb.reminder(b, late)):
            sent += 1
    return sent


async def reminders_loop(bot: Bot, cfg: Config, repo: Repo, every: int = 30) -> None:
    while True:
        try:
            n = await tick(bot, cfg, repo)
            if n:
                log.info("reminders sent: %s", n)
        except Exception:  # noqa: BLE001 - цикл не должен умирать
            log.exception("reminder tick failed")
        await asyncio.sleep(every)
