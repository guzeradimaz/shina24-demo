"""Загрузка prices.json (прайс, посты, слоты) и переменных окружения (.env)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = BOT_DIR / "prices.json"


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    load_dotenv(BOT_DIR / ".env")


@dataclass
class Config:
    raw: dict
    tz: ZoneInfo
    token: str = ""
    admin_ids: set[int] = field(default_factory=set)
    demo_mode: bool = True
    db_path: str = str(BOT_DIR / "data" / "shina.db")
    http_host: str = "127.0.0.1"
    http_port: int = 8815
    site_url: str = "https://guzerchuk.site/demo/shina24/site/"

    # --- удобные поля из prices.json ---
    @property
    def business(self) -> dict:
        return self.raw["business"]

    @property
    def name(self) -> str:
        return self.business["name"]

    @property
    def step(self) -> int:
        return int(self.raw["slot_step_min"])

    @property
    def min_lead(self) -> int:
        return int(self.raw["min_lead_min"])

    @property
    def early_notice(self) -> int:
        return int(self.raw["early_notice_min"])

    @property
    def reminders(self) -> list[int]:
        return [int(x) for x in self.raw["reminders_min"]]

    @property
    def booking_days(self) -> int:
        return int(self.raw["booking_days"])

    @property
    def posts(self) -> list[dict]:
        return self.raw["posts"]

    @property
    def post_ids(self) -> list[str]:
        return [p["id"] for p in self.posts]

    @property
    def vehicles(self) -> dict[str, dict]:
        return {v["id"]: v for v in self.raw["vehicles"]}

    @property
    def jobs(self) -> dict[str, dict]:
        return {j["id"]: j for j in self.raw["jobs"]}

    @property
    def options(self) -> dict[str, dict]:
        return {o["id"]: o for o in self.raw["options"]}

    @property
    def radii(self) -> list[int]:
        return [int(r) for r in self.raw["radii"]]

    @property
    def periods(self) -> list[dict]:
        return self.raw["periods"]

    def post_name(self, pid: str) -> str:
        return next(p["name"] for p in self.posts if p["id"] == pid)

    def duration(self, job: str, vehicle: str) -> int:
        return int(self.jobs[job]["duration"][vehicle])

    def now(self) -> datetime:
        """Текущее местное время без tzinfo (все даты в БД - местные)."""
        return datetime.now(self.tz).replace(tzinfo=None, second=0, microsecond=0)

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids


def parse_config(raw: dict, **env) -> Config:
    return Config(raw=raw, tz=ZoneInfo(raw.get("timezone", "Europe/Minsk")), **env)


def load_config(path: str | Path | None = None) -> Config:
    _load_dotenv()
    path = Path(path or os.getenv("CONFIG_PATH") or DEFAULT_CONFIG)
    raw = json.loads(path.read_text(encoding="utf-8"))
    admins = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}
    env = dict(
        token=os.getenv("BOT_TOKEN", ""),
        admin_ids=admins,
        demo_mode=os.getenv("DEMO_MODE", "1") == "1",
        http_host=os.getenv("HTTP_HOST", "127.0.0.1"),
        http_port=int(os.getenv("HTTP_PORT", "8815")),
    )
    if os.getenv("DB_PATH"):
        env["db_path"] = os.environ["DB_PATH"]
    return parse_config(raw, **env)
