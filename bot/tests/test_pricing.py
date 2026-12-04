"""Калькулятор: матрица тип авто × радиус × работа, опции, «что входит / не входит»."""
import pytest

from shina_bot import pricing


def test_crossover_r18_season_breakdown(cfg):
    q = pricing.quote(cfg, "crossover", 18, "season", ["tpms"])
    assert q["lines"] == [{"name": "Сезонная переобувка комплектом (комплект, 4 колеса)", "price": 115},
                          {"name": "Датчики давления", "price": 16}]
    assert q["total"] == 131 and q["duration"] == 60
    assert "Балансировка 4 колёс, грузики" in q["included"]
    assert "Ремонт проколов" in q["excluded"]


def test_options_sum_and_ignored_for_jobs_without_them(cfg):
    q = pricing.quote(cfg, "car", 17, "season", ["lowpro", "runflat", "tpms"])
    assert q["total"] == 80 + 20 + 40 + 16
    q = pricing.quote(cfg, "car", 17, "balance", ["lowpro"])  # к балансировке опции не применяются
    assert q["total"] == 45 and q["options"] == [] and len(q["lines"]) == 1
    assert pricing.quote(cfg, "car", 17, "puncture", ["runflat"])["total"] == 28 + 10


def test_unknown_prices_are_utochnyaetsya(cfg):
    st = pricing.quote(cfg, "car", 16, "storage")
    assert st["total"] is None and pricing.money(st["total"]) == "уточняется"
    assert pricing.quote(cfg, "car", 21, "season")["total"] is None  # нет в матрице
    assert pricing.money(115) == "115 BYN"


def test_radii_per_vehicle(cfg):
    assert pricing.radii_for(cfg, "car") == [13, 14, 15, 16, 17, 18, 19, 20]
    assert pricing.radii_for(cfg, "suv") == [16, 17, 18, 19, 20, 21, 22]
    assert pricing.radii_for(cfg, "van") == [14, 15, 16, 17]


def test_matrix_is_complete_and_sane(cfg, raw):
    vids = [v["id"] for v in raw["vehicles"]]
    assert vids == ["car", "crossover", "suv", "van"]
    assert raw["radii"] == list(range(13, 23))
    for j in raw["jobs"]:
        assert set(j["duration"]) == set(vids) and j["included"] and j["excluded"]
        if j["price"] is None:
            continue
        for v in vids:
            row = [j["price"][v][str(r)] for r in raw["radii"]]
            known = [p for p in row if p is not None]
            assert known == sorted(known), (j["id"], v)  # больше радиус - не дешевле


def test_extra_price_from_same_matrix(cfg):
    assert pricing.extra_price(cfg, "x_puncture", "crossover", 18) == ("Ремонт прокола, 1 колесо", 36)
    assert pricing.extra_price(cfg, "x_valve", "crossover", 18) == ("Замена вентилей, 4 шт", 8)


@pytest.mark.parametrize("args", [("bus", 16, "season"), ("car", 12, "season"), ("car", 16, "wash")])
def test_bad_params(cfg, args):
    with pytest.raises(pricing.PriceError):
        pricing.quote(cfg, *args)
