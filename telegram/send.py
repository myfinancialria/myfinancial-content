"""Post a prepared report to the MyFinancial Telegram channel at an exact IST time.

Env:
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID   (repo secrets)
  MESSAGE            Telegram-HTML text (the official SEBI footer is appended here)
  POST_AT            "HH:MM" IST — wait until this time, then send. Empty = send now.
  POST_DATE          "YYYY-MM-DD" IST the report is for (guards against stale posts)
  MAX_LATE_MINUTES   refuse to post if we are this many minutes past POST_AT (default 30)
  DRY_RUN            "1" = print only, never send

Exit code is non-zero if nothing was posted, so a failed run shows red in Actions.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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


def main() -> int:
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
