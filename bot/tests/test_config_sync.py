"""public/data/prices.json - копия bot/prices.json: сайт, эмулятор и бот считают по одним данным."""
import json

from .conftest import BOT

PUBLIC = BOT.parent / "public" / "data" / "prices.json"


def test_public_copy_matches(raw):
    assert PUBLIC.exists(), "запустите: python -m shina_bot.sync_config"
    assert json.loads(PUBLIC.read_text(encoding="utf-8")) == raw


def test_config_is_consistent(raw):
    jobs = {j["id"] for j in raw["jobs"]}
    for o in raw["options"]:
        assert set(o["add"]) <= jobs
    for x in raw["extras"]:
        assert x.get("job") in jobs or isinstance(x.get("price"), int)
    assert raw["slot_step_min"] == 30 and raw["reminders_min"] == [60]
    assert raw["business"]["name"] == "Шиномонтаж 24/7 у МКАД"
    assert raw["business"]["rating"] == {"google": 4.6, "count": 174}


def test_dry_check_without_token(monkeypatch, tmp_path, capsys):
    from shina_bot import main
    monkeypatch.setenv("DB_PATH", str(tmp_path / "x.db"))
    assert main.check() == 0
    assert "token=missing" in capsys.readouterr().out
