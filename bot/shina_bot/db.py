"""SQLite: записи, подписчики рассылки, живая очередь без записи. Синхронный sqlite3: нагрузка крошечная."""
from __future__ import annotations

import json
import random
import sqlite3
import string
from dataclasses import fields
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import Config
from .schedule import Booking

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_id TEXT NOT NULL,
  job TEXT NOT NULL,
  vehicle TEXT NOT NULL,
  radius INTEGER NOT NULL,
  start TEXT NOT NULL,
  duration INTEGER NOT NULL,
  options TEXT DEFAULT '[]',
  price INTEGER,
  lines TEXT DEFAULT '[]',
  extras TEXT DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'booked',
  user_id INTEGER,
  name TEXT DEFAULT '',
  phone TEXT DEFAULT '',
  source TEXT DEFAULT 'tg',
  reminders_sent TEXT DEFAULT '[]',
  offer_start TEXT,
  offer_post TEXT,
  code TEXT DEFAULT '',
  created TEXT
);
CREATE INDEX IF NOT EXISTS ix_b_start ON bookings(start);
CREATE TABLE IF NOT EXISTS subscribers (
  user_id INTEGER PRIMARY KEY,
  name TEXT DEFAULT '',
  active INTEGER DEFAULT 1,
  created TEXT
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""

_DT = ("start", "offer_start")
_JSON = ("options", "lines", "extras", "reminders_sent")


def _row_to_booking(r: sqlite3.Row) -> Booking:
    d = dict(r)
    d.pop("created", None)
    for k in _DT:
        d[k] = datetime.fromisoformat(d[k]) if d[k] else None
    for k in _JSON:
        d[k] = json.loads(d[k] or "[]")
    return Booking(**d)


def _code() -> str:
    return "".join(random.choices(string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789", k=5))


class Repo:
    def __init__(self, cfg: Config, path: str | None = None):
        self.cfg = cfg
        path = path or cfg.db_path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)

    # ---------- bookings ----------
    @staticmethod
    def _val(col, v):
        if col in _DT:
            return v.isoformat() if v else None
        if col in _JSON:
            return json.dumps(v, ensure_ascii=False)
        return v

    def add(self, b: Booking) -> Booking:
        b.code = b.code or _code()
        cols = [f.name for f in fields(Booking) if f.name != "id"]
        cur = self.con.execute(
            f"INSERT INTO bookings ({','.join(cols)}, created) VALUES ({','.join('?' * len(cols))}, ?)",
            [self._val(c, getattr(b, c)) for c in cols] + [self.cfg.now().isoformat()],
        )
        self.con.commit()
        b.id = cur.lastrowid
        return b

    def save(self, *bs: Booking) -> None:
        cols = [f.name for f in fields(Booking) if f.name != "id"]
        for b in bs:
            self.con.execute(f"UPDATE bookings SET {','.join(c + '=?' for c in cols)} WHERE id=?",
                             [self._val(c, getattr(b, c)) for c in cols] + [b.id])
        self.con.commit()

    def get(self, bid: int) -> Booking | None:
        r = self.con.execute("SELECT * FROM bookings WHERE id=?", (bid,)).fetchone()
        return _row_to_booking(r) if r else None

    def by_code(self, code: str) -> Booking | None:
        r = self.con.execute("SELECT * FROM bookings WHERE code=?", (code.strip().upper(),)).fetchone()
        return _row_to_booking(r) if r else None

    def between(self, a: datetime, b: datetime) -> list[Booking]:
        rows = self.con.execute("SELECT * FROM bookings WHERE start>=? AND start<? ORDER BY start",
                                (a.isoformat(), b.isoformat())).fetchall()
        return [_row_to_booking(r) for r in rows]

    def window(self, d: date) -> list[Booking]:
        """Записи вчера..послезавтра: хватает, чтобы учесть окна через полночь."""
        a = datetime.combine(d, datetime.min.time())
        return self.between(a - timedelta(days=1), a + timedelta(days=2))

    def day(self, d: date) -> list[Booking]:
        a = datetime.combine(d, datetime.min.time())
        return self.between(a, a + timedelta(days=1))

    def upcoming(self, now: datetime) -> list[Booking]:
        rows = self.con.execute("SELECT * FROM bookings WHERE status='booked' AND start>? ORDER BY start",
                                (now.isoformat(),)).fetchall()
        return [_row_to_booking(r) for r in rows]

    def of_user(self, user_id: int, now: datetime) -> list[Booking]:
        rows = self.con.execute(
            "SELECT * FROM bookings WHERE user_id=? AND status IN ('booked','in_work') AND start>=? ORDER BY start",
            (user_id, (now - timedelta(hours=12)).isoformat())).fetchall()
        return [_row_to_booking(r) for r in rows]

    def mark_reminder(self, b: Booking, offset: int) -> None:
        b.reminders_sent = sorted(set(b.reminders_sent) | {offset})
        self.save(b)

    def clear(self) -> None:
        self.con.execute("DELETE FROM bookings")
        self.con.execute("DELETE FROM kv")
        self.con.commit()

    def count(self) -> int:
        return self.con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]

    # ---------- подписчики рассылки ----------
    def subscribe(self, user_id: int, name: str = "", on: bool = True) -> None:
        self.con.execute(
            "INSERT INTO subscribers (user_id,name,active,created) VALUES (?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET active=excluded.active",
            (user_id, name, int(on), self.cfg.now().isoformat()))
        self.con.commit()

    def is_subscribed(self, user_id: int) -> bool:
        r = self.con.execute("SELECT active FROM subscribers WHERE user_id=?", (user_id,)).fetchone()
        return bool(r and r[0])

    def subscribers(self) -> list[int]:
        return [r[0] for r in self.con.execute("SELECT user_id FROM subscribers WHERE active=1 ORDER BY user_id")]

    # ---------- живая очередь без записи (мастер обновляет кнопками) ----------
    def queue(self) -> int:
        r = self.con.execute("SELECT v FROM kv WHERE k='queue'").fetchone()
        return int(r[0]) if r else 0

    def set_queue(self, n: int) -> int:
        n = max(0, min(int(n), 20))
        self.con.execute("INSERT INTO kv (k,v) VALUES ('queue',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(n),))
        self.con.commit()
        return n
