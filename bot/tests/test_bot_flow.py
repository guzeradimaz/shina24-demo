"""Сценарии бота через dispatcher с фейковой сессией: ни одного запроса в Telegram."""
import datetime as dt

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import EditMessageText, SendMessage, SendPhoto, TelegramMethod
from aiogram.types import CallbackQuery, Chat, Contact, Message, Update, User

from shina_bot import ops, scheduler
from shina_bot.main import build_dispatcher

from .conftest import ADMIN, CLIENT, OTHER, at



class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls: list[TelegramMethod] = []

    async def close(self):
        pass

    async def stream_content(self, *a, **kw):  # pragma: no cover
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, (SendMessage, SendPhoto, EditMessageText)):
            return Message(message_id=len(self.calls), date=dt.datetime.now(),
                           chat=Chat(id=getattr(method, "chat_id", 0) or 0, type="private"),
                           text=getattr(method, "text", None) or getattr(method, "caption", None))
        return True

    def sent(self, chat_id):
        return [m for m in self.calls if isinstance(m, (SendMessage, EditMessageText)) and m.chat_id == chat_id]

    def texts(self, chat_id):
        return [m.text for m in self.sent(chat_id)]

    def buttons(self, chat_id):
        out = []
        for m in self.sent(chat_id):
            rm = m.reply_markup
            if rm is not None and hasattr(rm, "inline_keyboard"):
                out += [b.callback_data for row in rm.inline_keyboard for b in row]
        return out


@pytest.fixture
def env(cfg, repo):
    dp = build_dispatcher(cfg, repo)
    s = FakeSession()
    bot = Bot("123456:" + "A" * 35, session=s)
    return dp, bot, s


def _user(uid):
    return User(id=uid, is_bot=False, first_name=f"U{uid}")


def msg(uid, text=None, contact=None):
    return Update(update_id=1, message=Message(message_id=1, date=dt.datetime.now(), chat=Chat(id=uid, type="private"),
                                               from_user=_user(uid), text=text, contact=contact))


def cb(uid, data):
    m = Message(message_id=5, date=dt.datetime.now(), chat=Chat(id=uid, type="private"), text="x")
    return Update(update_id=2, callback_query=CallbackQuery(id="c", from_user=_user(uid), chat_instance="i", data=data, message=m))


async def test_calc_and_booking_flow(env, repo):
    dp, bot, s = env
    for u in [msg(CLIENT, "/start"), cb(CLIENT, "calc"), cb(CLIENT, "veh:crossover"), cb(CLIENT, "rad:18"),
              cb(CLIENT, "job:season"), cb(CLIENT, "opt:tpms"), cb(CLIENT, "opt:done")]:
        await dp.feed_update(bot, u)
    card = s.texts(CLIENT)[-1]
    assert "Итого: 131 BYN" in card and "Входит:" in card and "Не входит:" in card
    for u in [cb(CLIENT, "book"), cb(CLIENT, "day:20261207"), cb(CLIENT, "per:20261207:evening"),
              cb(CLIENT, "slot:202612072030"), cb(CLIENT, "bk:ok"),
              msg(CLIENT, contact=Contact(phone_number="+375291112233", first_name="A", user_id=CLIENT))]:
        await dp.feed_update(bot, u)
    done = [t for t in s.texts(CLIENT) if t.startswith("✅ Записали")]
    assert done and "20:30" in done[0] and "131 BYN" in done[0] and "согласует с вами до начала" in done[0]
    assert any("Запись из бота" in t and "131 BYN" in t for t in s.texts(ADMIN))
    b = repo.day(at(20).date())[0]
    assert b.phone == "+375291112233" and b.price == 131 and b.options == ["tpms"]


async def test_book_without_quote_starts_calculator(env):
    dp, bot, s = env
    await dp.feed_update(bot, cb(CLIENT, "book"))
    assert "Сначала посчитаем цену" in s.texts(CLIENT)[-1]
    assert "veh:car" in s.buttons(CLIENT)


async def test_reminder_late_shifts_next_client(env, repo, cfg):
    dp, bot, s = env
    me, _ = ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="A")
    other, _ = ops.book(repo, "car", 16, "season", [], at(21, 30), user_id=OTHER, name="B")
    ops.book(repo, "car", 16, "season", [], at(21), user_id=None, name="X")  # второй пост занят
    cfg.now = lambda: at(19, 35)
    assert await scheduler.tick(bot, cfg, repo) == 1
    assert {f"go:{me.id}", f"late:{me.id}:15", f"rs:{me.id}"} <= set(s.buttons(CLIENT))
    await dp.feed_update(bot, cb(CLIENT, f"late:{me.id}:15"))
    assert any("20:45" in t for t in s.texts(CLIENT))
    assert any("Можно чуть позже" in t and "21:45" in t for t in s.texts(OTHER))
    assert any("опаздывает на 15 мин" in t for t in s.texts(ADMIN))
    assert await scheduler.tick(bot, cfg, repo) == 0


async def test_reschedule_gives_next_client_early(env, repo):
    dp, bot, s = env
    me, _ = ops.book(repo, "car", 16, "season", [], at(20), user_id=CLIENT, name="A")
    other, _ = ops.book(repo, "car", 16, "season", [], at(21), user_id=OTHER, name="B")
    await dp.feed_update(bot, cb(CLIENT, f"rs:{me.id}"))
    await dp.feed_update(bot, cb(CLIENT, f"rsd:{me.id}:20261208"))
    await dp.feed_update(bot, cb(CLIENT, f"rsp:{me.id}:20261208:night"))
    await dp.feed_update(bot, cb(CLIENT, f"rst:{me.id}:202612080100"))
    assert any("Можно чуть раньше" in t and "20:00" in t for t in s.texts(OTHER))
    await dp.feed_update(bot, cb(OTHER, f"ea:{other.id}"))
    assert repo.get(other.id).start == at(20) and repo.get(me.id).start == at(1, day=8)


