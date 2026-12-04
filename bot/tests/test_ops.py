"""Операции: цена фиксируется в записи, доп. работа только с согласия, итог, рассылка окон."""
from datetime import date

import pytest

from shina_bot import ops, texts
from shina_bot.seed import seed

from .conftest import CLIENT, OTHER, at


def test_booking_fixes_price_and_breakdown(repo):
    b, notes = ops.book(repo, "crossover", 18, "season", ["tpms"], at(20, 30), user_id=CLIENT, name="А")
    b = repo.get(b.id)
    assert b.price == 131 and b.lines[1] == {"name": "Датчики давления", "price": 16}
    assert b.duration == 60 and b.post_id == "p1" and notes[0].kind == "new_admin"
    # прайс поменяли - запись не меняется
    repo.cfg.raw["jobs"][0]["price"]["crossover"]["18"] = 999
    assert repo.get(b.id).price == 131


def test_confirmation_text_has_time_address_works_price(cfg, repo):
    b, _ = ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="А")
    t = texts.booked(cfg, b, at(12).date())
    for s in ("20:30", "ул. Ландера 54А", "Кроссовер R18 · Переобувка", "115 BYN",
              "Если понадобится доп. работа, мастер согласует с вами до начала"):
        assert s in t


def test_extra_work_needs_approval(repo):
    b, _ = ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="А")
    ops.start_work(repo, b.id)
    idx, notes = ops.propose_preset(repo, b.id, "x_puncture")
    assert notes[0].kind == "extra" and notes[0].user_id == CLIENT
    assert repo.get(b.id).total == 115  # пока не согласовано - в итог не входит
    ops.decide_extra(repo, b.id, idx, "approved")
    assert repo.get(b.id).total == 151
    with pytest.raises(ValueError):
        ops.decide_extra(repo, b.id, idx, "declined")  # второй ответ не принимаем
    idx2, _ = ops.propose_extra(repo, b.id, "Правка диска", 60)
    ops.decide_extra(repo, b.id, idx2, "declined")
    assert repo.get(b.id).total == 151


def test_finish_drops_unanswered_extras_and_sends_receipt(cfg, repo):
    b, _ = ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="А")
    i, _ = ops.propose_preset(repo, b.id, "x_puncture")
    ops.decide_extra(repo, b.id, i, "approved")
    ops.propose_preset(repo, b.id, "x_valve")  # клиент не ответил
    notes = ops.finish(repo, b.id, at(21, 30))
    me = repo.get(b.id)
    assert me.status == "done" and me.extras[1]["status"] == "declined" and me.total == 151
    msg = texts.status_msg(cfg, me, "done")
    assert "Переобувка 115 BYN + Ремонт прокола, 1 колесо 36 BYN = <b>151 BYN</b>" in msg
    assert notes[0].kind == "status"


def test_finish_early_offers_next_client(repo):
    b, _ = ops.book(repo, "car", 16, "season", [], at(20), user_id=CLIENT, name="А")
    o, _ = ops.book(repo, "car", 16, "season", [], at(21, 30), user_id=OTHER, name="Б")
    ops.book(repo, "car", 16, "season", [], at(21, 30), user_id=None, name="X")  # p2 занят
    notes = ops.finish(repo, b.id, at(20, 40))
    early = [n for n in notes if n.kind == "early"]
    assert early and early[0].user_id == OTHER and repo.get(o.id).offer_start == at(21)


def test_late_notifies_shifted_client(repo):
    seed(repo)
    me, _ = ops.book(repo, "crossover", 18, "season", [], at(20, 30), user_id=CLIENT, name="А")
    notes = ops.late(repo, me.id, 15)
    shifted = [n for n in notes if n.kind == "shifted"]
    assert repo.get(me.id).start == at(20, 45)
    assert shifted and shifted[0].booking.name == "Игорь (демо)" and shifted[0].booking.start == at(21, 45)


def test_reschedule_and_cancel(repo):
    me, _ = ops.book(repo, "car", 16, "season", [], at(20), user_id=CLIENT, name="А")
    nxt, _ = ops.book(repo, "car", 16, "season", [], at(21), user_id=OTHER, name="Б")
    moved, notes = ops.reschedule(repo, me.id, at(23, 30), now=at(18))
    assert moved.start == at(23, 30) and moved.price == 70
    assert [n.kind for n in notes] == ["resched_admin", "early"]
    assert ops.accept_early(repo, nxt.id).start == at(20)
    notes = ops.cancel(repo, me.id, at(18))
    assert repo.get(me.id).status == "cancelled" and notes[0].kind == "cancel_admin"


def test_broadcast_free_windows_tomorrow(cfg, repo):
    seed(repo)
    d = date(2026, 12, 8)
    w = ops.free_windows(repo, d, at(12))
    names = [p["name"] for p, _ in w]
    assert names == ["Ночь", "Утро", "День", "Вечер"]
    night = dict((p["id"], ts) for p, ts in w)["night"]
    # демо: оба поста ночью заняты до 01:00 (Виктор 23:30-01:00 на p2, Денис 00:30-01:00 на p1)
    assert night[0] == at(1, 0, day=8)
    txt = texts.broadcast_text(cfg, d, at(12).date(), w)
    assert "Сезон переобувки: свободные окна на завтра" in txt and "Ночь: 01:00" in txt


def test_subscribers_and_queue(repo):
    repo.subscribe(CLIENT, "А")
    repo.subscribe(OTHER, "Б")
    repo.subscribe(OTHER, "Б", on=False)
    assert repo.subscribers() == [CLIENT]
    assert ops.walkin(repo) == {"ahead": 0, "wait_min": 0}
    repo.set_queue(2)
    assert ops.walkin(repo) == {"ahead": 2, "wait_min": 25}
    assert repo.set_queue(-3) == 0
