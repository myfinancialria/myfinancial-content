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

## Telegram formatting

Telegram HTML only: `<b>`, `<i>`, `<u>`, `<code>`, `<a href="">`. Escape `&` as
`&amp;`, `<` as `&lt;`, `>` as `&gt;` in text. No Markdown, no tables. Use `•` for
bullets and `▲`/`▼` for up/down. Blank line between sections.

## Templates

### Pre-market (08:00)
```
🌅 <b>Pre-Market Brief | Fri, 12 Dec 2026</b>

<b>The setup</b>
One or two lines: GIFT Nifty gap read + the single biggest overnight driver.

<b>Global cues</b>
• US close: Dow ▲0.4% | S&P 500 ▲0.2% | Nasdaq ▼0.1%
• Asia now: Nikkei ▲0.8% | Hang Seng ▼0.3%
• GIFT Nifty 25,710 (▼0.4%) → indicates gap-down of ~95 pts
• Brent $63.2 (▲1.1%) | Gold $3,690 | Dollar Index 99.1 | US 10Y 4.12% | USD/INR 88.4

<b>India yesterday</b>
• Nifty 50 25,719 (▼0.3%) | Sensex 84,102 (▼0.3%) | Bank Nifty …
• Breadth: 1,210 advances / 1,780 declines | India VIX 11.8

<b>Institutional flows (prev. day, cash)</b>
• FII ▲₹4,986 cr | DII ▲₹3,944 cr

<b>On the calendar today</b>
• Results: …  • Ex-dates: …  • Data/events: …

<b>News that matters</b>
• … (Source)
```

### Post-market (17:00)
```
📊 <b>Market Close | Thu, 11 Dec 2026</b>

<b>The day in one line</b>
How Nifty moved through the session (range, turn, close near high/low).

<b>Scoreboard</b>
• Nifty 50 25,640 ▼79 (▼0.31%) | Sensex … | Bank Nifty …
• Midcap 100 … | Smallcap 100 … | India VIX …

<b>Breadth</b> 1,120 ▲ / 1,890 ▼ | 52-wk highs 41 / lows 63

<b>Sectors</b>
▲ IT +1.2%, Pharma +0.6%  ▼ Metal −1.8%, Realty −1.4%

<b>Nifty movers</b>
▲ … | ▼ …

<b>Most active (value)</b> …

<b>What drove it</b>
• … (Source)

<b>After hours</b> Results/events due tonight or tomorrow morning.
```

### FII/DII + derivatives (20:30)
```
🧭 <b>FII/DII &amp; Derivatives | Thu, 11 Dec 2026</b>

<b>Cash market flows (provisional)</b>
• FII/FPI net ▲₹4,986 cr (buy 19,896 / sell 14,911)
• DII net ▲₹3,944 cr
• 5-day trend: FII net … | DII net …

<b>Index futures — long vs short (contracts)</b>
• FII: 46.6K long / 131.3K short → 26% long (prev 24%), net short 84.7K (▼5.2K)
• Client: … | Pro: … | DII: …

<b>FII index options (change today)</b>
• Calls: long ▲… short ▲… | Puts: long ▲… short ▲…

<b>NIFTY options (expiry 16 Dec)</b>
• Spot 25,640 | PCR 0.86 | Max pain 25,700 | ATM straddle ₹212
• Highest call OI 26,000 (1.2 cr) | Highest put OI 25,500 (98 L)
• Most OI added: calls 25,800, puts 25,600
• India VIX 11.8

<b>SENSEX options (expiry …)</b>
• Same layout as NIFTY.

<b>What the data shows</b>
Two or three neutral lines connecting flows, futures positioning and option OI.
Describe; do not predict.
```