async def test_master_proposes_extra_client_approves_then_done(env, repo):
    dp, bot, s = env
    me, _ = ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="A", phone="+375 29 1")
    await dp.feed_update(bot, cb(ADMIN, f"aw:{me.id}"))
    assert any("Машина в работе" in t for t in s.texts(CLIENT))
    await dp.feed_update(bot, cb(ADMIN, f"ax:{me.id}"))
    assert f"axp:{me.id}:x_puncture" in s.buttons(ADMIN)
    await dp.feed_update(bot, cb(ADMIN, f"axp:{me.id}:x_puncture"))
    offer = [t for t in s.texts(CLIENT) if "Мастер предлагает доп. работу" in t]
    assert offer and "36 BYN" in offer[0] and "Итог станет 151 BYN" in offer[0]
    assert f"xa:{me.id}:0" in s.buttons(CLIENT) and f"xd:{me.id}:0" in s.buttons(CLIENT)
    await dp.feed_update(bot, cb(CLIENT, f"xa:{me.id}:0"))
    assert any("Клиент согласовал" in t and "151 BYN" in t for t in s.texts(ADMIN))
    await dp.feed_update(bot, cb(CLIENT, f"xd:{me.id}:0"))  # повторный ответ игнорируется
    assert repo.get(me.id).extras[0]["status"] == "approved"
    await dp.feed_update(bot, cb(ADMIN, f"af:{me.id}"))
    assert any("Готово" in t and "= <b>151 BYN</b>" in t for t in s.texts(CLIENT))
    # клиент не может нажимать кнопки мастера
    n = len(s.calls)
    await dp.feed_update(bot, cb(CLIENT, f"axp:{me.id}:x_rim"))
    assert len(repo.get(me.id).extras) == 1 and not [m for m in s.calls[n:] if isinstance(m, SendMessage)]


async def test_custom_extra_and_decline(env, repo):
    dp, bot, s = env
    me, _ = ops.book(repo, "car", 16, "season", [], at(20), user_id=CLIENT, name="A")
    await dp.feed_update(bot, cb(ADMIN, f"axc:{me.id}"))
    await dp.feed_update(bot, msg(ADMIN, "Замена вентиля, 4"))
    assert any("Замена вентиля - <b>4 BYN</b>" in t for t in s.texts(CLIENT))
    await dp.feed_update(bot, cb(CLIENT, f"xd:{me.id}:0"))
    assert any("Клиент отказался" in t and "70 BYN" in t for t in s.texts(ADMIN))


async def test_admin_today_queue_and_broadcast(env, repo):
    dp, bot, s = env
    ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="A")
    await dp.feed_update(bot, msg(ADMIN, "/today"))
    board = s.texts(ADMIN)[-1]
    assert "Пост 1" in board and "20:30-21:30 Кроссовер R18 · Переобувка · 115 BYN" in board
    await dp.feed_update(bot, msg(CLIENT, "/today"))
    assert not [t for t in s.texts(CLIENT) if "Пост 1" in t]
    # живая очередь: мастер +1 +1 -> клиент видит 2 машины ~25 мин
    for d in ("adm:q", "q:+", "q:+"):
        await dp.feed_update(bot, cb(ADMIN, d))
    await dp.feed_update(bot, cb(CLIENT, "walkin"))
    assert "2 машины, ~25 мин" in s.texts(CLIENT)[-1]
    # подписка и рассылка
    await dp.feed_update(bot, cb(CLIENT, "sub"))
    await dp.feed_update(bot, cb(OTHER, "sub"))
    await dp.feed_update(bot, cb(OTHER, "sub"))  # передумал
    await dp.feed_update(bot, cb(ADMIN, "adm:bc"))
    assert "bc:send" in s.buttons(ADMIN)
    await dp.feed_update(bot, cb(ADMIN, "bc:send"))
    assert any("свободные окна на завтра" in t for t in s.texts(CLIENT))
    assert not any("свободные окна на завтра" in t for t in s.texts(OTHER))
    assert "📣 Отправлено: 1" in s.texts(ADMIN)


async def test_demo_admin_toggle_and_reset(env, cfg, repo):
    dp, bot, s = env
    await dp.feed_update(bot, msg(OTHER, "/demo_admin"))
    assert cfg.is_admin(OTHER)
    await dp.feed_update(bot, msg(OTHER, "/demo_admin"))
    assert not cfg.is_admin(OTHER)
    await dp.feed_update(bot, msg(OTHER, "/demo_reset"))
    assert repo.count() == 7 and repo.queue() == 2


async def test_demo_flow_to_done(env, repo, monkeypatch):
    import asyncio

    from shina_bot.handlers import demo
    monkeypatch.setattr(demo, "STEP_PAUSE", 0)
    dp, bot, s = env
    await dp.feed_update(bot, msg(CLIENT, "/demo_flow"))
    t = "\n".join(s.texts(CLIENT))
    assert "Записали" in t and "Через час" in t and "Машина в работе" in t and "Мастер предлагает доп. работу" in t
    bid = repo.of_user(CLIENT, at(12))[0].id
    await dp.feed_update(bot, cb(CLIENT, f"xa:{bid}:0"))
    for _ in range(20):
        await asyncio.sleep(0)
    assert any("Готово" in x for x in s.texts(CLIENT))
    assert repo.get(bid).status == "done" and repo.get(bid).total == 151
