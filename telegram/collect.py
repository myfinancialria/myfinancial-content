"""Collect the exchange data that the Claude-written Telegram reports need but
cannot fetch from the NSE MCP connector.

Usage (run from repo root, after auto_login.py has written access_token.txt):
    SLOT=premarket  python telegram/collect.py
    SLOT=postmarket python telegram/collect.py
    SLOT=fno        python telegram/collect.py

Writes data/telegram/<YYYY-MM-DD>-<slot>.json (IST date). Every section fails
soft: a missing section is recorded under "errors", never silently zeroed.

Sources
  * NSE holiday master + FII/DII provisional cash  (nseindia.com API)
  * NSE participant-wise F&O open interest         (NSE archives CSV)
  * NIFTY 50 and SENSEX option chains, India VIX,
    GIFT Nifty                                     (Fyers API v3)
  * Global indices / dollar / crude / gold / yields (yfinance)
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import market_data as md  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
OUT_DIR = ROOT / "data" / "telegram"
UA = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
CHAINS = [
    {"name": "NIFTY 50", "underlying": "NSE:NIFTY50-INDEX"},
    {"name": "SENSEX", "underlying": "BSE:SENSEX-INDEX"},
]


def now_ist() -> dt.datetime:
    return dt.datetime.now(IST)


# ---------------------------------------------------------------- NSE helpers
def nse_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(UA)
    try:
        s.get("https://www.nseindia.com", timeout=15)
        time.sleep(1)
    except Exception as e:  # noqa: BLE001
        print(f"NSE warm-up failed: {e}", file=sys.stderr)
    return s


def trading_holidays(s: requests.Session) -> dict[str, str]:
    r = s.get("https://www.nseindia.com/api/holiday-master?type=trading", timeout=20)
    r.raise_for_status()
    out = {}
    for row in r.json().get("CM", []):
        d = dt.datetime.strptime(row["tradingDate"], "%d-%b-%Y").date().isoformat()
        out[d] = row.get("description", "")
    return out


def fii_dii_cash(s: requests.Session) -> list[dict]:
    """NSE provisional cash-market FII/FPI and DII figures (₹ crore)."""
    r = s.get("https://www.nseindia.com/api/fiidiiTradeReact", timeout=20)
    r.raise_for_status()
    rows = []
    for x in r.json():
        rows.append({
            "category": x.get("category"),
            "date": x.get("date"),
            "buy_cr": float(x.get("buyValue") or 0),
            "sell_cr": float(x.get("sellValue") or 0),
            "net_cr": float(x.get("netValue") or 0),
        })
    return rows


def participant_oi(day: dt.date) -> dict | None:
    """Participant-wise OI (contracts) for Client / DII / FII / Pro."""
    import pandas as pd
    stamp = day.strftime("%d%m%Y")
    for host in ("https://nsearchives.nseindia.com", "https://archives.nseindia.com"):
        url = f"{host}/content/nsccl/fao_participant_oi_{stamp}.csv"
        try:
            r = requests.get(url, headers={**UA, "Accept": "text/csv,*/*"}, timeout=20)
        except Exception as e:  # noqa: BLE001
            print(f"participant OI {url}: {e}", file=sys.stderr)
            continue
        if r.status_code != 200 or "Client Type" not in r.text[:600]:
            continue
        lines = [l for l in r.text.splitlines() if l.strip()]
        hdr = next(i for i, l in enumerate(lines) if l.lower().startswith("client type"))
        df = pd.read_csv(io.StringIO("\n".join(lines[hdr:])))
        df.columns = [c.strip() for c in df.columns]
        out = {}
        for _, row in df.iterrows():
            who = str(row["Client Type"]).strip().upper()
            if who not in ("CLIENT", "DII", "FII", "PRO"):
                continue
            g = lambda k: int(str(row[k]).replace(",", "").strip())  # noqa: E731
            fl, fs = g("Future Index Long"), g("Future Index Short")
            out[who] = {
                "index_fut_long": fl,
                "index_fut_short": fs,
                "index_fut_net": fl - fs,
                "index_fut_long_pct": round(100 * fl / (fl + fs), 1) if fl + fs else None,
                "index_call_long": g("Option Index Call Long"),
                "index_call_short": g("Option Index Call Short"),
                "index_put_long": g("Option Index Put Long"),
                "index_put_short": g("Option Index Put Short"),
                "stock_fut_long": g("Future Stock Long"),
                "stock_fut_short": g("Future Stock Short"),
                "total_long": g("Total Long Contracts"),
                "total_short": g("Total Short Contracts"),
            }
        if out:
            return {"date": day.isoformat(), "source": url, "by_participant": out}
    return None


def participant_oi_with_change(today: dt.date, holidays: dict[str, str]) -> dict:
    cur = participant_oi(today)
    prev_day = today - dt.timedelta(days=1)
    while prev_day.weekday() >= 5 or prev_day.isoformat() in holidays:
        prev_day -= dt.timedelta(days=1)
    prev = participant_oi(prev_day)
    if cur and prev:
        for who, v in cur["by_participant"].items():
            p = prev["by_participant"].get(who)
            if not p:
                continue
            v["change_vs_prev"] = {k: v[k] - p[k] for k in v
                                   if isinstance(v[k], int) and k in p}
    return {"today": cur, "previous": prev, "previous_date": prev_day.isoformat()}


# -------------------------------------------------------------- Fyers helpers
def analyse_chain(chain_data: dict) -> dict | None:
    """Nearest-expiry chain summary: spot, PCR, max pain, OI walls, OI build-up."""
    import pandas as pd
    if not chain_data:
        return None
    chain = chain_data.get("optionsChain", [])
    spot_row = next((r for r in chain if r.get("strike_price", -1) == -1), None)
    opts = [r for r in chain if r.get("option_type") in ("CE", "PE")]
    if not spot_row or not opts:
        return None
    spot = float(spot_row["ltp"])
    df = pd.DataFrame(opts)
    for col in ("oi", "oich", "volume", "ltp"):
        if col not in df:
            df[col] = 0
    df = df.rename(columns={"strike_price": "strike"})
    ce = df[df.option_type == "CE"].sort_values("strike")
    pe = df[df.option_type == "PE"].sort_values("strike")
    strikes = sorted(set(ce.strike) & set(pe.strike))
    pain = {k: sum(max(0, k - s) * o for s, o in zip(ce.strike, ce.oi))
               + sum(max(0, s - k) * o for s, o in zip(pe.strike, pe.oi))
            for k in strikes}
    atm = float(ce.iloc[(ce.strike - spot).abs().argmin()].strike)

    def top(d, col, n=3, asc=False):
        d = d.nsmallest(n, col) if asc else d.nlargest(n, col)
        return [{"strike": float(r.strike), "oi": int(r.oi), "oi_change": int(r.oich),
                 "ltp": float(r.ltp)} for _, r in d.iterrows()]

    ce_oi, pe_oi = float(ce.oi.sum()), float(pe.oi.sum())
    expiries = chain_data.get("expiryData") or [{}]
    return {
        "expiry": expiries[0].get("date"),
        "spot": round(spot, 2),
        "spot_change": float(spot_row.get("ltpch") or 0),
        "spot_change_pct": float(spot_row.get("ltpchp") or 0),
        "atm_strike": atm,
        "atm_straddle": round(float(ce[ce.strike == atm].ltp.sum() + pe[pe.strike == atm].ltp.sum()), 2),
        "max_pain": float(min(pain, key=pain.get)) if pain else None,
        "pcr_oi": round(pe_oi / ce_oi, 2) if ce_oi else None,
        "total_call_oi": int(ce_oi), "total_put_oi": int(pe_oi),
        "total_call_oi_change": int(ce.oich.sum()), "total_put_oi_change": int(pe.oich.sum()),
        "highest_call_oi": top(ce, "oi"), "highest_put_oi": top(pe, "oi"),
        "call_oi_added": top(ce, "oich"), "put_oi_added": top(pe, "oich"),
        "call_oi_shed": top(ce, "oich", asc=True), "put_oi_shed": top(pe, "oich", asc=True),
        "strikes_covered": len(strikes),
    }


def option_chains(fy) -> dict:
    out = {}
    for c in CHAINS:
        r = fy.optionchain(data={"symbol": c["underlying"], "strikecount": 20, "timestamp": ""})
        if r.get("code") != 200 and r.get("s") != "ok":
            raise RuntimeError(f"{c['name']}: {r.get('message')}")
        out[c["name"]] = analyse_chain(r.get("data"))
    return out


def vix(fy) -> dict:
    q = md.fyers_quotes(fy, ["NSE:INDIAVIX-INDEX"])
    return q.get("NSE:INDIAVIX-INDEX", {})


INDEX_QUOTES = {"NIFTY 50": "NSE:NIFTY50-INDEX", "SENSEX": "BSE:SENSEX-INDEX",
                "NIFTY BANK": "NSE:NIFTYBANK-INDEX", "INDIA VIX": "NSE:INDIAVIX-INDEX"}


def index_quotes(fy) -> dict:
    q = md.fyers_quotes(fy, list(INDEX_QUOTES.values()))
    return {name: q.get(sym, {}) for name, sym in INDEX_QUOTES.items()}


# ------------------------------------------------------------------- runner
def section(store: dict, errors: dict, name: str, fn):
    try:
        store[name] = fn()
    except Exception as e:  # noqa: BLE001
        errors[name] = f"{type(e).__name__}: {e}"
        print(f"[{name}] FAILED: {errors[name]}", file=sys.stderr)


def main() -> int:
    slot = (os.environ.get("SLOT") or (sys.argv[1] if len(sys.argv) > 1 else "")).strip()
    if slot not in ("premarket", "postmarket", "fno"):
        sys.exit("SLOT must be premarket | postmarket | fno")
    t = now_ist()
    today = t.date()
    data: dict = {"slot": slot, "date": today.isoformat(),
                  "collected_at_ist": t.strftime("%Y-%m-%d %H:%M:%S IST")}
    errors: dict = {}

    s = nse_session()
    section(data, errors, "nse_holidays", lambda: trading_holidays(s))
    hol = data.get("nse_holidays") or {}
    data["is_trading_day"] = today.weekday() < 5 and today.isoformat() not in hol
    data["holiday_name"] = hol.get(today.isoformat())

    fy = None
    try:
        fy = md.fyers_client()
    except SystemExit as e:
        errors["fyers_login"] = str(e)

    if slot in ("premarket", "postmarket"):
        section(data, errors, "global", md.fetch_global)
        if fy:
            section(data, errors, "index_quotes_fyers", lambda: index_quotes(fy))
    if slot == "premarket":
        if fy:
            section(data, errors, "gift_nifty", lambda: md.fetch_gift_nifty(fy))
        section(data, errors, "fii_dii_cash_latest", lambda: fii_dii_cash(s))
        section(data, errors, "results_today", md.fetch_results_today)
        section(data, errors, "corp_actions_today", md.fetch_corp_actions_today)
    if slot == "fno":
        section(data, errors, "fii_dii_cash", lambda: fii_dii_cash(s))
        section(data, errors, "participant_oi",
                lambda: participant_oi_with_change(today, hol))
        if fy:
            section(data, errors, "option_chains", lambda: option_chains(fy))
            section(data, errors, "index_quotes_fyers", lambda: index_quotes(fy))

    if not fy:
        for k in ("option_chains", "index_quotes_fyers", "gift_nifty"):
            errors.setdefault(k, "Fyers login unavailable")
    data["errors"] = errors

    # Freshness flags for the evening report.
    if slot == "fno":
        cash = data.get("fii_dii_cash") or []
        stamp = today.strftime("%d-%b-%Y")
        data["fii_dii_is_today"] = any(r.get("date") == stamp for r in cash)
        po = (data.get("participant_oi") or {}).get("today")
        data["participant_oi_is_today"] = bool(po and po.get("date") == today.isoformat())

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{today.isoformat()}-{slot}.json"
    out.write_text(json.dumps(data, indent=2, default=str))
    print(f"wrote {out.relative_to(ROOT)}  errors={list(errors)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
