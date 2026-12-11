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
    out, errs = {}, []
    for c in CHAINS:
        r = fy.optionchain(data={"symbol": c["underlying"], "strikecount": 20, "timestamp": ""})
        if r.get("code") != 200 and r.get("s") != "ok":
            errs.append(f"{c['name']}: {r.get('message')}")
            continue
        res = analyse_chain(r.get("data"))
        if res:
            res["source"] = "Fyers"
            out[c["name"]] = res
    if errs and not out:
        raise RuntimeError("; ".join(errs))
    return out


def vix(fy) -> dict:
    q = md.fyers_quotes(fy, ["NSE:INDIAVIX-INDEX"])
    return q.get("NSE:INDIAVIX-INDEX", {})


INDEX_QUOTES = {"NIFTY 50": "NSE:NIFTY50-INDEX", "SENSEX": "BSE:SENSEX-INDEX",
                "NIFTY BANK": "NSE:NIFTYBANK-INDEX", "INDIA VIX": "NSE:INDIAVIX-INDEX"}


def index_quotes(fy) -> dict:
    q = md.fyers_quotes(fy, list(INDEX_QUOTES.values()))
    return {name: q.get(sym, {}) for name, sym in INDEX_QUOTES.items()}


# ------------------------------------------------- exchange fallbacks (no Fyers)
def _summarise(rows: list[dict], spot: float, expiry: str, src: str) -> dict:
    """rows: [{strike, ce_oi, ce_chg, ce_ltp, pe_oi, pe_chg, pe_ltp}] for one expiry."""
    ce = [{"oi": r["ce_oi"], "oich": r["ce_chg"], "ltp": r["ce_ltp"],
           "option_type": "CE", "strike_price": r["strike"]} for r in rows]
    pe = [{"oi": r["pe_oi"], "oich": r["pe_chg"], "ltp": r["pe_ltp"],
           "option_type": "PE", "strike_price": r["strike"]} for r in rows]
    # keep 20 strikes either side of spot, like the Fyers request
    strikes = sorted(r["strike"] for r in rows)
    if strikes:
        atm_i = min(range(len(strikes)), key=lambda i: abs(strikes[i] - spot))
        keep = set(strikes[max(0, atm_i - 20): atm_i + 21])
        ce = [x for x in ce if x["strike_price"] in keep]
        pe = [x for x in pe if x["strike_price"] in keep]
    out = analyse_chain({"optionsChain": [{"strike_price": -1, "ltp": spot}] + ce + pe,
                         "expiryData": [{"date": expiry}]})
    if out:
        out["source"] = src
    return out


def nse_nifty_chain(s: requests.Session) -> dict:
    info = s.get("https://www.nseindia.com/api/option-chain-contract-info?symbol=NIFTY", timeout=20)
    info.raise_for_status()
    expiry = info.json()["expiryDates"][0]
    r = s.get("https://www.nseindia.com/api/option-chain-v3",
              params={"type": "Indices", "symbol": "NIFTY", "expiry": expiry}, timeout=25)
    r.raise_for_status()
    rec = r.json()["records"]
    rows = []
    for x in rec["data"]:
        ce, pe = x.get("CE") or {}, x.get("PE") or {}
        rows.append({"strike": float(x["strikePrice"]),
                     "ce_oi": int(ce.get("openInterest") or 0), "ce_chg": int(ce.get("changeinOpenInterest") or 0),
                     "ce_ltp": float(ce.get("lastPrice") or 0),
                     "pe_oi": int(pe.get("openInterest") or 0), "pe_chg": int(pe.get("changeinOpenInterest") or 0),
                     "pe_ltp": float(pe.get("lastPrice") or 0)})
    return _summarise(rows, float(rec["underlyingValue"]), expiry, "NSE option-chain API")


def bse_sensex_chain() -> dict:
    """SENSEX options from BSE, with retries: BSE's CDN sometimes refuses a runner IP."""
    last = None
    for attempt in range(4):
        try:
            return _bse_sensex_chain_once()
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"BSE attempt {attempt+1} failed: {str(e)[:120]}", file=sys.stderr)
            time.sleep(8 * (attempt + 1))
    raise RuntimeError(f"BSE unavailable after retries: {str(last)[:300]}")


