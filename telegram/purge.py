"""Delete every post in the Telegram channel (TELEGRAM_CHAT_ID) via the admin bot.

Walks message ids 1..MAX_ID in batches of 100 with deleteMessages; ids that do not
exist are skipped by Telegram. If a batch is refused, falls back to one-by-one.
Requires CONFIRM == "DELETE ALL".
"""
import os, sys, time, requests

if os.environ.get("CONFIRM") != "DELETE ALL":
    sys.exit("CONFIRM must be 'DELETE ALL'")
tok, chat = os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
base = f"https://api.telegram.org/bot{tok}"
max_id = int(os.environ.get("MAX_ID") or 20000)

class _R:
    ok = False
    status_code = 0
    def json(self): return {"description": "network error"}

def call(method, payload):
    r = _R()
    for attempt in range(6):
        try:
            r = requests.post(f"{base}/{method}", json=payload, timeout=30)
        except requests.RequestException as ex:
            print(f"retry {method} after {type(ex).__name__}", flush=True)
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code == 429:
            time.sleep(r.json().get("parameters", {}).get("retry_after", 2) + 1); continue
        return r
    return r

batches_ok = singles_ok = singles_fail = 0
fail_examples = []
for start in range(1, max_id + 1, 100):
    ids = list(range(start, min(start + 100, max_id + 1)))
    r = call("deleteMessages", {"chat_id": chat, "message_ids": ids})
    if r.ok and r.json().get("ok"):
        batches_ok += 1
        if start % 2000 == 1:
            print(f"..through id {start + 99}", flush=True)
        continue
    for i in ids:
        r1 = call("deleteMessage", {"chat_id": chat, "message_id": i})
        if r1.ok:
            singles_ok += 1
        else:
            d = r1.json().get("description", "")
            if "not found" not in d.lower():
                singles_fail += 1
                if len(fail_examples) < 10:
                    fail_examples.append((i, d))
print(f"batches ok: {batches_ok}, single deletes ok: {singles_ok}, failed: {singles_fail}")
for i, d in fail_examples:
    print(f"  id {i}: {d}")
