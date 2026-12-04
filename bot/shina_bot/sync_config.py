"""Копирует bot/prices.json в public/data/prices.json (сайт и эмулятор читают ту же копию)."""
from __future__ import annotations

import shutil

from .config import BOT_DIR, DEFAULT_CONFIG

TARGET = BOT_DIR.parent / "public" / "data" / "prices.json"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DEFAULT_CONFIG, TARGET)
    print(f"copied -> {TARGET}")


if __name__ == "__main__":
    main()
