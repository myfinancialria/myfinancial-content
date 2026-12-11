"""Render a MyFinancial report (JSON) into a clean, colour-coded PNG card.

Colour rule: bullish = green, bearish = red, neutral = blue.
A tone can be given per item ("bull" | "bear" | "neutral"); if missing it is
worked out from the sign of the change/value text (+ → bull, − → bear).

Usage:
    python telegram/render.py report.json out.png      # renders PNG (and out.html)

Report schema (all text is plain text; it is HTML-escaped here):
{
  "slot": "postmarket",
  "title": "Market Close",            # big header text
  "date": "Fri, 11 Dec 2026",
  "badge": "TEST",                    # optional small badge
  "note": "optional grey note under the header",
  "headline": {"text": "...", "tone": "bull"},
  "sections": [
    {"title": "Scoreboard", "type": "stats",
     "items": [{"label": "Nifty 50", "value": "25,941.95", "change": "+222.50", "pct": "+0.87%"}]},
    {"title": "Breadth", "type": "breadth", "advances": 1139, "declines": 1437,
     "extra": [{"label": "52-wk highs", "value": "49"}]},
    {"title": "Nifty movers", "type": "movers",
     "up": [{"label": "Axis Bank", "value": "+2.89%"}], "down": [{"label": "Infosys", "value": "-1.63%"}]},
    {"title": "Index futures", "type": "bars",
     "items": [{"label": "FII", "long": 46560, "short": 131263, "note": "net short 84.7K"}]},
    {"title": "NIFTY options", "type": "rows",
     "items": [{"label": "PCR", "value": "1.15", "tone": "neutral", "note": "puts > calls"}]},
    {"title": "News", "type": "bullets",
     "items": [{"text": "...", "source": "Reuters", "tone": "bear"}]}
  ],
  "caption": "One or two lines for the Telegram caption"
}
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compliance  # noqa: E402

TONES = {
    "bull":    {"fg": "#15803D", "bg": "#ECFDF3", "bd": "#BBF7D0", "arrow": "▲"},
    "bear":    {"fg": "#B91C1C", "bg": "#FEF2F2", "bd": "#FECACA", "arrow": "▼"},
    "neutral": {"fg": "#1D4ED8", "bg": "#EFF6FF", "bd": "#BFDBFE", "arrow": "●"},
}
SLOT_ICON = {"premarket": "PRE-MARKET", "postmarket": "MARKET CLOSE", "fno": "FII/DII · DERIVATIVES"}

e = html.escape


def tone_of(item: dict, *fields: str) -> str:
    t = (item.get("tone") or "").lower()
    if t in TONES:
        return t
    for f in fields:
        v = str(item.get(f) or "").strip()
        if not v:
            continue
        if v[0] in "+▲":
            return "bull"
        if v[0] in "-−▼":
            return "bear"
        m = re.match(r"^\(?\s*([+-−])", v)
        if m:
            return "bull" if m.group(1) == "+" else "bear"
    return "neutral"


def fmt_signed(v: str) -> str:
    v = str(v).strip()
    return v.replace("-", "−", 1) if v.startswith("-") else v


def pill(text: str, tone: str) -> str:
    c = TONES[tone]
    return (f'<span class="pill" style="color:{c["fg"]};background:{c["bg"]};'
            f'border-color:{c["bd"]}">{e(fmt_signed(text))}</span>')


def k(n: float) -> str:
    n = float(n)
    if abs(n) >= 1e7:
        return f"{n/1e7:.2f} Cr"
    if abs(n) >= 1e5:
        return f"{n/1e5:.2f} L"
    if abs(n) >= 1e3:
        return f"{n/1e3:.1f}K"
    return f"{n:,.0f}"


def cmp_txt(v) -> str:
    """CMP shown beside a % change: ₹ plus Indian grouping, 2 decimals."""
    try:
        x = float(str(v).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return str(v)
    whole, frac = f"{x:.2f}".split(".")
    neg = whole.startswith("-")
    whole = whole.lstrip("-")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f'{"-" if neg else ""}₹{whole}.{frac}'


# ------------------------------------------------------------------ sections
def s_stats(sec: dict) -> str:
    tiles = []
    for it in sec.get("items", []):
        t = tone_of(it, "pct", "change")
        c = TONES[t]
        chg = " ".join(x for x in (fmt_signed(it.get("change", "")), f'({fmt_signed(it["pct"])})' if it.get("pct") else "") if x)
        tiles.append(
            f'<div class="tile" style="border-top:4px solid {c["fg"]}">'
            f'<div class="tl">{e(it.get("label",""))}</div>'
            f'<div class="tv">{e(str(it.get("value","")))}</div>'
            + (f'<div class="tc" style="color:{c["fg"]}">{c["arrow"]} {e(chg)}</div>' if chg else "")
            + "</div>")
    return f'<div class="grid">{"".join(tiles)}</div>'


def s_breadth(sec: dict) -> str:
    a, d = int(sec.get("advances", 0)), int(sec.get("declines", 0))
    tot = max(a + d, 1)
    pa = round(100 * a / tot)
    extra = "".join(
        f'<div class="chip"><b>{e(str(x.get("value","")))}</b> {e(x.get("label",""))}</div>'
        for x in sec.get("extra", []))
    return (f'<div class="bar"><div style="width:{pa}%;background:{TONES["bull"]["fg"]}"></div>'
            f'<div style="width:{100-pa}%;background:{TONES["bear"]["fg"]}"></div></div>'
            f'<div class="barlbl"><span style="color:{TONES["bull"]["fg"]}">▲ {a:,} advances</span>'
            f'<span style="color:{TONES["bear"]["fg"]}">{d:,} declines ▼</span></div>'
            + (f'<div class="chips">{extra}</div>' if extra else ""))


def s_movers(sec: dict) -> str:
    def col(items, tone, head):
        c = TONES[tone]
        rows = "".join(
            f'<div class="mv"><span>{e(it.get("label",""))}</span><span class="mvr">'
            + (f'<span class="cmp">{e(cmp_txt(it["cmp"]))}</span>' if it.get("cmp") not in (None, "") else "")
            + f'<b style="color:{c["fg"]}">{e(fmt_signed(it.get("value","")))}</b></span></div>'
            for it in items)
        return (f'<div class="mcol" style="background:{c["bg"]};border-color:{c["bd"]}">'
                f'<div class="mh" style="color:{c["fg"]}">{c["arrow"]} {e(head)}</div>{rows}</div>')
    return (f'<div class="two">{col(sec.get("up", []), "bull", sec.get("up_title", "Gainers"))}'
            f'{col(sec.get("down", []), "bear", sec.get("down_title", "Losers"))}</div>')


def s_bars(sec: dict) -> str:
    out = []
    for it in sec.get("items", []):
        lo, sh = float(it.get("long", 0)), float(it.get("short", 0))
        tot = max(lo + sh, 1)
        pl = 100 * lo / tot
        t = "bull" if pl >= 55 else "bear" if pl <= 45 else "neutral"
        c = TONES[t]
        out.append(
            f'<div class="brow"><div class="bhead"><b>{e(it.get("label",""))}</b>'
            f'<span style="color:{c["fg"]};font-weight:700">{pl:.1f}% long</span></div>'
            f'<div class="bar"><div style="width:{pl:.1f}%;background:{TONES["bull"]["fg"]}"></div>'
            f'<div style="width:{100-pl:.1f}%;background:{TONES["bear"]["fg"]}"></div></div>'
            f'<div class="barlbl"><span>Long {k(lo)}</span>'
            + (f'<span class="muted">{e(it["note"])}</span>' if it.get("note") else "")
            + f'<span>Short {k(sh)}</span></div></div>')
    return "".join(out)


def s_rows(sec: dict) -> str:
    rows = []
    for it in sec.get("items", []):
        t = tone_of(it, "value")
        c = TONES[t]
        rows.append(
            f'<div class="row"><div><div class="rl">{e(it.get("label",""))}</div>'
            + (f'<div class="rn">{e(it["note"])}</div>' if it.get("note") else "")
            + f'</div><div class="rv" style="color:{c["fg"]}">'
            + (f'<span class="cmp">{e(cmp_txt(it["cmp"]))}</span>' if it.get("cmp") not in (None, "") else "")
            + f'{e(fmt_signed(str(it.get("value",""))))}</div></div>')
    return f'<div class="rows">{"".join(rows)}</div>'


def s_bullets(sec: dict) -> str:
    out = []
    for it in sec.get("items", []):
        t = tone_of(it)
        c = TONES[t]
        src = f' <span class="src">{e(it["source"])}</span>' if it.get("source") else ""
        out.append(f'<div class="bl" style="border-left-color:{c["fg"]};background:{c["bg"]}">'
                   f'{e(it.get("text",""))}{src}</div>')
    return "".join(out)


RENDER = {"stats": s_stats, "breadth": s_breadth, "movers": s_movers,
          "bars": s_bars, "rows": s_rows, "bullets": s_bullets}

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Inter','Noto Sans','DejaVu Sans',sans-serif;background:#EEF1F6;color:#0F172A;width:540px;
 -webkit-font-smoothing:antialiased}
.wrap{padding:14px}
.hdr{background:#14274E;color:#fff;border-radius:16px;padding:16px 18px 14px;position:relative;overflow:hidden}
.hdr:after{content:"";position:absolute;right:-40px;top:-40px;width:140px;height:140px;border-radius:50%;
 background:radial-gradient(circle,rgba(233,196,106,.22),rgba(233,196,106,0) 70%)}
.brand{font-size:11px;letter-spacing:.14em;color:#E9C46A;font-weight:700}
.pg{position:absolute;right:16px;bottom:12px;font-size:11px;color:#CBD5E1;font-weight:700}
.title{font-size:24px;font-weight:800;margin-top:4px;letter-spacing:-.01em}
.date{font-size:13px;color:#CBD5E1;margin-top:2px}
.badge{display:inline-block;margin-left:8px;font-size:10px;font-weight:800;letter-spacing:.08em;
 background:#E9C46A;color:#14274E;border-radius:6px;padding:2px 6px;vertical-align:middle}
.note{font-size:11.5px;color:#475569;margin:10px 2px 0;line-height:1.45}
.head{margin-top:12px;border:1px solid;border-radius:14px;padding:12px 14px;font-size:14.5px;
 line-height:1.45;font-weight:600}
.head small{display:block;font-size:10.5px;letter-spacing:.12em;font-weight:800;margin-bottom:4px}
.sec{background:#fff;border-radius:14px;padding:12px 14px 13px;margin-top:10px;border:1px solid #E2E8F0}
.st{font-size:11px;font-weight:800;letter-spacing:.12em;color:#64748B;text-transform:uppercase;margin-bottom:9px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.tile{background:#F8FAFC;border-radius:10px;padding:9px 10px;border:1px solid #E2E8F0}
.tl{font-size:11.5px;color:#64748B;font-weight:600}
.tv{font-size:18px;font-weight:800;margin-top:2px;letter-spacing:-.01em}
.tc{font-size:12.5px;font-weight:700;margin-top:1px}
.bar{display:flex;height:12px;border-radius:6px;overflow:hidden;background:#E2E8F0}
.barlbl{display:flex;justify-content:space-between;font-size:11.5px;margin-top:5px;font-weight:600;color:#334155}
.muted{color:#64748B;font-weight:500}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
.chip{font-size:11.5px;background:#F1F5F9;border-radius:999px;padding:4px 9px;color:#334155}
.two{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.mcol{border:1px solid;border-radius:10px;padding:8px 10px}
.mh{font-size:11px;font-weight:800;letter-spacing:.06em;margin-bottom:4px}
.mv{display:flex;justify-content:space-between;font-size:12.5px;padding:3px 0;gap:6px}
.brow{margin-bottom:10px}.brow:last-child{margin-bottom:0}
.bhead{display:flex;justify-content:space-between;font-size:13px;margin-bottom:5px}
.rows .row{display:flex;justify-content:space-between;align-items:center;padding:7px 0;border-bottom:1px solid #F1F5F9;gap:10px}
.rows .row:last-child{border-bottom:0}
.rl{font-size:13px;font-weight:600}
.rn{font-size:11px;color:#64748B;margin-top:1px}
.rv{font-size:14.5px;font-weight:800;text-align:right;white-space:nowrap}
.mvr{display:flex;gap:8px;align-items:baseline;white-space:nowrap}
.cmp{color:#334155;font-weight:600;font-size:.92em;margin-right:8px}
.mvr .cmp{margin-right:0}
.bl{border-left:4px solid;border-radius:8px;padding:8px 10px;font-size:12.8px;line-height:1.45;margin-bottom:6px}
.bl:last-child{margin-bottom:0}
.src{font-size:10.5px;color:#64748B;font-weight:700;white-space:nowrap}
.pill{border:1px solid;border-radius:999px;padding:1px 7px;font-size:11.5px;font-weight:700}
.legend{display:flex;gap:12px;justify-content:center;margin-top:10px;font-size:10.5px;color:#475569;font-weight:600}
.legend i{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:4px;vertical-align:-1px}
.foot{font-size:9.6px;color:#64748B;line-height:1.45;margin:10px 4px 2px;text-align:center}
.foot b{color:#14274E}
"""


