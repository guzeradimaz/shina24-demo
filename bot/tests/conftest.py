import json
from datetime import datetime
from pathlib import Path

import pytest

from shina_bot.config import parse_config
from shina_bot.db import Repo

BOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 7, 12, 0)  # понедельник, полдень
ADMIN, CLIENT, OTHER = 111, 222, 333


@pytest.fixture(autouse=True)
def _no_token(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN", raising=False)


@pytest.fixture
def raw():
    return json.loads((BOT / "prices.json").read_text(encoding="utf-8"))


@pytest.fixture
def cfg(raw):
    c = parse_config(raw, admin_ids={ADMIN}, demo_mode=True)
    c.now = lambda: NOW
    return c


@pytest.fixture
def repo(cfg):
    return Repo(cfg, ":memory:")


def at(h, m=0, day=7):
    return datetime(2026, 12, day, h, m)
