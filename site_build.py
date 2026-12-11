"""Unified tabbed-site builder for myfinancial.in.

Aggregates every content source into ONE GitHub Pages site with a sticky
top-nav of tabs:

  Root  articles/*.md            → split by frontmatter `category` into tabs
  sources/daily-fno-pulse/articles → "F&O Pulse"
  sources/business-mavericks/articles → "Business Mavericks"
  sources/market-pulse/articles    → "Market Pulse"   (written by page_export)
  sources/news/articles            → "News"           (written by page_export)

Outputs (into output/):
  output/index.html                  — landing page, latest across all tabs
  output/<tab>/index.html            — one listing page per tab
  output/articles/<slug>/index.html  — clean URL per article (+ hero.jpg)
  output/sitemap.xml, output/robots.txt

Pure stdlib — no external deps. Supersedes the per-source publish.py for the
purpose of building the public site; each source pipeline only needs to drop
its markdown into its own articles/ folder.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import shutil
from pathlib import Path
import compliance

HERE = Path(__file__).parent
OUT = HERE / "output"
STATIC = HERE / "static"

BASE_URL = "https://myfinancialria.github.io/myfinancial-content"

# ---------------------------------------------------------------------------
# Tab configuration
# ---------------------------------------------------------------------------
# Ordered nav. `key` is the URL segment (empty for home). Content-category tabs
# match on frontmatter `category`; source tabs match on the source folder.
CONTENT_CAT_TAB = {
    "personal_finance": "personal-finance",
    "macro": "macro",
    "result_analysis": "results",
    "pre_market": "pre-market",
    "post_market": "market-wrap",
    "explainer": "explained",
    "ipo_upcoming": "ipo",
    "ipo_listing": "ipo",
    "stories": "stories",
}
CONTENT_FALLBACK_TAB = "personal-finance"

TABS = [
    {"key": "", "label": "Latest"},
    {"key": "personal-finance", "label": "Personal Finance"},
    {"key": "stories", "label": "Stories"},
    {"key": "macro", "label": "Macro & Markets"},
    {"key": "results", "label": "Result Analysis"},
    {"key": "ipo", "label": "IPO Watch"},
    {"key": "pre-market", "label": "Pre-Market"},
    {"key": "market-wrap", "label": "Market Wrap"},
    {"key": "explained", "label": "Explained"},
    {"key": "fno-pulse", "label": "F&O Pulse"},
    {"key": "mavericks", "label": "Business Mavericks"},
    {"key": "market-pulse", "label": "Market Pulse"},
    {"key": "sector-analysis", "label": "Sector Analysis"},
    {"key": "news", "label": "News"},
]
TAB_LABEL = {t["key"]: t["label"] for t in TABS}
TAB_BLURB = {
    "": "Personal-finance explainers, market briefs, F&O positioning and business stories — all in one place.",
    "personal-finance": "Tax, investing and money guides for 15L+ earners and NRIs.",
    "stories": "Two short, source-linked stories each day that make personal finance easier to understand.",
    "macro": "What global and Indian macro means for your portfolio.",
    "results": "Plain-English reads of company earnings and sector moves.",
    "ipo": "Upcoming IPOs and how recent listings have performed — explained simply. Educational only, no recommendations.",
    "pre-market": "What to know before the Indian market opens.",
    "market-wrap": "How the session played out, in two minutes.",
    "explained": "Markets and money concepts, explained simply.",
    "fno-pulse": "End-of-day options & futures positioning — PCR, max pain, FII flows.",
    "mavericks": "The rise, fall and comeback stories behind India's biggest businesses.",
    "market-pulse": "Pre-market, post-market and commodities snapshots.",
    "sector-analysis": "A structured India sector map: current state, economic impact, news drivers, SWOT and policy tailwinds.",
    "news": "Results calendar, corporate actions, FII/DII flows and the news that moves markets.",
}

SECTOR_DATA = HERE / "data" / "sector_analysis.json"

# Each source: (source_key, articles_dir, hero_dir_template)
# hero_dir_template: a dir holding <slug>/hero.{jpg,png} to copy, or None.
SOURCES = [
    ("content", HERE / "articles", HERE / "output" / "articles"),
    ("fno", HERE / "sources" / "daily-fno-pulse" / "articles", None),
    ("mavericks", HERE / "sources" / "business-mavericks" / "articles",
     HERE / "sources" / "business-mavericks" / "output"),
    ("market-pulse", HERE / "sources" / "market-pulse" / "articles",
     HERE / "sources" / "market-pulse" / "output"),
    ("news", HERE / "sources" / "news" / "articles", None),
]

# ---------------------------------------------------------------------------
# Styling
# ---------------------------------------------------------------------------
CSS = """
:root { --navy:#0B2545; --green:#16A34A; --red:#DC2626; --grey:#6B7280; --bg:#F8FAFC; --card:#FFFFFF; --grid:#E5E7EB; --accent:#1D4ED8; }
* { box-sizing:border-box; }
body { font-family:'Inter',system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--navy); margin:0; padding:0; line-height:1.65; -webkit-font-smoothing:antialiased; }
.wrap { max-width:760px; margin:0 auto; padding:40px 22px 80px; }
header.site { display:flex; justify-content:space-between; align-items:center; padding:16px 22px; border-bottom:1px solid var(--grid); background:#fff; }
header.site a.brand { color:var(--navy); font-weight:800; text-decoration:none; font-size:18px; }
header.site .meta { color:var(--grey); font-size:13px; }
nav.tabs { position:sticky; top:0; z-index:10; background:#fff; border-bottom:1px solid var(--grid); overflow-x:auto; -webkit-overflow-scrolling:touch; white-space:nowrap; }
nav.tabs .inner { display:inline-flex; gap:4px; padding:0 14px; }
nav.tabs a { display:inline-block; padding:13px 14px; color:var(--grey); text-decoration:none; font-size:14px; font-weight:600; border-bottom:2px solid transparent; }
nav.tabs a:hover { color:var(--navy); }
nav.tabs a.active { color:var(--accent); border-bottom-color:var(--accent); }
h1.page { font-size:30px; font-weight:800; letter-spacing:-0.02em; margin:0 0 6px; }
.blurb { color:var(--grey); font-size:15px; margin:0 0 24px; }
article h1 { font-size:34px; line-height:1.2; margin:0 0 8px; font-weight:800; letter-spacing:-0.02em; }
article .byline { color:var(--grey); font-size:14px; margin-bottom:30px; }
article h2 { font-size:24px; margin:38px 0 14px; font-weight:700; letter-spacing:-0.01em; }
article h3 { font-size:18px; margin:24px 0 10px; font-weight:700; color:#1E293B; }
article p { margin:10px 0; font-size:17px; }
article ul, article ol { padding-left:24px; }
article li { margin:6px 0; font-size:17px; }
article strong { font-weight:600; }
article a { color:var(--accent); text-decoration:none; border-bottom:1px solid #BFDBFE; }
article a:hover { background:#EFF6FF; }
article blockquote { border-left:3px solid var(--grid); margin:14px 0; padding:6px 14px; color:var(--grey); }
article code { background:#F1F5F9; padding:2px 6px; border-radius:4px; font-size:15px; }
article pre { background:#0B2545; color:#E2E8F0; padding:14px 16px; border-radius:10px; overflow-x:auto; font-size:14px; }
article pre code { background:none; padding:0; color:inherit; }
article hr { border:none; border-top:1px solid var(--grid); margin:28px 0; }
article table { border-collapse:collapse; width:100%; margin:18px 0; font-size:15px; }
article th, article td { border:1px solid var(--grid); padding:8px 10px; text-align:left; }
article th { background:#F1F5F9; }
article figure.hero { margin:0 0 28px; border-radius:14px; overflow:hidden; aspect-ratio:16/9; background:#E2E8F0; }
article figure.hero img { width:100%; height:100%; object-fit:cover; display:block; }
.tldr { background:#FFFBEB; border-left:3px solid #F59E0B; padding:16px 18px; border-radius:6px; margin:24px 0; }
.tldr p:first-child { font-weight:700; margin-top:0; color:#92400E; }
.list-item { padding:18px 0; border-bottom:1px solid var(--grid); }
.list-item .thumb { display:block; width:100%; aspect-ratio:16/9; border-radius:10px; overflow:hidden; background:#E2E8F0; margin-bottom:10px; }
.list-item .thumb img { width:100%; height:100%; object-fit:cover; display:block; }
.list-item h3 { margin:0 0 6px; font-size:20px; }
.list-item h3 a { color:var(--navy); border:none; text-decoration:none; }
.list-item .meta { color:var(--grey); font-size:13px; }
.list-item .meta .cat { color:var(--accent); font-weight:600; }
.empty { color:var(--grey); font-size:15px; padding:30px 0; }
 .stories-note { background:#EFF6FF; border:1px solid #BFDBFE; color:#1E3A8A; padding:14px 16px; border-radius:10px; font-size:14px; margin:0 0 22px; }
/* ---- IPO Watch page ---- */
.disclaimer { background:#EFF6FF; border:1px solid #BFDBFE; color:#1E3A8A; padding:12px 16px; border-radius:8px; font-size:14px; margin:0 0 22px; }
.ipo-intro { color:var(--grey); font-size:16px; margin:0 0 22px; }
.section-lead { color:var(--grey); font-size:15px; margin:2px 0 14px; }
.ipo-sec { font-size:22px; font-weight:700; margin:34px 0 4px; letter-spacing:-0.01em; }
.tbl-scroll { overflow-x:auto; margin:12px 0 6px; border:1px solid var(--grid); border-radius:10px; }
table.ipo { width:100%; border-collapse:collapse; font-size:14px; min-width:560px; }
table.ipo th, table.ipo td { padding:10px 12px; text-align:left; border-bottom:1px solid var(--grid); white-space:nowrap; }
table.ipo th { background:#F1F5F9; color:#334155; font-weight:700; font-size:12px; text-transform:uppercase; letter-spacing:0.03em; }
table.ipo td.company { white-space:normal; font-weight:600; color:var(--navy); }
table.ipo tr:last-child td { border-bottom:none; }
table.ipo .num { text-align:right; font-variant-numeric:tabular-nums; }
.pill { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:700; font-variant-numeric:tabular-nums; }
.pill.up { background:#DCFCE7; color:#166534; }
.pill.down { background:#FEE2E2; color:#991B1B; }
.pill.flat { background:#F1F5F9; color:#475569; }
.pill.tag { background:#FEF3C7; color:#92400E; }
.read-more { display:inline-block; margin:8px 0 8px; font-size:14px; font-weight:600; color:var(--accent); text-decoration:none; }
.sector-wrap { max-width:1120px; }
.sector-hero { background:linear-gradient(135deg,#0B2545 0%,#123D68 62%,#1D4ED8 100%); color:#fff; border-radius:18px; padding:34px 34px 30px; margin-bottom:22px; box-shadow:0 16px 34px rgba(11,37,69,.14); }
.sector-hero .eyebrow { color:#BFDBFE; text-transform:uppercase; letter-spacing:.12em; font-size:11px; font-weight:800; margin:0 0 10px; }
.sector-hero h1 { font-size:38px; line-height:1.1; letter-spacing:-.03em; margin:0 0 12px; }
.sector-hero p { max-width:760px; margin:0; font-size:17px; color:#E0F2FE; }
.sector-meta { display:flex; flex-wrap:wrap; gap:8px; margin-top:22px; }
.sector-meta span { border:1px solid rgba(255,255,255,.22); background:rgba(255,255,255,.08); border-radius:999px; padding:6px 10px; font-size:12px; color:#DBEAFE; }
.research-note { border:1px solid #BFDBFE; background:#EFF6FF; color:#1E3A8A; border-radius:10px; padding:14px 16px; font-size:14px; margin:0 0 20px; }
.sector-toolbar { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin:0 0 18px; }
.sector-toolbar label { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0,0,0,0); }
.sector-search { flex:1 1 240px; min-width:200px; padding:11px 13px; border:1px solid var(--grid); border-radius:9px; font:inherit; color:var(--navy); background:#fff; }
.sector-filter { border:1px solid var(--grid); background:#fff; color:#475569; border-radius:999px; padding:8px 12px; font:inherit; font-size:13px; font-weight:700; cursor:pointer; }
.sector-filter.active, .sector-filter:hover { background:#DBEAFE; border-color:#93C5FD; color:#1D4ED8; }
.sector-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; }
.sector-card { background:#fff; border:1px solid var(--grid); border-radius:14px; overflow:hidden; box-shadow:0 4px 14px rgba(15,23,42,.035); }
.sector-card[hidden] { display:none; }
.sector-card summary { list-style:none; cursor:pointer; padding:20px; display:flex; align-items:flex-start; justify-content:space-between; gap:16px; }
.sector-card summary::-webkit-details-marker { display:none; }
.sector-card summary > div { display:flex; gap:12px; min-width:0; }
.sector-index { display:grid; place-items:center; flex:0 0 34px; height:34px; border-radius:10px; background:#EFF6FF; color:#1D4ED8; font-size:12px; font-weight:800; }
.sector-card h2 { margin:0; font-size:20px; line-height:1.2; letter-spacing:-.02em; }
.sector-card summary p { margin:5px 0 0; color:var(--grey); font-size:13px; line-height:1.45; }
.sector-view { color:#64748B; font-size:12px; font-weight:700; white-space:nowrap; padding-top:4px; }
.sector-card[open] .sector-view::after { content:' ↑'; }
.sector-card:not([open]) .sector-view::after { content:' ↓'; }
.subsector-list { border-top:1px solid var(--grid); padding:0 16px 16px; }
.subsector-card { padding:18px 4px 20px; border-bottom:1px solid var(--grid); }
.subsector-card:last-child { border-bottom:0; padding-bottom:4px; }
.subsector-head { display:flex; align-items:center; justify-content:space-between; gap:10px; }
.subsector-head h3 { margin:0; font-size:17px; color:var(--navy); }
.signal { border-radius:999px; padding:4px 8px; font-size:11px; font-weight:800; white-space:nowrap; }
.signal.constructive { background:#DCFCE7; color:#166534; }
.signal.watch { background:#FEF3C7; color:#92400E; }
.signal.defensive { background:#E0E7FF; color:#3730A3; }
.subsector-analysis { margin:9px 0 14px; font-size:14px; color:#334155; line-height:1.55; }
.impact-grid { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
.impact-box { background:#F8FAFC; border:1px solid #E2E8F0; border-radius:9px; padding:11px 12px; }
.impact-box .label, .swot-box .label, .policy-strip .label { display:block; color:#64748B; text-transform:uppercase; letter-spacing:.08em; font-size:10px; font-weight:800; margin-bottom:4px; }
.impact-box p { margin:0; font-size:13px; line-height:1.5; color:#334155; }
.news-list { margin:0; padding-left:18px; }
.news-list li { margin:4px 0; font-size:13px; line-height:1.4; color:#334155; }
.news-list a, .policy-strip a { color:#1D4ED8; border-bottom:1px solid #BFDBFE; }
.swot-title { margin:16px 0 8px; color:#64748B; text-transform:uppercase; letter-spacing:.08em; font-size:10px; font-weight:800; }
.swot-grid { display:grid; grid-template-columns:1fr 1fr; gap:7px; }
.swot-box { border-radius:8px; padding:9px 10px; background:#fff; border:1px solid #E2E8F0; }
.swot-box p { margin:0; font-size:12px; line-height:1.4; color:#334155; }
.swot-box.s { border-left:3px solid #16A34A; }.swot-box.w { border-left:3px solid #F59E0B; }.swot-box.o { border-left:3px solid #2563EB; }.swot-box.t { border-left:3px solid #DC2626; }
.policy-strip { margin-top:12px; border-radius:9px; padding:10px 12px; background:#F5F3FF; border:1px solid #DDD6FE; }
.policy-strip p { margin:0; font-size:13px; line-height:1.5; color:#4338CA; }
.sector-bottom { margin-top:22px; background:#fff; border:1px solid var(--grid); border-radius:12px; padding:18px 20px; color:#475569; font-size:13px; }
.sector-bottom strong { color:var(--navy); }
@media (max-width: 820px) { .sector-grid { grid-template-columns:1fr; } }
@media (max-width: 640px) { .sector-hero { padding:26px 22px; }.sector-hero h1 { font-size:30px; }.impact-grid { grid-template-columns:1fr; } }
footer.site { text-align:center; color:var(--grey); font-size:13px; padding:36px 22px; border-top:1px solid var(--grid); margin-top:48px; }
@media (max-width: 640px) { .wrap { padding:26px 18px 60px; } article h1 { font-size:28px; } article h2 { font-size:21px; } article p, article li { font-size:16px; } h1.page { font-size:25px; } }
"""

HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>{css}</style>
{seo}
</head>
<body>
<header class="site"><a class="brand" href="{home}">myfinancial.in</a><span class="meta">Personal finance · markets · for 15L+ earners and NRIs</span></header>
<nav class="tabs"><div class="inner">{nav}</div></nav>
"""

FOOTER = """<footer class="site">© myfinancial.in · <em>For Indians who'd rather understand than be sold to.</em> · <a href="https://myfinancial.in" style="color:inherit;">myfinancial.in</a></footer>
FOOTER = FOOTER.replace('<footer class="site">', '<footer class="site"><div style="font-size:12px;line-height:1.5;max-width:780px;margin:0 auto 10px;">' + compliance.FOOTER_HTML + '</div>', 1)
</body></html>
"""


# ---------------------------------------------------------------------------
# Markdown + frontmatter (shared with the legacy publish.py renderer)
# ---------------------------------------------------------------------------
def parse_frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n([\s\S]+?)\n---\n+", text)
    if not m:
        return {}, text
    fm_raw, body = m.group(1), text[m.end():]
    fm: dict = {}
    for line in fm_raw.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            v = [x.strip() for x in v[1:-1].split(",") if x.strip()]
        elif v.startswith('"') and v.endswith('"'):
            v = v[1:-1]
        fm[k.strip()] = v
    return fm, body


def md_to_html(md: str) -> str:
    """Lightweight Markdown → HTML. Headings, lists, tables, code fences,
    blockquotes, TL;DR callout, inline emphasis/links."""
    out, in_list, in_para, in_tldr, in_code = [], None, False, False, False
    code_buf: list[str] = []
    table_buf: list[str] = []

    def close_para():
        nonlocal in_para
        if in_para:
            out.append("</p>"); in_para = False

    def close_list():
        nonlocal in_list
        if in_list:
            out.append(f"</{in_list}>"); in_list = None

    def close_tldr():
        nonlocal in_tldr
        if in_tldr:
            out.append("</div>"); in_tldr = False

    def flush_table():
        if not table_buf:
            return
        rows = [r for r in table_buf if r.strip()]
        table_buf.clear()
        if len(rows) < 2:
            for r in rows:
                out.append(f"<p>{inline(r)}</p>")
            return
        def cells(r):
            return [c.strip() for c in r.strip().strip("|").split("|")]
        head = cells(rows[0])
        body_rows = rows[2:]
        out.append("<table><thead><tr>"
                   + "".join(f"<th>{inline(c)}</th>" for c in head)
                   + "</tr></thead><tbody>")
        for r in body_rows:
            out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells(r)) + "</tr>")
        out.append("</tbody></table>")

    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)",
                   r'<a href="\2" rel="noopener" target="_blank">\1</a>', s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
        s = re.sub(r"(?<!_)_([^_\n]+)_(?!_)", r"<em>\1</em>", s)
        return s

    for raw in md.splitlines():
        line = raw.rstrip()
        # Code fences
        if line.strip().startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                code_buf.clear(); in_code = False
            else:
                close_para(); close_list(); close_tldr(); flush_table()
                in_code = True
            continue
        if in_code:
            code_buf.append(raw)
            continue
        # Tables (lines starting with |)
        if line.strip().startswith("|"):
            close_para(); close_list(); close_tldr()
            table_buf.append(line)
            continue
        elif table_buf:
            flush_table()
        # Headings
        if m := re.match(r"^(#{1,6})\s+(.+)$", line):
            close_para(); close_list(); close_tldr()
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{inline(m.group(2))}</h{lvl}>")
            continue
        if "**TL;DR**" in line.strip():
            close_para(); close_list()
            out.append('<div class="tldr"><p>TL;DR</p>'); in_tldr = True
            continue
        if m := re.match(r"^[-*]\s+(.+)$", line):
            close_para()
            if in_list != "ul":
                close_list(); out.append("<ul>"); in_list = "ul"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        if m := re.match(r"^\d+\.\s+(.+)$", line):
            close_para()
            if in_list != "ol":
                close_list(); out.append("<ol>"); in_list = "ol"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        if not line.strip():
            close_para(); close_list(); close_tldr()
            continue
        if re.match(r"^-{3,}$", line):
            close_para(); close_list(); close_tldr()
            out.append("<hr>")
            continue
        if not in_para:
            out.append("<p>"); in_para = True
        out.append(inline(line))

    flush_table(); close_para(); close_list(); close_tldr()
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
    return "\n".join(out)


def seo_block(meta: dict, canonical: str) -> str:
    title = meta.get("title", "myfinancial.in")
    desc = meta.get("description", "")
    keywords = ", ".join(meta["keywords"]) if isinstance(meta.get("keywords"), list) else (meta.get("keywords") or "")
    hero_url = meta.get("hero_url")
    schema = {
        "@context": "https://schema.org", "@type": "Article",
        "headline": title, "description": desc,
        "author": {"@type": "Organization", "name": "myfinancial", "url": "https://myfinancial.in"},
        "publisher": {"@type": "Organization", "name": "myfinancial", "url": "https://myfinancial.in"},
        "datePublished": meta.get("date"), "dateModified": meta.get("date"),
        "mainEntityOfPage": canonical,
    }
    if hero_url:
        schema["image"] = hero_url
    og_image = (f'<meta property="og:image" content="{html.escape(hero_url)}">\n'
                f'<meta name="twitter:image" content="{html.escape(hero_url)}">\n') if hero_url else ""
    return (
        f'<title>{html.escape(title)}</title>\n'
        f'<meta name="description" content="{html.escape(desc)}">\n'
        f'<meta name="keywords" content="{html.escape(keywords)}">\n'
        f'<meta name="author" content="MyFinancial">\n'
        f'<link rel="canonical" href="{canonical}">\n'
        f'<meta property="og:title" content="{html.escape(title)}">\n'
        f'<meta property="og:description" content="{html.escape(desc)}">\n'
        f'<meta property="og:url" content="{canonical}">\n'
        f'<meta property="og:type" content="article">\n'
        f'{og_image}'
        f'<meta name="twitter:card" content="summary_large_image">\n'
        f'<script type="application/ld+json">{json.dumps(schema)}</script>'
    )


def build_nav(prefix: str, active: str) -> str:
    parts = []
    for t in TABS:
        href = prefix + (t["key"] + "/" if t["key"] else "")
        cls = " class=\"active\"" if t["key"] == active else ""
        parts.append(f'<a href="{href}"{cls}>{html.escape(t["label"])}</a>')
    return "".join(parts)


# ---------------------------------------------------------------------------
# Collection + rendering
# ---------------------------------------------------------------------------
def tab_for(source: str, category: str | None) -> str:
    if source == "content":
        return CONTENT_CAT_TAB.get((category or "").strip(), CONTENT_FALLBACK_TAB)
    return {"fno": "fno-pulse", "mavericks": "mavericks",
            "market-pulse": "market-pulse", "news": "news"}[source]


def copy_hero(slug: str, hero_dir: Path | None, out_dir: Path) -> bool:
    """Copy a source hero image into the article output dir as hero.jpg."""
    if (out_dir / "hero.jpg").exists():
        return True  # content heroes already live in output/
    if not hero_dir:
        return False
    src_dir = hero_dir / slug
    for name in ("hero.jpg", "hero.png", "hero.jpeg", "hero.webp"):
        cand = src_dir / name
        if cand.exists():
            shutil.copy2(cand, out_dir / "hero.jpg")
            return True
    return False


def render_article(md_path: Path, source: str, hero_dir: Path | None) -> dict:
    fm, body = parse_frontmatter(md_path.read_text())
    slug = fm.get("slug") or md_path.stem
    category = fm.get("category")
    tab = tab_for(source, category)
    out_dir = OUT / "articles" / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    has_hero = copy_hero(slug, hero_dir, out_dir)
    hero_html = ('<figure class="hero"><img src="hero.jpg" alt="" loading="eager"></figure>'
                 if has_hero else "")

    canonical = fm.get("canonical") or f"{BASE_URL}/articles/{slug}/"
    seo = seo_block(fm, canonical)
    nav = build_nav("../../", tab)
    tab_label = TAB_LABEL.get(tab, "")
    byline = ""
    if fm.get("date"):
        byline = f'<div class="byline">{html.escape(tab_label)} · {fm.get("date")}</div>'

    page = (HEAD.format(css=CSS, seo=seo, home="../../", nav=nav)
            + '<article class="wrap">' + hero_html + byline
            + md_to_html(body) + "</article>" + FOOTER)
    (out_dir / "index.html").write_text(page)

    return {"slug": slug, "title": fm.get("title", slug), "date": fm.get("date", ""),
            "description": fm.get("description", ""), "category": category,
            "source": source, "tab": tab, "has_hero": has_hero}


def list_card(a: dict, prefix: str) -> str:
    thumb = (f'<a class="thumb" href="{prefix}articles/{a["slug"]}/">'
             f'<img src="{prefix}articles/{a["slug"]}/hero.jpg" alt="" loading="lazy"></a>'
             ) if a.get("has_hero") else ""
    label = TAB_LABEL.get(a["tab"], "")
    return (
        f'<div class="list-item">{thumb}'
        f'<h3><a href="{prefix}articles/{a["slug"]}/">{html.escape(a["title"])}</a></h3>'
        f'<div class="meta"><span class="cat">{html.escape(label)}</span> · {a.get("date", "")}</div>'
        f'<p>{html.escape(a.get("description", ""))}</p></div>'
    )


def render_stories_page(articles: list[dict]) -> None:
    """Daily Stories archive, with topic-signal and editorial context."""
    prefix = "../"
    arts = sorted(articles, key=lambda x: x.get("date", ""), reverse=True)
    items = "\n".join(list_card(a, prefix) for a in arts) or '<p class="empty">The first stories are being prepared. Check back soon.</p>'
    note = ('<div class="stories-note"><strong>How topics are chosen:</strong> '
            'Stories are informed by recent personal-finance RSS headlines. '
            'Headline frequency is a freshness signal, not measured search volume. Each story includes its sources. '
            'The stories are educational and do not provide personal investment advice.</div>')
    seo = seo_block({"title": "Stories · Personal finance, made relatable | myfinancial.in",
                     "description": TAB_BLURB["stories"], "date": dt.date.today().isoformat()},
                    BASE_URL + "/stories/")
    page = (HEAD.format(css=CSS, seo=seo, home=prefix, nav=build_nav(prefix, "stories"))
            + '<div class="wrap"><h1 class="page">Stories</h1>'
            + f'<p class="blurb">{html.escape(TAB_BLURB["stories"])}</p>'
            + note + items + '</div>' + FOOTER)
    out_path = OUT / "stories" / "index.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page)


def render_listing(tab_key: str, articles: list[dict]) -> None:
    is_home = tab_key == ""
    prefix = "" if is_home else "../"
    nav = build_nav(prefix, tab_key)
    label = "Latest insights" if is_home else TAB_LABEL[tab_key]
    blurb = TAB_BLURB.get(tab_key, "")
    arts = sorted(articles, key=lambda x: x.get("date", ""), reverse=True)
    if is_home:
        arts = arts[:60]
    items = "\n".join(list_card(a, prefix) for a in arts) or '<p class="empty">No articles here yet — check back soon.</p>'
    seo = seo_block(
        {"title": f"{label} · myfinancial.in", "description": blurb,
         "date": dt.date.today().isoformat()},
        BASE_URL + ("/" if is_home else f"/{tab_key}/"))
    page = (HEAD.format(css=CSS, seo=seo, home=prefix or "./", nav=nav)
            + f'<div class="wrap"><h1 class="page">{html.escape(label)}</h1>'
            + (f'<p class="blurb">{html.escape(blurb)}</p>' if blurb else "")
            + items + "</div>" + FOOTER)
    out_path = OUT / "index.html" if is_home else OUT / tab_key / "index.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page)


# ---------------------------------------------------------------------------
# IPO Watch — custom landing page (data tables + links to the two reports)
# ---------------------------------------------------------------------------
def _fmt_price(v) -> str:
    try:
        return f"₹{float(v):,.0f}" if v not in (None, "") else "—"
    except (TypeError, ValueError):
        return "—"


def _pct_pill(v) -> str:
    if v in (None, ""):
        return '<span class="pill flat">—</span>'
    try:
        f = float(v)
    except (TypeError, ValueError):
        return '<span class="pill flat">—</span>'
    cls = "up" if f > 0 else "down" if f < 0 else "flat"
    sign = "+" if f > 0 else ""
    return f'<span class="pill {cls}">{sign}{f:g}%</span>'


def _load_ipo_data() -> dict:
    p = HERE / "data" / "ipo.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _upcoming_table(rows: list[dict]) -> str:
    if not rows:
        return '<p class="empty">No open or upcoming IPOs on the calendar right now.</p>'
    head = ("<tr><th>Company</th><th>Segment</th><th>Price band</th>"
            "<th>Lot size</th><th>Issue size</th><th>Opens</th>"
            "<th>Closes</th><th>Status</th></tr>")
    body = []
    for r in rows:
        status = html.escape(r.get("status", "") or "—")
        status_cls = "up" if status.lower().startswith("open") else "tag"
        body.append(
            "<tr>"
            f'<td class="company">{html.escape(r.get("company", "—"))}</td>'
            f'<td>{html.escape(r.get("segment", "—"))}</td>'
            f'<td>{html.escape(r.get("price_band") or "—")}</td>'
            f'<td>{html.escape(r.get("lot_size") or "—")}</td>'
            f'<td>{html.escape(r.get("issue_size") or "—")}</td>'
            f'<td>{html.escape(r.get("open_date") or "—")}</td>'
            f'<td>{html.escape(r.get("close_date") or "—")}</td>'
            f'<td><span class="pill {status_cls}">{status}</span></td>'
            "</tr>"
        )
    return (f'<div class="tbl-scroll"><table class="ipo">{head}'
            f'{"".join(body)}</table></div>')


def _listing_table(rows: list[dict]) -> str:
    if not rows:
        return '<p class="empty">No IPOs have listed in the last few weeks.</p>'
    head = ("<tr><th>Company</th><th>Type</th><th>IPO price</th>"
            "<th>Listing close</th><th>Listing gain</th><th>Price now</th>"
            "<th>Change vs IPO price</th><th>Days listed</th></tr>")
    body = []
    for r in rows:
        tag = ' <span class="pill tag">30–60d</span>' if r.get("in_window") else ""
        seg = r.get("segment") or "—"
        body.append(
            "<tr>"
            f'<td class="company">{html.escape(r.get("company", "—"))}{tag}</td>'
            f'<td>{html.escape(seg)}</td>'
            f'<td class="num">{_fmt_price(r.get("issue_price"))}</td>'
            f'<td class="num">{_fmt_price(r.get("listing_close"))}</td>'
            f'<td class="num">{_pct_pill(r.get("listing_gain_pct"))}</td>'
            f'<td class="num">{_fmt_price(r.get("current_price"))}</td>'
            f'<td class="num">{_pct_pill(r.get("return_vs_issue_pct"))}</td>'
            f'<td class="num">{r.get("days_since_listing", "—")}</td>'
            "</tr>"
        )
    return (f'<div class="tbl-scroll"><table class="ipo">{head}'
            f'{"".join(body)}</table></div>')


def render_ipo_page(ipo_articles: list[dict]) -> None:
    """The 'IPO Watch' tab: quick-reference data tables + links to the two
    educational reports. Strictly educational — no recommendations."""
    data = _load_ipo_data()
    upcoming = data.get("upcoming") or []
    listings = data.get("recent_listings") or []
    fetched = (data.get("fetched_at") or "").split("T")[0]
    prefix = "../"

    latest: dict[str, dict] = {}
    for a in ipo_articles:
        cat = a.get("category") or ""
        if cat not in latest or a.get("date", "") > latest[cat].get("date", ""):
            latest[cat] = a

    def report_link(cat: str) -> str:
        a = latest.get(cat)
        if not a:
            return ""
        return (f'<a class="read-more" href="{prefix}articles/{a["slug"]}/">'
                f'📖 Read the full report: {html.escape(a["title"])} →</a>')

    disclaimer = (
        '<p class="disclaimer"><strong>Educational only.</strong> '
        'This page explains how IPOs work and shows publicly-available numbers. '
        'It contains <strong>no recommendations</strong> — nothing here is a '
        'suggestion to apply for, buy, sell, or avoid any IPO or stock.</p>'
        + compliance.FOOTER_HTML
    )
    intro = (
        '<p class="ipo-intro">An <strong>IPO</strong> (Initial Public Offering) '
        'is when a private company sells its shares to the public for the first '
        'time and gets listed on the stock exchange. This page tracks two things '
        'in plain English: the IPOs currently open or lined up, and a report card '
        'on how recent IPOs have performed 30 to 60 days after listing.</p>'
    )
    updated = (f'<p class="section-lead">Data last updated: {fetched}.</p>'
               if fetched else "")

    body = (
        '<div class="wrap">'
        '<h1 class="page">IPO Watch</h1>'
        + disclaimer + intro + updated
        + '<h2 class="ipo-sec">1 · Upcoming &amp; open IPOs</h2>'
        '<p class="section-lead">The IPOs on the calendar right now, with the '
        'key numbers every applicant sees.</p>'
        + _upcoming_table(upcoming)
        + report_link("ipo_upcoming")
        + '<h2 class="ipo-sec">2 · Report card — 30 to 60 days after listing</h2>'
        '<p class="section-lead">Every IPO — NSE mainboard <em>and</em> smaller '
        'SME issues — that listed more than 30 and less than 60 days ago: how it '
        'moved on listing day, and where it trades now versus its IPO (issue) '
        'price. Comparing the two shows whether the listing-day pop or drop has '
        'held up once the frenzy faded. The “30–60d” tag marks that cohort; other '
        'rows are more-recent listings shown for context. Data via chittorgarh.</p>'
        + _listing_table(listings)
        + report_link("ipo_listing")
        + '<h2 class="ipo-sec">How to read these numbers</h2>'
        '<ul>'
        '<li><strong>Price band</strong> — the fixed price range within which you '
        'place your bid in an IPO.</li>'
        '<li><strong>Lot size</strong> — the minimum number of shares you can '
        'apply for in one go; you bid in multiples of a lot.</li>'
        '<li><strong>Issue size</strong> — the total amount of money the company '
        'is raising through the IPO.</li>'
        '<li><strong>IPO price</strong> — the per-share price at which shares were '
        'allotted in the IPO (the issue price).</li>'
        '<li><strong>Listing close</strong> — the price the stock closed at on its '
        'very first trading day.</li>'
        '<li><strong>Listing gain</strong> — the change from the IPO price to that '
        'first-day close. A positive listing gain means the stock rose on debut.</li>'
        '<li><strong>Change vs IPO price</strong> — where the stock trades today '
        'compared with the IPO price. Read next to listing gain, it shows whether '
        'the debut move has held, grown, or reversed.</li>'
        '<li><strong>Type</strong> — Mainboard (large, NSE/BSE main platform) or '
        'SME (smaller companies on the SME platform).</li>'
        '</ul>'
        '<p class="section-lead">Green means above the IPO price, red means below '
        '— these are simple factual comparisons, not a view on the company.</p>'
        + "</div>"
    )
    seo = seo_block(
        {"title": "IPO Watch — Upcoming IPOs & Post-Listing Report Card | myfinancial",
         "description": ("Plain-English tracker of upcoming Indian IPOs and how "
                         "recent IPOs (mainboard and SME) have performed 30-60 "
                         "days after listing. Educational only, no recommendations."),
         "date": dt.date.today().isoformat()},
        f"{BASE_URL}/ipo/")
    page = (HEAD.format(css=CSS, seo=seo, home=prefix, nav=build_nav(prefix, "ipo"))
            + body + FOOTER)
    out_path = OUT / "ipo" / "index.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page)


def _load_sector_data() -> dict:
    if not SECTOR_DATA.exists():
        return {}
    try:
        return json.loads(SECTOR_DATA.read_text())
    except Exception as e:
        print(f"  ! failed to load sector analysis data: {e}")
        return {}


def render_sector_page() -> None:
    """Render the editorial sector map from data/sector_analysis.json."""
    data = _load_sector_data()
    sectors = data.get("sectors") or []
    source_map = {s["id"]: s for s in data.get("sources", [])}
    prefix = "../"

    def source_link(source_id: str) -> str:
        source = source_map.get(source_id)
        if not source:
            return ""
        return f'<a href="{html.escape(source["url"], quote=True)}" target="_blank" rel="noopener">{html.escape(source["name"])}</a>'

    cards = []
    for idx, sector in enumerate(sectors, 1):
        subsectors = sector.get("subsectors") or []
        search_text = " ".join([
            sector.get("name", ""), sector.get("summary", ""),
            *[sub.get("name", "") + " " + sub.get("analysis", "")
              for sub in subsectors],
        ]).lower()
        subs_html = []
        for sub in subsectors:
            tone = (sub.get("tone") or "Watch").lower().replace(" ", "-")
            news = "".join(f"<li>{html.escape(item)}</li>" for item in sub.get("news", []))
            swot = sub.get("swot") or {}
            swot_html = "".join(
                f'<div class="swot-box {klass}"><span class="label">{label}</span>'
                f'<p>{html.escape(swot.get(key, "—"))}</p></div>'
                for klass, label, key in (
                    ("s", "Strength", "strengths"),
                    ("w", "Weakness", "weaknesses"),
                    ("o", "Opportunity", "opportunities"),
                    ("t", "Threat", "threats"),
                )
            )
            policies = " · ".join(
                html.escape(p.get("text", ""))
                + (f' — {source_link(p.get("source", ""))}' if p.get("source") else "")
                for p in sub.get("policies", [])
            ) or "No specific policy link added yet."
            subs_html.append(
                '<article class="subsector-card">'
                '<div class="subsector-head">'
                f'<h3>{html.escape(sub.get("name", "Subsector"))}</h3>'
                f'<span class="signal {html.escape(tone)}">{html.escape(sub.get("tone", "Watch"))}</span>'
                '</div>'
                f'<p class="subsector-analysis">{html.escape(sub.get("analysis", ""))}</p>'
                '<div class="impact-grid">'
                f'<div class="impact-box"><span class="label">Economic impact</span><p>{html.escape(sub.get("impact", ""))}</p></div>'
                f'<div class="impact-box"><span class="label">News &amp; performance drivers</span><ul class="news-list">{news}</ul></div>'
                '</div>'
                '<div class="swot-title">SWOT snapshot</div>'
                f'<div class="swot-grid">{swot_html}</div>'
                f'<div class="policy-strip"><span class="label">Policy tailwinds to track</span><p>{policies}</p></div>'
                '</article>'
            )
        cards.append(
            f'<details class="sector-card" data-search="{html.escape(search_text, quote=True)}" open>'
            '<summary>'
            '<div>'
            f'<span class="sector-index">{idx:02d}</span>'
            '<div>'
            f'<h2>{html.escape(sector.get("name", "Sector"))}</h2>'
            f'<p>{html.escape(sector.get("summary", ""))}</p>'
            '</div></div><span class="sector-view">Collapse</span>'
            '</summary>'
            f'<div class="subsector-list">{"".join(subs_html)}</div>'
            '</details>'
        )

    count = sum(len(s.get("subsectors") or []) for s in sectors)
    source_list = " · ".join(source_link(s.get("id", "")) for s in data.get("sources", []))
    body = (
        '<div class="wrap sector-wrap">'
        '<section class="sector-hero">'
        '<p class="eyebrow">MyFinancial research desk</p>'
        f'<h1>{html.escape(data.get("title", "Sector analysis"))}</h1>'
        f'<p>{html.escape(data.get("intro", ""))}</p>'
        '<div class="sector-meta">'
        f'<span>Snapshot · {html.escape(data.get("as_of", ""))}</span>'
        f'<span>{len(sectors)} sectors · {count} subsectors</span>'
        '<span>India · educational research</span>'
        '</div></section>'
        f'<div class="research-note"><strong>Read this first:</strong> {html.escape(data.get("disclaimer", ""))}</div>'
        '<div class="sector-toolbar">'
        '<label for="sector-search">Search sectors and subsectors</label>'
        '<input id="sector-search" class="sector-search" type="search" placeholder="Search: EV, banks, chemicals, policy…" autocomplete="off">'
        '<button class="sector-filter active" type="button" data-filter="all">All sectors</button>'
        '<button class="sector-filter" type="button" data-filter="constructive">Constructive</button>'
        '<button class="sector-filter" type="button" data-filter="watch">Watch</button>'
        '<button class="sector-filter" type="button" data-filter="defensive">Defensive</button>'
        '</div>'
        f'<div class="sector-grid">{"".join(cards)}</div>'
        '<div class="sector-bottom"><strong>Method:</strong> This page combines structural themes, current operating variables and publicly announced policy direction. “Constructive”, “Watch” and “Defensive” are research lenses, not ratings. News bullets are a monitoring checklist; they are intentionally not presented as a real-time price signal. <strong>Primary sources:</strong> '
        f'{source_list}</div>'
        '</div>'
        '<script>(function(){const q=document.getElementById("sector-search"), cards=[...document.querySelectorAll(".sector-card")], buttons=[...document.querySelectorAll(".sector-filter")];let tone="all";function apply(){const term=(q.value||"").toLowerCase().trim();cards.forEach(card=>{const matchesText=!term||card.dataset.search.includes(term);const matchesTone=tone==="all"||card.querySelector(".signal."+tone);card.hidden=!(matchesText&&matchesTone);});}q.addEventListener("input",apply);buttons.forEach(btn=>btn.addEventListener("click",()=>{tone=btn.dataset.filter;buttons.forEach(b=>b.classList.toggle("active",b===btn));apply();}));})();</script>'
    )
    seo = seo_block(
        {"title": "Sector Analysis — India sectors, subsectors and policy | myfinancial",
         "description": data.get("intro", "Indian sector and subsector research snapshot."),
         "date": dt.date.today().isoformat()},
        f"{BASE_URL}/sector-analysis/")
    page = HEAD.format(css=CSS, seo=seo, home=prefix, nav=build_nav(prefix, "sector-analysis")) + body + FOOTER
    out_path = OUT / "sector-analysis" / "index.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page)


def render_sitemap(articles: list[dict]) -> None:
    urls = [f"{BASE_URL}/"]
    urls += [f"{BASE_URL}/{t['key']}/" for t in TABS if t["key"]]
    urls += [f"{BASE_URL}/articles/{a['slug']}/" for a in articles]
    today = dt.date.today().isoformat()
    body = "\n".join(f"<url><loc>{u}</loc><lastmod>{today}</lastmod></url>" for u in urls)
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "\n</urlset>")
    (OUT / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n")


def copy_static() -> None:
    if not STATIC.exists():
        return
    for src in STATIC.iterdir():
        if src.is_file():
            shutil.copy2(src, OUT / src.name)
        elif src.is_dir():
            shutil.copytree(src, OUT / src.name, dirs_exist_ok=True)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    copy_static()

    all_articles: list[dict] = []
    for source, arts_dir, hero_dir in SOURCES:
        if not arts_dir.exists():
            continue
        for md in sorted(arts_dir.glob("*.md")):
            if md.stem == "sample":
                continue
            try:
                all_articles.append(render_article(md, source, hero_dir))
            except Exception as e:  # one bad article shouldn't kill the build
                print(f"  ! failed {md}: {e}")

    # Home + one listing per tab. The IPO tab gets a custom landing page (data
    # tables + report links) instead of the generic article listing.
    render_listing("", all_articles)
    for t in TABS:
        if not t["key"]:
            continue
        tab_articles = [a for a in all_articles if a["tab"] == t["key"]]
        if t["key"] == "ipo":
            render_ipo_page(tab_articles)
        elif t["key"] == "sector-analysis":
            render_sector_page()
        elif t["key"] == "stories":
            render_stories_page(tab_articles)
        else:
            render_listing(t["key"], tab_articles)

    render_sitemap(all_articles)

    by_tab: dict[str, int] = {}
    for a in all_articles:
        by_tab[a["tab"]] = by_tab.get(a["tab"], 0) + 1
    print(f"Rendered {len(all_articles)} articles across {len(by_tab)} tabs → {OUT}")
    for t in TABS:
        if t["key"]:
            print(f"  {t['label']:<22} {by_tab.get(t['key'], 0)}")

    # also emit the machine-readable feed (articles.json) for the website / apps
    try:
        import build_articles_json
        build_articles_json.main()
    except Exception as e:
        print(f"articles.json step skipped: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