def build_html(rep: dict, sections=None, page=1, pages=1) -> str:
    sections = rep.get("sections", []) if sections is None else sections
    first, last = page == 1, page == pages
    h = (rep.get("headline") or {}) if first else {}
    ht = tone_of(h)
    hc = TONES[ht]
    word = {"bull": "BULLISH", "bear": "BEARISH", "neutral": "NEUTRAL"}[ht]
    parts = [
        f'<div class="hdr"><div class="brand">MYFINANCIAL · {e(SLOT_ICON.get(rep.get("slot",""), ""))}</div>'
        f'<div class="title">{e(rep.get("title",""))}'
        + (f'<span class="badge">{e(rep["badge"])}</span>' if rep.get("badge") else "")
        + f'</div><div class="date">{e(rep.get("date",""))}</div>'
        + (f'<div class="pg">{page} / {pages}</div>' if pages > 1 else "")
        + '</div>'
    ]
    if rep.get("note") and first:
        parts.append(f'<div class="note">{e(rep["note"])}</div>')
    if h.get("text"):
        parts.append(f'<div class="head" style="color:{hc["fg"]};background:{hc["bg"]};border-color:{hc["bd"]}">'
                     f'<small>{hc["arrow"]} {word}</small><span style="color:#0F172A">{e(h["text"])}</span></div>')
    for sec in sections:
        fn = RENDER.get(sec.get("type"))
        if not fn:
            continue
        parts.append(f'<div class="sec"><div class="st">{e(sec.get("title",""))}</div>{fn(sec)}</div>')
    if not last:
        parts.append(f'<div class="legend">Swipe for more → page {page + 1} of {pages}</div>')
    else:
      parts.append(
        '<div class="legend">'
        f'<span><i style="background:{TONES["bull"]["fg"]}"></i>Bullish</span>'
        f'<span><i style="background:{TONES["bear"]["fg"]}"></i>Bearish</span>'
        f'<span><i style="background:{TONES["neutral"]["fg"]}"></i>Neutral</span></div>')
    parts.append(f'<div class="foot"><b>{e(compliance.REG_LINE)}</b>'
                 + (f'<br>{e(compliance.NOT_A_RECO)} {e(compliance.AI_NOTE)} {e(compliance.STANDARD_WARNING)}' if last else '')
                 + '</div>')
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">'
        f'<style>{CSS}</style></head><body><div class="wrap">{"".join(parts)}</div></body></html>')