def _bse_sensex_chain_once() -> dict:
    """SENSEX index options from BSE's public option-chain API (nearest expiry)."""
    h = {**UA, "Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com",
         "Accept": "application/json, text/plain, */*"}
    base = "https://api.bseindia.com/BseIndiaAPI/api"
    sess = requests.Session()
    sess.headers.update(h)
    try:
        sess.get("https://www.bseindia.com/markets/Derivatives/DeriReports/DeriOptionchain.html", timeout=15)
    except Exception:  # noqa: BLE001
        pass
    debug = {}
    expiry = None
    ex = sess.get(f"{base}/ddlExpiry_IV/w", params={"ProductType": "IO", "scrip_cd": "1"},
                      timeout=20)
    debug["expiry"] = ex.text[:400]
    js = ex.json() if ex.ok else {}
    # Response holds several tables; the expiry list is the one with an *Expir* key.
    for tbl in (js.values() if isinstance(js, dict) else []):
        if isinstance(tbl, list):
            vals = [v for row in tbl if isinstance(row, dict)
                    for k, v in row.items() if "expir" in k.lower() and v]
            if vals:
                expiry = vals[0]
                break
    if not expiry:
        raise RuntimeError(f"BSE expiry not found: {debug['expiry']}")
    r = sess.get(f"{base}/DerivOptionChain_IV/w",
                     params={"Expiry": expiry or "", "scrip_cd": "1", "strprice": "0"}, timeout=25)
    debug["chain"] = r.text[:300]
    j = r.json() if r.ok else {}
    data = j.get("Table") or []
    if not data:
        raise RuntimeError(f"BSE chain empty. debug={json.dumps(debug)[:900]}")
    f = lambda v: float(str(v or 0).replace(",", "") or 0)  # noqa: E731
    rows = [{"strike": f(x.get("Strike_Price1") or x.get("Strike_Price")),
             "ce_oi": int(f(x.get("C_Open_Interest"))), "ce_chg": int(f(x.get("C_Absolute_Change_OI"))),
             "ce_ltp": f(x.get("C_Last_Trd_Price")),
             "pe_oi": int(f(x.get("Open_Interest"))), "pe_chg": int(f(x.get("Absolute_Change_OI"))),
             "pe_ltp": f(x.get("Last_Trd_Price"))} for x in data]
    spot = f(data[0].get("UlaValue"))
    out = _summarise([r_ for r_ in rows if r_["strike"] > 0], spot,
                     expiry or str(data[0].get("End_TimeStamp") or data[0].get("ExpiryDate") or ""),
                     "BSE option-chain API")
    if out is None:
        raise RuntimeError(f"BSE chain unparsed. keys={sorted(data[0].keys())} debug={json.dumps(debug)[:600]}")
    out["raw_first_row"] = {k: data[0][k] for k in list(data[0])[:30]}
    return out


YF_INDEX = {"NIFTY 50": "^NSEI", "SENSEX": "^BSESN", "NIFTY BANK": "^NSEBANK", "INDIA VIX": "^INDIAVIX"}


def index_quotes_yf() -> dict:
    return {name: md.yf_quote(t) for name, t in YF_INDEX.items()}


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
        # Exchange sources first (NSE for NIFTY, BSE for SENSEX); Fyers only as backup.
        ch = {}
        section(ch, errors, "NIFTY 50", lambda: nse_nifty_chain(s))
        section(ch, errors, "SENSEX", bse_sensex_chain)
        if fy and (not ch.get("NIFTY 50") or not ch.get("SENSEX")):
            section(data, errors, "option_chains_fyers", lambda: option_chains(fy))
            for k, v in (data.pop("option_chains_fyers", None) or {}).items():
                ch.setdefault(k, v) if ch.get(k) else ch.__setitem__(k, v)
        data["option_chains"] = ch
        if fy:
            section(data, errors, "index_quotes_fyers", lambda: index_quotes(fy))

    # Fallbacks when Fyers is down or over its daily quota.
    def _empty_quotes():
        q = data.get("index_quotes_fyers") or {}
        return not any((v or {}).get("lp") for v in q.values())
    if _empty_quotes():
        section(data, errors, "index_quotes_yf", index_quotes_yf)

    if not fy:
        for k in ("index_quotes_fyers", "gift_nifty"):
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
