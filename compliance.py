"""Single source of truth for SEBI registration details and disclosures.

Every generator, site builder and Telegram poster imports from here, so a
change to the registration wording only ever needs to be made in this file.
"""

REGISTRANT = "Nithin P (MyFinancial)"
RA_NO = "INH000033053"
IA_NO = "INA000023162"
CONTACT = "nithin@myfinancial.in · +91 95449 27559"

REG_LINE = (
    f"{REGISTRANT} · SEBI Registered Research Analyst {RA_NO} · "
    f"SEBI Registered Investment Adviser {IA_NO}"
)

# SEBI-mandated wording for registered intermediaries.
STANDARD_WARNING = (
    "Registration granted by SEBI and certification from NISM in no way "
    "guarantee performance of the intermediary or provide any assurance of "
    "returns to investors. Investment in securities market is subject to "
    "market risks. Read all the related documents carefully before investing."
)

AI_NOTE = "Prepared with the help of AI tools from exchange and public data."

# Public, non-personalised content: commentary only, never a call.
NOT_A_RECO = (
    "This is general market commentary for education. It is not a research "
    "report, a recommendation to buy, sell or hold any security, or "
    "personalised investment advice."
)

# Plain-text / markdown footer for articles.
FOOTER_MD = (
    f"*{REG_LINE}. {NOT_A_RECO} {AI_NOTE} {STANDARD_WARNING}*"
)

# HTML footer for the website.
FOOTER_HTML = (
    f'<p class="disclaimer"><strong>{REG_LINE}.</strong> {NOT_A_RECO} '
    f"{AI_NOTE} {STANDARD_WARNING}</p>"
)

# Compact footer for Telegram (HTML parse mode, kept short for 4096-char limit).
FOOTER_TELEGRAM = (
    f"<i>{REGISTRANT} | SEBI RA {RA_NO} | IA {IA_NO}\n"
    "Market commentary for education, not a recommendation or personalised advice. "
    "AI-assisted, from NSE/BSE data. Investment in securities market is subject to "
    "market risks. Registration by SEBI and NISM certification do not guarantee "
    "performance or assure returns.</i>"
)

# Rule block injected into every LLM prompt.
PROMPT_RULES = f"""COMPLIANCE (MyFinancial is SEBI-registered: Research Analyst {RA_NO}, Investment Adviser {IA_NO}):
- Public content is general market commentary for education only. It is NOT a research report or advice.
- Never give buy/sell/hold/subscribe/avoid calls, price targets, stop-losses, ratings or predictions of prices.
- Never promise or imply assured returns. Never claim accuracy of past calls.
- Never say MyFinancial is "not SEBI-registered" — it is registered (RA and IA).
- Do not write a disclaimer yourself; the publishing step appends the official one."""