MAX_PAGE_CSS_PX = 1150   # ~2300 px tall at 2x: stays sharp in Telegram


def _browser(p):
    try:
        return p.chromium.launch(channel="chrome")
    except Exception:  # noqa: BLE001
        return p.chromium.launch()


def _shot(pg, page_html: str, out: Path) -> None:
    pg.set_content(page_html, wait_until="networkidle", timeout=20000)
    pg.wait_for_timeout(250)
    pg.locator(".wrap").screenshot(path=str(out))


def render_pages(rep: dict, out_base: Path) -> list[Path]:
    """Render the report as one or more PNG pages; returns the file paths."""
    from playwright.sync_api import sync_playwright
    secs = rep.get("sections", [])
    out_base.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = _browser(p)
        pg = browser.new_page(viewport={"width": 540, "height": 800}, device_scale_factor=2)
        # measure each section once, in a single-page layout
        pg.set_content(build_html(rep), wait_until="networkidle", timeout=20000)
        heights = pg.eval_on_selector_all(".sec", "els => els.map(e => e.getBoundingClientRect().height + 10)")
        head_h = pg.eval_on_selector(".wrap", "w => { const s = w.querySelector('.sec'); return s ? s.getBoundingClientRect().top : 300 }")
        # greedy pagination: header + sections + footer (~150px) per page
        groups, cur, used = [], [], head_h
        for sec, hgt in zip(secs, heights):
            if cur and used + hgt + 150 > MAX_PAGE_CSS_PX:
                groups.append(cur)
                cur, used = [], 110   # later pages have a compact header
            cur.append(sec)
            used += hgt
        if cur:
            groups.append(cur)
        if len(groups) >= 2 and len(groups[-1]) == 1 and len(groups) > 1:
            pass
        files = []
        for i, g in enumerate(groups, 1):
            out = out_base.with_name(f"{out_base.stem}-{i}.png")
            html_page = build_html(rep, g, i, len(groups))
            out.with_suffix(".html").write_text(html_page)
            _shot(pg, html_page, out)
            files.append(out)
        browser.close()
    return files


def render_png(rep: dict, out_png: Path) -> Path:
    """Single tall image (kept for previews)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = _browser(p)
        pg = browser.new_page(viewport={"width": 540, "height": 800}, device_scale_factor=2)
        _shot(pg, build_html(rep), out_png)
        browser.close()
    return out_png


def validate(rep: dict) -> list[str]:
    errs = []
    for f in ("slot", "title", "date", "sections"):
        if not rep.get(f):
            errs.append(f"missing {f}")
    for i, s in enumerate(rep.get("sections", [])):
        if s.get("type") not in RENDER:
            errs.append(f"section {i} has unknown type {s.get('type')!r}")
    return errs


if __name__ == "__main__":
    rep = json.loads(Path(sys.argv[1]).read_text())
    problems = validate(rep)
    if problems:
        sys.exit("; ".join(problems))
    for f in render_pages(rep, Path(sys.argv[2])):
        print(f)
