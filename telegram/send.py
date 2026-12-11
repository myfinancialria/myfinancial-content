"""Post a prepared report to the MyFinancial Telegram channel at an exact IST time.

Env:
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID   (repo secrets)
  REPORT_JSON        report in telegram/render.py's schema → sent as colour-coded image cards (preferred)
  MESSAGE            Telegram-HTML text, used only when REPORT_JSON is empty (footer appended here)
  POST_AT            "HH:MM" IST — wait until this time, then send. Empty = send now.
  POST_DATE          "YYYY-MM-DD" IST the report is for (guards against stale posts)
  MAX_LATE_MINUTES   refuse to post if we are this many minutes past POST_AT (default 30)
  DRY_RUN            "1" = print only, never send

Exit code is non-zero if nothing was posted, so a failed run shows red in Actions.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compliance  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
LIMIT = 4096


def split_html(text: str, limit: int = LIMIT) -> list[str]:
    """Split on blank lines so no chunk exceeds Telegram's limit or cuts a tag."""
    parts, cur = [], ""
    for block in text.split("\n\n"):
        cand = f"{cur}\n\n{block}" if cur else block
        if len(cand) <= limit:
            cur = cand
            continue
        if cur:
            parts.append(cur)
        while len(block) > limit:  # very long block: hard split on newlines
            cut = block.rfind("\n", 0, limit) or limit
            parts.append(block[:cut])
            block = block[cut:].lstrip("\n")
        cur = block
    if cur:
        parts.append(cur)
    return parts


def check_html(text: str) -> None:
    """Telegram rejects unbalanced tags; fail early with a clear message."""
    for tag in ("b", "i", "u", "s", "code", "pre", "a", "blockquote"):
        opens = len(re.findall(rf"<{tag}(\s[^>]*)?>", text))
        closes = text.count(f"</{tag}>")
        if opens != closes:
            sys.exit(f"Unbalanced <{tag}> tags ({opens} open, {closes} close)")


def wait_until(post_at: str, post_date: str, max_late: int) -> None:
    hh, mm = (int(x) for x in post_at.split(":"))
    day = dt.date.fromisoformat(post_date) if post_date else dt.datetime.now(IST).date()
    target = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)
    now = dt.datetime.now(IST)
    late = (now - target).total_seconds() / 60
    if late > max_late:
        sys.exit(f"Too late: target {target:%Y-%m-%d %H:%M IST}, now {now:%H:%M:%S IST} "
                 f"({late:.0f} min late > {max_late}). Not posting a stale report.")
    wait = (target - now).total_seconds()
    if wait > 0:
        print(f"Waiting {wait/60:.1f} min until {target:%H:%M:%S IST}…", flush=True)
        while wait > 0:
            time.sleep(min(wait, 30))
            wait = (target - dt.datetime.now(IST)).total_seconds()
    print(f"Sending at {dt.datetime.now(IST):%H:%M:%S IST}", flush=True)


def send(chunks: list[str]) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = os.environ["TELEGRAM_CHAT_ID"]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for i, chunk in enumerate(chunks):
        for attempt in range(4):
            r = requests.post(url, json={"chat_id": chat, "text": chunk, "parse_mode": "HTML",
                                         "disable_web_page_preview": True}, timeout=30)
            if r.status_code == 429:
                time.sleep(r.json().get("parameters", {}).get("retry_after", 3) + 1)
                continue
            if not r.ok:
                sys.exit(f"Telegram error on part {i+1}: {r.status_code} {r.text[:300]}")
            break
        time.sleep(1)
    print(f"Posted {len(chunks)} message(s).")


def caption_for(rep: dict) -> str:
    cap = (rep.get("caption") or rep.get("title") or "").strip()
    foot = (f"\n\n<i>{compliance.REGISTRANT} | SEBI RA {compliance.RA_NO} | IA {compliance.IA_NO}. "
            "Market commentary for education, not a recommendation. Investment in securities market "
            "is subject to market risks.</i>")
    head = f"<b>{html.escape(rep.get('title',''))} | {html.escape(rep.get('date',''))}</b>\n"
    body = html.escape(cap)
    room = 1024 - len(head) - len(foot) - 5
    return head + (body[:room] + "…" if len(body) > room else body) + foot


def send_album(files: list[Path], caption: str) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = os.environ["TELEGRAM_CHAT_ID"]
    base = f"https://api.telegram.org/bot{token}"
    for attempt in range(4):
        if len(files) == 1:
            with open(files[0], "rb") as fh:
                r = requests.post(f"{base}/sendPhoto", data={"chat_id": chat, "caption": caption,
                                  "parse_mode": "HTML"}, files={"photo": fh}, timeout=60)
        else:
            media, up = [], {}
            for i, f in enumerate(files[:10]):
                item = {"type": "photo", "media": f"attach://p{i}"}
                if i == 0:
                    item.update(caption=caption, parse_mode="HTML")
                media.append(item)
                up[f"p{i}"] = open(f, "rb")
            r = requests.post(f"{base}/sendMediaGroup", data={"chat_id": chat, "media": json.dumps(media)},
                              files=up, timeout=90)
            for fh in up.values():
                fh.close()
        if r.status_code == 429:
            time.sleep(r.json().get("parameters", {}).get("retry_after", 3) + 1)
            continue
        if not r.ok:
            sys.exit(f"Telegram error: {r.status_code} {r.text[:300]}")
        print(f"Posted {len(files)} image(s).")
        return
    sys.exit("Telegram rate-limited; gave up")


def main() -> int:
    rep_raw = (os.environ.get("REPORT_JSON") or "").strip()
    if rep_raw:
        import render
        rep = json.loads(rep_raw)
        problems = render.validate(rep)
        if problems:
            sys.exit("Bad report: " + "; ".join(problems))
        out = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / f"report-{rep.get('slot','x')}"
        files = render.render_pages(rep, out)
        cap = caption_for(rep)
        print(f"Rendered {len(files)} page(s): {[str(f) for f in files]}")
        if os.environ.get("DRY_RUN") == "1":
            print("DRY RUN caption:\n" + cap)
            return 0
        post_at = (os.environ.get("POST_AT") or "").strip()
        if post_at:
            wait_until(post_at, (os.environ.get("POST_DATE") or "").strip(),
                       int(os.environ.get("MAX_LATE_MINUTES") or 30))
        send_album(files, cap)
        return 0

    msg = (os.environ.get("MESSAGE") or "").strip()
    if not msg:
        sys.exit("MESSAGE is empty")
    if compliance.RA_NO not in msg:
        msg = f"{msg}\n\n{compliance.FOOTER_TELEGRAM}"
    check_html(msg)
    chunks = split_html(msg)
    if os.environ.get("DRY_RUN") == "1":
        print(f"DRY RUN — {len(chunks)} chunk(s):\n")
        print("\n----- next message -----\n".join(chunks))
        return 0
    post_at = (os.environ.get("POST_AT") or "").strip()
    if post_at:
        wait_until(post_at, (os.environ.get("POST_DATE") or "").strip(),
                   int(os.environ.get("MAX_LATE_MINUTES") or 30))
    send(chunks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
