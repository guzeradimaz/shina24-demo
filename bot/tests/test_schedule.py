"""Посты 24/7: окна по числу постов, через полночь, сдвиг очереди, «можно раньше/позже»."""
from datetime import date, datetime

from shina_bot import schedule as sch
from shina_bot.seed import DEMO

from .conftest import at


def bk(i, post, h, m=0, dur=60, day=7, status="booked"):
    return sch.Booking(id=i, post_id=post, job="season", vehicle="car", radius=16,
                       start=datetime(2026, 12, day, h, m), duration=dur, status=status)


def demo(cfg):
    from shina_bot import pricing
    out = []
    for i, (plus, pid, veh, rad, job, t, _) in enumerate(DEMO, start=1):
        h, m = map(int, t.split(":"))
        out.append(sch.Booking(id=i, post_id=pid, job=job, vehicle=veh, radius=rad,
                               start=datetime(2026, 12, 7 + plus, h, m), duration=pricing.quote(cfg, veh, rad, job)["duration"]))
    return out


def test_slots_cover_whole_day_24_7(cfg):
    free = sch.free_slots(cfg, [], 60, date(2026, 12, 8), at(12))
    assert len(free) == 48
    assert free[0] == (datetime(2026, 12, 8, 0, 0), "p1") and free[-1][0] == datetime(2026, 12, 8, 23, 30)


def test_min_lead_today(cfg):
    free = sch.free_slots(cfg, [], 60, date(2026, 12, 7), at(12))
    assert free[0][0] == at(12, 30)


def test_number_of_posts_limits_slot(cfg):
    bs = [bk(1, "p1", 20, 30), bk(2, "p2", 20)]
    free = dict(sch.free_slots(cfg, bs, 60, date(2026, 12, 7), at(12)))
    assert at(20, 30) not in free and at(20) not in free  # оба поста заняты
    assert free[at(21)] == "p2" and free[at(19, 30)] == "p1"


def test_slot_crossing_midnight_blocks_next_day(cfg):
    # 23:30 + 90 мин (микроавтобус) на обоих постах -> завтра 00:00 и 00:30 заняты
    bs = [bk(1, "p1", 23, 30, 90), bk(2, "p2", 23, 30, 90)]
    tomorrow = [t for t, _ in sch.free_slots(cfg, bs, 60, date(2026, 12, 8), at(12))]
    assert datetime(2026, 12, 8, 0, 0) not in tomorrow and datetime(2026, 12, 8, 0, 30) not in tomorrow
    assert tomorrow[0] == datetime(2026, 12, 8, 1, 0)
    # и наоборот: ночная запись завтра закрывает поздний слот сегодня
    bs = [bk(3, "p1", 0, 0, 30, day=8), bk(4, "p2", 0, 0, 30, day=8)]
    today = [t for t, _ in sch.free_slots(cfg, bs, 60, date(2026, 12, 7), at(12))]
    assert at(23, 30) not in today and at(23) in today


def test_day_load_counts_only_inside_day(cfg):
    bs = [bk(1, "p2", 23, 30, 90)]
    assert sch.day_load(cfg, bs, date(2026, 12, 7))["p2"] == round(100 * 30 / 1440)
    assert sch.day_load(cfg, bs, date(2026, 12, 8))["p2"] == round(100 * 60 / 1440)


def test_late_shifts_next_client_when_other_post_busy(cfg):
    bs = demo(cfg) + [sch.Booking(id=99, post_id="p1", job="season", vehicle="crossover", radius=18,
                                  start=at(20, 30), duration=60)]
    ch = sch.apply_late(cfg, bs, 99, 15)
    assert [(c.booking_id, c.new_start.strftime("%H:%M"), c.new_post) for c in ch] == [(99, "20:45", "p1"), (2, "21:45", "p1")]
    assert ch[1].shifted_min == 15 and not ch[1].moved_post


def test_late_moves_next_client_to_free_post(cfg):
    bs = [bk(1, "p1", 20, 30), bk(2, "p1", 21, 30)]
    ch = sch.apply_late(cfg, bs, 1, 15)
    assert ch[1].moved_post and ch[1].new_post == "p2" and ch[1].shifted_min == 0


def test_cancel_gives_next_client_early_offer(cfg):
    bs = demo(cfg) + [sch.Booking(id=99, post_id="p1", job="season", vehicle="crossover", radius=18,
                                  start=at(20, 30), duration=60)]
    offer = sch.cancel(cfg, bs, 99, now=at(19))
    assert (offer.booking_id, offer.new_start) == (2, at(20, 30))
    off = sch.accept_early(bs, offer)
    assert next(b for b in bs if b.id == 2).start == at(20, 30) and off.shifted_min == -60


def test_early_offer_skips_small_gain(cfg):
    bs = [bk(1, "p1", 20), bk(2, "p1", 21)]
    assert sch.finish(cfg, bs, 1, at(20, 50)) is None  # выигрыш 0 мин после округления до 21:00
    bs = [bk(1, "p1", 20), bk(2, "p1", 21)]
    o = sch.finish(cfg, bs, 1, at(20, 20))
    assert o.new_start == at(20, 30)


def test_reschedule_to_after_midnight(cfg):
    bs = [bk(1, "p1", 22), bk(2, "p1", 23)]
    ch, offer = sch.reschedule(cfg, bs, 1, datetime(2026, 12, 8, 1, 0), now=at(18))
    assert ch.new_start == datetime(2026, 12, 8, 1, 0)
    assert offer.booking_id == 2 and offer.new_start == at(22)


def test_reminder_once_an_hour_before():
    assert sch.due_reminder(at(20, 30), at(19, 35), [60], []) == 60
    assert sch.due_reminder(at(20, 30), at(19, 35), [60], [60]) is None
    assert sch.due_reminder(at(20, 30), at(18), [60], []) is None
    assert sch.passed_reminders(at(20, 30), at(20), [60]) == [60]


def test_walkin_wait(cfg):
    assert sch.walkin_wait(cfg, 2) == 25
    assert sch.walkin_wait(cfg, 0) == 0
    assert sch.walkin_wait(cfg, 5) == 60
