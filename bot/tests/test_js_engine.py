"""public/site/engine.js (сайт и эмулятор бота) считает цену, окна и очередь так же, как бот."""
import json
import shutil
import subprocess
from datetime import date, datetime, timedelta

import pytest

from shina_bot import pricing
from shina_bot import schedule as sch
from shina_bot.seed import DEMO

from .conftest import BOT

ENGINE = BOT.parent / "public" / "site" / "engine.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node не установлен")
D0 = datetime(2026, 12, 7)


def node(expr: str):
    js = (f"const E=require({json.dumps(str(ENGINE))});const cfg=require({json.dumps(str(BOT / 'prices.json'))});"
          f"console.log(JSON.stringify({expr}))")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def mins(t: datetime) -> int:
    return int((t - D0).total_seconds() // 60)


def py_demo(cfg):
    out = []
    for i, (plus, pid, veh, rad, job, t, _) in enumerate(DEMO, start=1):
        h, m = map(int, t.split(":"))
        out.append(sch.Booking(id=i, post_id=pid, job=job, vehicle=veh, radius=rad,
                               start=D0 + timedelta(days=plus, hours=h, minutes=m),
                               duration=pricing.quote(cfg, veh, rad, job)["duration"]))
    return out


def test_every_quote_matches(cfg, raw):
    combos = []
    for v in raw["vehicles"]:
        for r in raw["radii"]:
            for j in raw["jobs"]:
                combos.append([v["id"], r, j["id"], ["lowpro", "runflat", "tpms"]])
                combos.append([v["id"], r, j["id"], ["tpms"]])
    js = node(f"{json.dumps(combos)}.map(c=>E.quote(cfg,c[0],c[1],c[2],c[3]))")
    py = [pricing.quote(cfg, *c) for c in combos]
    assert js == py and len(js) == 400


def test_radii_and_extras_match(cfg, raw):
    for v in raw["vehicles"]:
        assert node(f"E.radiiFor(cfg,'{v['id']}')") == pricing.radii_for(cfg, v["id"])
    for x in raw["extras"]:
        assert node(f"E.extraPrice(cfg,'{x['id']}','crossover',18)") == list(pricing.extra_price(cfg, x["id"], "crossover", 18))


def test_demo_lists_match(cfg):
    js = node("E.demoBookings(cfg).map(b=>[b.post,b.job,b.start,b.dur])")
    assert js == [[b.post_id, b.job, mins(b.start), b.duration] for b in py_demo(cfg)]


@pytest.mark.parametrize("day,dur,now", [(0, 60, 600), (0, 90, 1200), (1, 60, None), (1, 30, None)])
def test_free_slots_match_incl_midnight(cfg, day, dur, now):
    js = node(f"E.freeSlots(cfg,E.demoBookings(cfg),{dur},{day},{'null' if now is None else now}).map(s=>[s.t,s.post])")
    nowdt = D0 + timedelta(minutes=now) if now is not None else D0 - timedelta(days=1)
    py = [[mins(t), p] for t, p in sch.free_slots(cfg, py_demo(cfg), dur, date(2026, 12, 7 + day), nowdt)]
    assert js == py


def test_period_slots_and_load_match(cfg):
    p = cfg.periods[0]
    js = node(f"E.freeSlots(cfg,E.demoBookings(cfg),60,1,null,cfg.periods[0]).map(s=>s.t)")
    py = [mins(t) for t, _ in sch.free_slots(cfg, py_demo(cfg), 60, date(2026, 12, 8), D0, p)]
    assert js == py and js[0] == 1440 + 60
    for day in (0, 1):
        assert node(f"E.dayLoad(cfg,E.demoBookings(cfg),{day})") == sch.day_load(cfg, py_demo(cfg), date(2026, 12, 7 + day))


def test_late_and_early_match(cfg):
    # сценарий эмулятора: кроссовер R18 в 20:30 на посту 1 опаздывает на 15 минут
    js = node("(()=>{const bs=E.demoBookings(cfg);bs.push({id:99,post:'p1',job:'season',start:1230,dur:60,status:'booked'});"
              "return E.applyLate(cfg,bs,99,15).map(c=>[c.id,c.to,c.toPost])})()")
    bs = py_demo(cfg) + [sch.Booking(id=99, post_id="p1", job="season", vehicle="crossover", radius=18,
                                     start=D0 + timedelta(hours=20, minutes=30), duration=60)]
    py = [[c.booking_id, mins(c.new_start), c.new_post] for c in sch.apply_late(cfg, bs, 99, 15)]
    assert js == py == [[99, 1245, "p1"], [2, 1305, "p1"]]
    # отмена 20:30 -> Игорю (21:30) предлагают 20:30
    js_offer = node("(()=>{const bs=E.demoBookings(cfg);bs.push({id:99,post:'p1',job:'season',start:1230,dur:60,status:'cancelled'});"
                    "const o=E.earlyOffer(cfg,bs,'p1',1230,1140);return [o.id,o.to]})()")
    bs = py_demo(cfg) + [sch.Booking(id=99, post_id="p1", job="season", vehicle="crossover", radius=18,
                                     start=D0 + timedelta(hours=20, minutes=30), duration=60)]
    o = sch.cancel(cfg, bs, 99, now=D0 + timedelta(hours=19))
    assert js_offer == [o.booking_id, mins(o.new_start)] == [2, 1230]


@pytest.mark.parametrize("n", [0, 1, 2, 5, 11, 21])
def test_walkin_matches(cfg, n):
    from shina_bot import texts
    assert node(f"E.walkinWait(cfg,{n})") == sch.walkin_wait(cfg, n)
    assert node(f"E.plural({n},'машина','машины','машин')") == texts.plural(n, "машина", "машины", "машин")
