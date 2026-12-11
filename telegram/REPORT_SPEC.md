# MyFinancial HQ — Telegram report spec

The Claude scheduled tasks read this file before writing each report. Edit this
file to change the style; no code change is needed.

Three posts per trading day (Mon–Fri, NSE trading days only):

| Slot | Posts at (IST) | Task starts (IST) |
|---|---|---|
| `premarket` | 08:00 | 07:15 |
| `postmarket` | 17:00 | 16:10 |
| `fno` (FII/DII + long/short + NIFTY & SENSEX options) | 20:30 | 19:20 |

Nothing else is posted to the channel.

## Who it's for and the voice

Readers: high-income salaried professionals, NRIs, founders, and active market
participants who follow MyFinancial. They want the numbers and what changed, fast.

- Analytical and number-first. Every line carries a number or a fact.
- Plain English. Define a term once if it's jargon (PCR, max pain).
- Calm and neutral. No hype, no emojis beyond the one in the title, no "🚀".
- Short: one Telegram message, aim for 1,800–3,000 characters. Hard cap 3,800.
- Descriptive, not predictive: "GIFT Nifty points to a gap-down of about 90
  points", never "Nifty will fall".

## Data rules (accuracy first)

1. **Indian cash-market numbers come from the NSE MCP connector** (Nseindia MCP
   tools). Quote them exactly as returned; do not re-round or re-rank.
2. **Option chains, participant long/short OI, FII/DII cash, GIFT Nifty, global
   cues and SENSEX** come from the collected file `data/telegram/<date>-<slot>.json`
   (NSE archives/API, Fyers, yfinance).
3. Cross-check NIFTY 50 between NSE MCP and the collected Fyers quote. If they
   differ by more than 0.1%, use NSE MCP.
4. Never take a market number from memory or from a news article. If a figure is
   missing from both sources, leave that line out. Never print 0 for missing data.
5. If `is_trading_day` is false in the collected file, or NSE MCP shows no
   session for today, post nothing.
6. Convert units for readability: ₹ crore with commas (₹4,985 cr); contracts in
   thousands ("1.31 lakh contracts" or "131K").

## News rules

- Search the web for the last 18 hours (pre-market: overnight; post-market and
  fno: since 09:00 IST today).
- Keep only items that can move Indian markets or a large stock: RBI/SEBI/
  government policy, big-cap results and orders, global macro (Fed, US data,
  crude, dollar), large FII moves, sector-wide news.
- 3–5 items, one line each: what happened + why it matters to Indian markets.
  Name the source in brackets, e.g. (Reuters), (Moneycontrol), (NSE filing).
- Credible sources only: exchange/regulator sites, Reuters, Bloomberg, Mint,
  Economic Times, Business Standard, Moneycontrol, CNBC-TV18, company filings.
- Never copy sentences from articles; write the line yourself.

## Compliance (SEBI RA INH000033053 · IA INA000023162)

- Public market commentary for education. Not a research report, not advice.
- No buy/sell/hold calls, no targets, no stop-losses, no "levels to trade", no
  stock picks, no predictions of where prices will go.
- OI walls may be described as where open interest is concentrated, not as
  "support/resistance that will hold".
- Do not add a disclaimer; `telegram/send.py` appends the official footer.

## Output format: colour-coded image cards

Reports are posted as image cards (an album of 1–3 pages), rendered by
`telegram/render.py` from a JSON report. Write the JSON, not Telegram HTML.

Colour rule: **bullish = green, bearish = red, neutral = blue.** Set `"tone"` to
`"bull"`, `"bear"` or `"neutral"` on the headline and on every bullet. For stats,
rows and movers the colour comes from the sign of the change (+ green, − red);
set `"tone": "neutral"` on anything that is not directional (VIX, PCR, max pain,
turnover, USD/INR, yields). Tone describes what the number did, not a forecast.

Keep it scannable: short labels, one idea per bullet (max ~25 words), 6–9 sections.
Plain text only inside JSON strings (no HTML, no Markdown). Write minus signs as "-".

