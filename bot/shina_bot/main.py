"""Точка входа: Telegram-бот (long polling) + FastAPI (uvicorn) + напоминания в одном процессе.

  python -m shina_bot.main           # запуск
  python -m shina_bot.main --check   # сухой прогон без токена: прайс, БД, слоты, диспетчер, API
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from .api import create_app
from .config import Config, load_config
from .db import Repo
from .handlers import admin, client, demo
from .seed import seed_if_empty

log = logging.getLogger("shina")


def build_dispatcher(cfg: Config, repo: Repo) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp["cfg"] = cfg
    dp["repo"] = repo
    routers = (admin.router, demo.router, client.router)
    for r in routers:  # роутеры модульные: при повторной сборке (--check, тесты) отцепляем от прошлого диспетчера
        r._parent_router = None
    dp.include_routers(*routers)  # админка и демо раньше клиентских обработчиков
    return dp


async def set_commands(bot: Bot, cfg: Config) -> None:
    cmds = [BotCommand(command="start", description="Главное меню"),
            BotCommand(command="price", description="Рассчитать цену"),
            BotCommand(command="queue", description="Очередь без записи"),
            BotCommand(command="my", description="Мои записи")]
    if cfg.demo_mode:
        cmds += [BotCommand(command="demo", description="Демо-команды"),
                 BotCommand(command="demo_flow", description="Демо: доп. работа и «Готово»"),
                 BotCommand(command="demo_admin", description="Демо: режим мастера")]
    await bot.set_my_commands(cmds)


def check() -> int:
    from fastapi.testclient import TestClient

    from . import pricing
    from .schedule import free_slots

    cfg = load_config()
    with tempfile.TemporaryDirectory() as tmp:
        repo = Repo(cfg, f"{tmp}/check.db")
        n = seed_if_empty(repo)
        build_dispatcher(cfg, repo)
        api = TestClient(create_app(cfg, repo))
        assert api.get("/api/health").status_code == 200
        q = pricing.quote(cfg, "crossover", 18, "season")
        d = cfg.now().date()
        free = len(free_slots(cfg, repo.window(d), q["duration"], d))
        print(f"OK: jobs={len(cfg.jobs)} vehicles={len(cfg.vehicles)} posts={len(cfg.posts)} seeded={n} "
              f"crossover_R18_season={q['total']} BYN free_today={free} demo_mode={cfg.demo_mode} "
              f"token={'set' if cfg.token else 'missing'} api_port={cfg.http_port}")
    return 0


async def run() -> None:
    import uvicorn

    from .scheduler import reminders_loop

    cfg = load_config()
    if not cfg.token:
        sys.exit("BOT_TOKEN не задан. Скопируйте .env.example в .env и вставьте токен от @BotFather.")
    repo = Repo(cfg)
    if cfg.demo_mode:
        seed_if_empty(repo)
    bot = Bot(cfg.token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(cfg, repo)
    await set_commands(bot, cfg)
    server = uvicorn.Server(uvicorn.Config(create_app(cfg, repo, bot), host=cfg.http_host, port=cfg.http_port,
                                           log_level="warning"))
    tasks = [asyncio.create_task(reminders_loop(bot, cfg, repo)), asyncio.create_task(server.serve())]
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        server.should_exit = True
        tasks[0].cancel()
        await bot.session.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if "--check" in sys.argv:
        sys.exit(check())
    asyncio.run(run())


if __name__ == "__main__":
    main()
