# Tyre service 24/7: proposal, demos and a working booking bot

A commercial proposal with live demos, made for a 24-hour tyre service in Minsk (54A Landera St, by the MKAD ring road, Kurasovshchina). The business has no brand name, site or social accounts, so the demos call it «Шиномонтаж 24/7 у МКАД» (one field in `bot/prices.json`). The demos are concepts. They were made without the business's involvement.

Live: https://guzerchuk.site/demo/shina24/

| Path | What it is |
| --- | --- |
| `public/index.html` | Commercial proposal (КП): pains from their Google reviews, the offer, embedded demos, price, timeline |
| `public/site/` | One-page site: price calculator (vehicle type, radius, job, options, itemized total with what is and is not included), booking on free 30-minute slots 24/7, price table by radius, how to get there, Google rating. Talks to `../api/`, falls back to local mock data |
| `public/site/engine.js` | JS port of the bot's pricing and slot engine (shared by the site and the bot emulator, checked against Python by tests) |
| `public/bot/` | Web emulator of the Telegram bot, client and master sides: calculator, booking, reminder with «Еду / Опаздываю / Перенести», queue recalculation, live walk-in queue, extra work proposed by the master and approved by the client, final receipt, broadcast of free slots. «Сценарий» autoplays the main flow |
| `public/insta/` | Instagram Direct automation emulator (generic `index.html`, brand data in `brand.js`; the handle is a placeholder) |
| `public/data/prices.json` | Copy of `bot/prices.json`: price matrix vehicle x radius x job, options, included/excluded, posts, slot config (approximate values) |
| `public/tokens.css` | Shared design tokens (asphalt dark, road-marking yellow, Russo One + Golos Text) |
| `public/img/` | Stock photos from Wikimedia Commons; see `img/CREDITS.txt` for licenses |
| `bot/` | The real bot: Python 3.11 + aiogram 3 + FastAPI + SQLite, pytest suite, Docker. See `bot/README.md` (Russian) |
| `SHOWCASE.md` | 2-minute demo script and questions for the owner (Russian) |

The web pages are static HTML/CSS/JS with no build step:

```bash
cd public && python3 -m http.server 8080
```

Deploy the pages with `./deploy.sh`. The bot is not deployed: it needs a token from @BotFather (see `bot/README.md`).

Author: Dmitry Guzerchuk, [guzerchuk.site](https://guzerchuk.site), [@guzerchuk](https://t.me/guzerchuk)