Schema (see the docstring in `telegram/render.py`):
```json
{
  "slot": "premarket | postmarket | fno",
  "title": "Pre-Market Brief | Market Close | FII/DII & Derivatives",
  "date": "Mon, 14 Dec 2026",
  "note": "optional grey line, e.g. which NSE data was not yet published",
  "headline": {"text": "one or two sentences: the story of the session", "tone": "bull"},
  "sections": [
    {"title": "Scoreboard", "type": "stats", "items": [{"label": "Nifty 50", "value": "25,941.95", "change": "+222.50", "pct": "+0.87%"}]},
    {"title": "Breadth", "type": "breadth", "advances": 1139, "declines": 1437, "extra": [{"label": "52-wk highs", "value": "49"}]},
    {"title": "Nifty 50 movers", "type": "movers", "up": [{"label": "Axis Bank", "cmp": "1284.60", "value": "+2.89%"}], "down": [{"label": "Infosys", "cmp": "1598.15", "value": "-1.63%"}]},
    {"title": "Index futures · long vs short", "type": "bars", "items": [{"label": "FII", "long": 46560, "short": 131263, "note": "net short 84.7K"}]},
    {"title": "NIFTY options · expiry 15 Dec", "type": "rows", "items": [{"label": "PCR (OI)", "value": "1.15", "tone": "neutral"}]},
    {"title": "News that matters", "type": "bullets", "items": [{"text": "...", "source": "Reuters", "tone": "bear"}]}
  ],
  "caption": "1–2 plain sentences for the Telegram caption (max 600 characters)"
}
```
**CMP rule:** every stock or index that shows a % change must also show its
current market price. In `movers` and `rows` items for stocks, add `"cmp"` (the
last traded / closing price as a number string, e.g. "1284.60"); the renderer
prints it as ₹1,284.60 next to the % change. Take CMP from the same NSE MCP call
as the % change (cm_get_stock_quote, cm_get_live_gainers/losers, closing bell,
get_index_movers, get_bulk_quote) so both numbers match. In `stats` tiles the
`value` is already the level. Omit `cmp` only for non-price rows (sectors, OI walls,
PCR, flows) — never invent or estimate it.
`movers` also accepts `up_title` / `down_title` (e.g. "Put OI walls" / "Call OI walls").
Do not add a disclaimer: the renderer adds the SEBI RA/IA footer to the image and the caption.

## Section plan per report

### Pre-market (08:00)
1. headline: GIFT Nifty gap read + the biggest overnight driver
2. `stats` US close (Dow, S&P 500, Nasdaq) + Nikkei/GIFT Nifty
3. `rows` Global cues: Brent, gold, Dollar Index, US 10Y, USD/INR, Hang Seng/Shanghai
4. `stats` India yesterday: Nifty 50, Bank Nifty, Midcap 100, Smallcap 100
5. `breadth` previous day (+ India VIX, weakest/strongest sector as chips)
6. `rows` Institutional flows (prev day, cash): FII/FPI net, DII net (buy/sell in note)
7. `bullets` On the calendar today (results, ex-dates, data/events) — tone neutral
8. `bullets` News that matters (3–5, with source)

### Post-market (17:00)
1. headline: how Nifty moved through the session
2. `stats` Scoreboard: Nifty 50, Sensex, Bank Nifty, India VIX (neutral), Midcap 150, Smallcap 250
3. `breadth` with chips: sectors up of total, 52-wk highs, 52-wk lows
4. `movers` Sectors: best sector's top stocks vs worst sector's
5. `movers` Nifty 50 movers
6. `rows` Stocks in focus: most active by value + unusual moves (note = why/what)
7. `bullets` What drove it (3–5, with source)
8. `rows` Turnover (neutral)

### FII/DII + derivatives (20:30)
1. headline: the single clearest message from flows + positioning (usually neutral)
2. `rows` Cash market flows: FII net, DII net, 5-session totals
3. `bars` Index futures long vs short: FII, Client, Pro, DII
4. `rows` FII index options: calls and puts, net long/short
5. `stats` NIFTY options: close, PCR, max pain, ATM straddle
6. `movers` NIFTY OI walls: up = put walls/additions, down = call walls/additions
7. `stats` SENSEX options: close, PCR, max pain, India VIX
8. `movers` SENSEX OI walls
9. `bullets` What the data shows (2–3, descriptive, no forecasts)
