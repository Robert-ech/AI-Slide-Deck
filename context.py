"""
Context collector (filing text) for the AI Pitch Deck memo.
Fetches the latest 10-K (and the latest 10-Q if it is newer) from SEC EDGAR, cleans the HTML, and keeps short
verbatim excerpts by topic (business overview, MD&A, debt note, risks ...). Nothing is summarized here; the LLM
layer uses these excerpts as context to explain the metrics from source_check.py.

Usage:  python context.py [TICKER] [--out PATH]
  Writes context_<TICKER>.json (or PATH). Independent of source_check.py: only SEC is used.
Keys go in the same .env file (SEC_USER_AGENT is required by EDGAR, e.g. "Your Name your@email.com").
Install: pip install -r requirements.txt   (needs beautifulsoup4 and lxml)

Output shape:
  {"company": {"name", "ticker", "cik", "industry", "description"},
              industry = SEC SIC description; description = opening sentences of the 10-K business overview
   "filing_text": [{"id", "topic", "supports": [metric names], "form", "period_end", "filed", "accession",
                    "section", "filing", "text"}]}
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

try:  # keys live in a .env file next to this script (see .env.example)
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

TIMEOUT = 20


def get_json(url, headers=None):
    r = requests.get(url, headers=headers, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def clean_name(n):
    n = re.sub(r"[,\s]+(inc\.?|corp\.?|corporation|co\.?|ltd\.?|plc|holdings?|company|/de/)\b.*$",
               "", n.strip(), flags=re.I)
    return n.title() if n.isupper() else n


def lookup_company(ticker, headers):
    tickers = get_json("https://www.sec.gov/files/company_tickers.json", headers=headers)
    m = next((v for v in tickers.values() if v["ticker"] == ticker), None)
    if not m:
        raise RuntimeError(f"{ticker} not in EDGAR ticker map (delisted or acquired, ticker changed, or non-US filer)")
    return {"name": clean_name(m["title"]), "ticker": ticker, "cik": str(m["cik_str"]).zfill(10)}


# --------------------------------------------------------------------------- filing text
# Verbatim excerpts from the latest 10-K and 10-Q, cleaned and selected by topic. Nothing is summarized
# here; the memo layer writes the explanations and cites these excerpts.
TEXT_BUDGET = 60000        # characters across all excerpts
EXCERPT_MAX = 3500         # characters per excerpt
PARA_MAX = 1200            # a single longer paragraph is cut at a sentence end and marked [...]
DEBT_RE = re.compile(r"\b(debt|borrowings?|credit (facilit|agreement)|financing arrangements|notes payable)", re.I)
ITEM_RE = re.compile(r"^\s*item\s*(\d{1,2}[AB]?)\s*[\.\:\-–—]?\s*(.{0,150})$", re.I)
NOTE_RE = re.compile(r"^\s*(?:note\s+)?(\d{1,2})\s*[\.\:\-–—]\s*([A-Z][A-Za-z ,\-&'’]{2,90})$", re.I)
SEG_RE = re.compile(r"segment|geograph", re.I)
CONC_RE = re.compile(r"concentration|major customer|significant customer|revenues?$", re.I)
SUBSEQ_RE = re.compile(r"subsequent events?", re.I)
# (topic id, where, keywords, metrics it explains, max paragraphs)
# where: mdna = Item 7 (10-Q: Item 2), mrisk = Item 7A (10-Q: Item 3), business = Item 1, risks = Item 1A,
# debt / segments / concentration = the matching note to the financial statements
# order matters: specific topics come first so generic ones (results, liquidity) do not take their paragraphs
TOPICS = [
    ("business_overview", ["business"], [], ["revenue_by_segment", "revenue_by_region"], 6),      # see pick_overview
    ("competition", ["business", "risks"], ["compete", "competitor", "competition"], ["gross_margin", "operating_margin"], 4),
    ("debt_note", ["debt"], ["interest", "rate", "sofr", "floating", "variable", "fixed", "matur", "term loan",
                             "senior notes", "revolving", "credit agreement", "covenant", "principal"],
     ["interest_expense", "debt_rate_weighted", "floating_rate_share", "maturity_y1", "ltd_total", "fixed_charge_coverage_ratio"], 5),
    ("covenants", ["mdna", "debt"], ["covenant", "fixed charge", "leverage ratio", "coverage ratio", "in compliance"],
     ["fixed_charge_coverage_ratio", "net_debt_to_ebitda"], 3),
    ("market_risk", ["mrisk"], ["interest rate", "foreign currency", "exchange rate", "hypothetical", "equity price",
                                "fixed rate", "floating rate", "variable rate", "market risk"],
     ["floating_rate_share", "debt_rate_weighted", "beta", "annualized_volatility"], 3),
    ("customers_and_seasonality", ["concentration", "business", "mdna", "risks"],
     ["seasonal", "largest customer", "significant customer", "major customer", "customers accounted",
      "accounted for approximately", "accounted for more than", "% of our total", "% of net sales", "% of total revenue",
      "% of our revenue", "% of revenues"],
     ["customer_concentration", "seasonality_peak_quarter_share", "revenue_quarterly"], 4),
    ("operating_costs", ["mdna"], ["cost of revenue", "cost of sales", "cost of goods", "research and development", "selling, general",
                                  "marketing", "depreciation", "amortization", "headcount", "freight", "tariff", "inflation"],
     ["cogs", "sga", "da", "ebitda", "ebitda_margin", "gross_margin", "operating_margin"], 4),
    ("cash_flows", ["mdna"], ["operating activities", "investing activities", "financing activities", "capital expenditures",
                             "purchases of property", "free cash flow", "share repurchase", "dividends paid", "working capital"],
     ["cfo", "capex", "dividends", "buybacks", "debt_repaid", "debt_issued", "fixed_charge_coverage_ratio"], 4),
    ("interest_and_tax", ["mdna"], ["interest expense", "interest income", "other income", "effective tax rate", "income tax",
                                    "provision for income taxes"],
     ["interest_expense", "net_interest_nonoperating", "income_tax_expense", "pretax_income", "net_income"], 3),
    ("liquidity_and_capital", ["mdna"], ["liquidity", "capital resources", "cash", "debt", "credit facility",
                                         "commercial paper", "repay", "borrow", "interest", "dividend", "repurchase"],
     ["cash", "st_investments", "current_ratio", "quick_ratio", "total_debt", "net_debt", "net_debt_to_ebitda"], 4),
    ("results_of_operations", ["mdna"], ["revenue", "net sales", "gross margin", "operating income", "increase", "decrease",
                                         "compared", "primarily", "due to", "driven by", "margin"],
     ["revenue", "revenue_yoy", "revenue_qoq", "revenue_cagr_3y", "gross_margin", "operating_margin", "net_margin"], 4),
    ("segments_and_geography", ["mdna", "segments"], ["segment", "geograph", "region", "americas", "europe",
                                                      "asia", "united states", "by product", "by category"],
     ["revenue_by_segment", "revenue_by_region"], 4),
    # these two skip the critical accounting policies at the end of MD&A (policy text, not events)
    ("strategy_and_outlook", ["mdna"], ["strategy", "strategic", "outlook", "we expect", "we plan", "we intend",
                                        "we anticipate", "priorit", "initiatives", "guidance", "focus on"],
     ["revenue_yoy", "revenue_cagr_3y", "capex"], 4),
    ("recent_developments", ["mdna", "subsequent"],
     ["acquisition of", "to acquire", "acquired", "divest", "merger", "restructuring", "announced", "completed the",
      "entered into", "agreement to", "subsequent to", "impairment charge", "workforce reduction", "spin-off"],
     [], 4),
    # risk statements, see pick_risks; keywords rank them for a credit reader
    ("key_risks", ["risks"], ["debt", "indebtedness", "liquidity", "credit", "interest rate", "cash flow", "financial condition",
                              "competit", "demand", "economic", "supply", "supplier", "cost", "tariff", "inflation", "regulat",
                              "litigation", "cyber", "acquisition", "customers"], [], 12),
]


BLOCKS = ["div", "p", "td", "li", "table"]
EMPH_RE = re.compile(r"font-weight:\s*(bold|[6-9]00)|font-style:\s*italic", re.I)


def _norm(t):
    return re.sub(r"\s+", " ", t.replace("\xa0", " ")).strip()


def emphasized(soup):
    """Text of paragraphs set entirely in bold or italics (how filings mark headings and risk statements)."""
    out = set()
    for b in soup.find_all(["div", "p"]):
        if b.find(BLOCKS):
            continue
        total = emph = 0
        for st in b.find_all(string=True):
            n = len(st.strip())
            total += n
            for a in st.parents:
                if a.name in ("b", "strong", "i", "em") or EMPH_RE.search(a.get("style") or ""):
                    emph += n
                    break
                if a is b:
                    break
        if total and emph >= 0.9 * total:
            out.add(_norm(b.get_text()))
    return out


def html_to_lines(html, emph=None):
    """Filing HTML -> list of clean text lines (one paragraph per line); tables and XBRL header dropped.
    If `emph` is a set, the fully bold or italic lines are added to it."""
    import warnings
    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all(["script", "style", "head"]):
        t.decompose()
    for t in soup.find_all("table"):
        # data tables go; a short text-only table is usually a heading laid out in cells (e.g. "ITEM 7. | MD&A")
        txt = re.sub(r"\s+", " ", t.get_text(" ")).strip()
        if txt and len(txt) < 200 and re.match(r"(?i)(part\s+[iv]+\b|item\s*\d|note\s*\d)", txt):
            nd = soup.new_tag("div")
            nd.string = txt
            t.replace_with(nd)
        else:
            t.decompose()
    for t in soup.find_all(lambda x: x.name and x.name.lower() in ("ix:header", "ix:hidden")):
        t.decompose()
    if emph is not None:
        emph |= emphasized(soup)
    for t in soup.find_all(lambda x: x.name in ("span", "a", "b", "i", "u", "font", "em", "strong", "sup", "sub")
                           or (x.name and x.name.startswith("ix:"))):
        t.unwrap()
    soup.smooth()
    out = []
    for raw in soup.get_text("\n").split("\n"):
        ln = _norm(raw)
        if len(ln) < 3 or re.fullmatch(r"\d{1,3}", ln) or re.fullmatch(r"(?i)table of contents|part [iv]+", ln):
            continue
        if re.search(r"(?i)form 10-[kq]\s*\|\s*\d+$", ln):      # running page footers
            continue
        out.append(ln)
    return out


def find_sections(lines):
    """Item sections and the debt note. Headings repeat in the table of contents, so the longest span wins."""
    heads = [(i, m.group(1).upper(), m.group(2).strip()) for i, l in enumerate(lines) if (m := ITEM_RE.match(l))]
    # some filers repeat "Item 7" at the top of every page; consecutive repeats are one section
    repeats = {i for (_, prev, _), (i, num, _) in zip(heads, heads[1:]) if prev == num}
    heads = [(i, num, title or next((t for j, n, t in heads[k + 1:] if n == num and t), ""))
             for k, (i, num, title) in enumerate(heads) if i not in repeats]
    items = {}
    for k, (i, num, title) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        if num not in items or end - i > items[num][2] - items[num][1]:
            items[num] = (title, i, end)
    notes = [(i, m.group(1), m.group(2).strip()) for i, l in enumerate(lines) if (m := NOTE_RE.match(l))]
    allnotes = []
    for k, (i, num, title) in enumerate(notes):
        end = notes[k + 1][0] if k + 1 < len(notes) else len(lines)
        allnotes.append((f"Note {num}. {title}", title, lines[i + 1:min(end, i + 400)]))
    secs = {num: (f"Item {num}. {t}".strip(" ."), [lines[j] for j in range(a + 1, b) if j not in repeats])
            for num, (t, a, b) in items.items()}
    return secs, allnotes


NOTE_MIN_PROSE = 300   # characters of sentence-length lines for a debt note to count


def pick_debt_notes(notes, k=2):
    """Up to k debt notes with real content, in filing order, merged (corporate debt and vehicle-program debt, for example)."""
    # real content = enough sentence-length prose; an entry in an index of notes has almost none.
    # (Counted in characters, not lines: Microsoft's debt note is 7 lines once its tables are dropped.)
    c = [(label, body) for label, title, body in notes
         if DEBT_RE.search(title) and sum(len(l) for l in body if len(l) >= 80) >= NOTE_MIN_PROSE]
    top = sorted(sorted(c, key=lambda x: -len(x[1]))[:k], key=lambda x: [l for l, _ in c].index(x[0]))
    if not top:
        return None
    return " / ".join(l for l, _ in top), [ln for _, b in top for ln in b]


def pick_note(notes, rx):
    """The longest note whose title matches rx (headings can also appear in an index of notes)."""
    c = [(label, body) for label, title, body in notes if rx.search(title)]
    return max(c, key=lambda x: len(x[1])) if c else None


def _cut(p):
    if len(p) <= PARA_MAX:
        return p
    cut = max(p.rfind(". ", 0, PARA_MAX), p.rfind("; ", 0, PARA_MAX))
    return (p[:cut + 1] if cut > 200 else p[:PARA_MAX].rsplit(" ", 1)[0]) + " [...]"


# Subheadings that usually sit above the paragraphs a topic needs (MD&A and notes are organised this way)
HEADS = {
    "competition": r"competiti|competitors",
    "results_of_operations": r"results of operations|compared to|compared with|net sales|^sales$|^revenues?$|^net revenues?",
    "operating_costs": r"operating expenses|gross (profit|margin)|cost of|selling, general|^sg&a|expenses",
    "segments_and_geography": r"segment|americas|international|geograph|region",
    "customers_and_seasonality": r"season|concentration",
    "liquidity_and_capital": r"liquidity|capital resources|financial condition|capital expenditures|^overview$",
    "cash_flows": r"cash flows?|operating activities|investing activities|financing activities",
    "debt_note": r"^debt|long-term (corporate )?debt|borrowing|financing arrangements|credit (facilit|agreement)|notes",
    "covenants": r"covenant|debt and financing|financing arrangements",
    "interest_and_tax": r"interest and other|interest expense|income taxes?|provision for income|other income",
    "market_risk": r"interest rate|foreign (currency|exchange)|market risk|commodity",
    "strategy_and_outlook": r"outlook|strateg|overview|priorities|business trends|highlights|looking ahead",
    "recent_developments": r"recent (developments|events|transactions)|significant (events|developments|transactions)|"
                           r"subsequent events?|acquisitions?|divestitures?|restructuring|highlights",
}
RUNIN_RE = re.compile(r"^([A-Z][A-Za-z,&\u2019' /\-]{2,60})\.\s")


def _is_heading(l):
    if len(l) > 90 or len(l) < 3 or l[-1] in ".:;,":
        return False
    if l[0] in "(\u2014_-" or l.lower().startswith(("note:", "table", "(1)")):
        return False
    letters = [c for c in l if c.isalpha()]
    if len(letters) < 3 or sum(c.isdigit() for c in l) > 0.2 * len(l):
        return False
    return l.isupper() or (l[0].isupper() and len(l.split()) <= 9)


def headings_for(lines):
    """Heading above each line: the nearest standalone subheading, or a run-in one ('Net Sales. Net sales for ...')."""
    cur, out, crit = "", [], False
    for l in lines:
        if _is_heading(l):
            crit = crit or l.upper().startswith("CRITICAL ACCOUNTING")   # accounting-policy text, not results
            cur = "" if crit else l
            out.append(cur)
            continue
        m = RUNIN_RE.match(l)
        out.append(m.group(1) if m and len(m.group(1).split()) <= 7 else cur)
    return out


NO_POLICY = {"strategy_and_outlook", "recent_developments"}


def pick_paragraphs(lines, keywords, n, head_rx=None, skip_policy=False):
    if skip_policy:     # cut at the critical accounting policies heading
        cut = next((i for i, l in enumerate(lines) if _is_heading(l) and l.upper().startswith("CRITICAL ACCOUNTING")), len(lines))
        lines = lines[:cut]
    heads = headings_for(lines)
    hre = re.compile(head_rx, re.I) if head_rx else None
    scored = []
    for i, p in enumerate(lines):
        if len(p) < 80 or "forward-looking" in p.lower() or p.endswith(":") or re.match(r"\(\w{1,2}\)", p) \
                or (len(p) < 300 and re.search(r"\b(refer to|for additional information|see (part|item|note))", p, re.I)):
            continue        # table lead-ins (the table is dropped) and footnote markers
        low = p.lower()
        hit = [k for k in keywords if k in low]
        in_head = bool(hre and hre.search(heads[i]))
        if not hit and not in_head:
            continue
        sc = 2 * len(hit) + sum(low.count(k) for k in hit) + (1 if re.search(r"[$%]", p) else 0) + (6 if in_head else 0)
        scored.append((sc, i, p))
    best = sorted(scored, key=lambda x: (-x[0], x[1]))[:n]
    return [p for _, _, p in sorted(best, key=lambda x: x[1])]


# Business overview: the opening of Item 1, up to the first section that is not about what the company does
OV_STOP = re.compile(r"^(government |supervision and )?regulat|^competiti|human capital|^employees|^our people|intellectual property|"
                     r"^seasonality|available information|^(our )?(suppliers|sourcing)|sustainability|information about our executive", re.I)
OV_HEAD = re.compile(r"overview|background|^general$|^introduction|^our (business|company|brands|customers)|products|services|"
                     r"segments?\b|what we do", re.I)
OV_MONEY = re.compile(r"how we (make money|generate revenue)|revenue model|business model|sources of revenue", re.I)
OV_SKIP = re.compile(r"context (otherwise )?requires|otherwise (indicated|specified)|free of charge|website is|forward-looking|"
                     r"principal (executive )?offices|is an? \w+ corporation that was incorporated|"
                     r"\b(included|provided|discussed|described) (is )?in (the )?(“|part |item |management)|"
                     r"description of .{0,120} (is|are) provided", re.I)
OV_CUES = re.compile(r"\b(leading|largest|provider|designs?|develops?|manufactures?|markets and sells|sells?|operates?|retailer|"
                     r"reportable segments?|business segments?|two segments|three segments|segments consist|generates? revenues?|"
                     r"consisting primarily|consists? of|line of|products and services|customers)\b", re.I)


BULLETS = "\u2022\u25e6\u25aa\u25cf\u00b7"


def join_bullets(lines):
    """A lead-in ending in ':' and the bullets after it become one paragraph, so a list keeps its context."""
    out, lead = [], False
    for l in lines:
        if lead and l[0] in BULLETS:
            out[-1] += " " + l
            continue
        lead = l.endswith(":")
        out.append(l)
    return out


def pick_overview(lines, n):
    """Paragraphs that say what the company does: early position, descriptive wording and heading all count."""
    heads, scored, pos = headings_for(lines), [], 0
    for i, p in enumerate(lines):
        if OV_STOP.search(p) and _is_heading(p):
            if scored:
                break
            continue
        if len(p) < 80 or p.endswith(":") or OV_SKIP.search(p) or re.match(r"[*(]", p):
            continue
        cues = len({m.lower() for m in OV_CUES.findall(p)})
        if p[0] in BULLETS and not re.search(r"consist|comprise|includes?\b", p):
            continue
        if cues or pos < 2:
            h = heads[i]
            bonus = 8 if OV_MONEY.search(h) else 2 if OV_HEAD.search(h) else 0
            scored.append((2 * min(cues, 4) + max(0, 8 - 2 * pos) + bonus, i, p))
        pos += 1
    best = sorted(scored, key=lambda x: (-x[0], x[1]))[:n]
    return [p for _, _, p in sorted(best, key=lambda x: x[1])]


def pick_risks(lines, keywords, n, emph):
    """Risk statements: the bold or italic sentences that open each risk factor. Paragraphs if the filing marks none."""
    cand = [(i, p) for i, p in enumerate(lines) if p in emph and p[-1] == "." and 40 <= len(p) <= 600 and len(p.split()) >= 7 and not p.isupper()]
    if len(cand) < 5:
        return pick_paragraphs(lines, keywords, 4)
    scored = [(sum(k in p.lower() for k in keywords), i, p) for i, p in cand]
    best = sorted(scored, key=lambda x: (-x[0], x[1]))[:n]
    return [p for _, _, p in sorted(best, key=lambda x: x[1])]


# Credit ratings: filers that state them do so in a small MD&A table (agency x commercial paper / long-term debt,
# or debt class x agency). html_to_lines drops tables, so ratings are read from the raw HTML here.
AGENCY_RE = re.compile(r"moody|standard\s*&\s*poor|s&p global ratings|\bs&p\b|fitch", re.I)
GRADE_RE = re.compile(r"(?<![\w-])(?:AAA|AA[+\-]?|A[+\-]?|BBB[+\-]?|BB[+\-]?|B[+\-]?|CCC[+\-]?|Aaa|Aa[123]|A[123]|Baa[123]|Ba[123]|B[123]|"
                      r"Caa[123]|P-[123]|A-[123]\+?|F[123]\+?)(?![\w])")
NOT_RATINGS_RE = re.compile(r"\bindex\b|\$\s*100\b|cumulative|total return", re.I)   # stock performance graphs name S&P too
RATINGS_MAX = 900


def extract_ratings(html, form, period_end, url, filed=None, accession=None):
    """A credit_ratings excerpt (lead-in sentence + ratings table text), or None when the filing states no ratings."""
    import warnings
    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all("table"):
        txt = _norm(re.sub(r"\s+", " ", t.get_text(" ")))
        if not (AGENCY_RE.search(txt) and len(GRADE_RE.findall(txt)) >= 2) or NOT_RATINGS_RE.search(txt) or len(txt) > 600:
            continue
        lead = ""
        for prev in t.find_all_previous(["p", "div"], limit=40):    # nearest paragraph above the table ("As of ..., our ratings were:")
            ptxt = _norm(re.sub(r"\s+", " ", prev.get_text(" ")))
            if 40 <= len(ptxt) <= 700 and re.search(r"rating", ptxt, re.I) and txt[:40] not in ptxt:
                lead = ptxt[-400:]
                break
        text = f"{lead} {txt}".strip()[:RATINGS_MAX]
        return {"id": f"credit_ratings_{form.lower()}", "topic": "credit_ratings", "supports": ["credit_rating"], "form": form,
                "period_end": period_end, "filed": filed, "accession": accession, "section": "Credit ratings table",
                "filing": url, "text": text}
    return None


def extract_excerpts(html, form, period_end, url, used=None, budget=TEXT_BUDGET, filed=None, accession=None):
    """Excerpt entries for one filing. `used` is the set of paragraphs already sent (no repeats)."""
    used = set() if used is None else used
    emph = set()
    secs, notes = find_sections(html_to_lines(html, emph))
    k = form.startswith("10-K")
    where = {"mdna": secs.get("7" if k else "2"), "mrisk": secs.get("7A" if k else "3"),
             "business": (secs["1"][0], join_bullets(secs["1"][1])) if k and "1" in secs else None, "risks": secs.get("1A") if k else None,
             "debt": pick_debt_notes(notes), "segments": pick_note(notes, SEG_RE),
             "concentration": pick_note(notes, CONC_RE), "subsequent": pick_note(notes, SUBSEQ_RE)}
    out = []
    for tid, places, kws, supports, n in TOPICS:
        paras, labels = [], []
        for pl in places:
            if where.get(pl):
                body = where[pl][1]
                if tid == "business_overview":
                    got = pick_overview(body, n)
                elif tid == "key_risks":
                    got = pick_risks(body, kws, n, emph)
                else:
                    got = pick_paragraphs(body, kws, n, HEADS.get(tid), tid in NO_POLICY)
                got = [p for p in got if p not in used and p not in paras]
                if got:
                    labels.append(where[pl][0])     # list only the sections that contributed
                    paras += got
        if not paras:
            continue
        text, kept = "", []
        for p in paras[:n]:
            p = _cut(p)
            if len(text) + len(p) + 2 > EXCERPT_MAX or len(text) + len(p) > budget:
                break
            text += ("\n\n" if text else "") + p
            kept.append(p)
        if not text:
            continue
        used.update(paras[:len(kept)])
        budget -= len(text)
        out.append({"id": f"{tid}_{form.lower()}", "topic": tid, "supports": supports, "form": form,
                    "period_end": period_end, "filed": filed, "accession": accession, "section": " / ".join(dict.fromkeys(labels)), "filing": url, "text": text})
    ratings = extract_ratings(html, form, period_end, url, filed, accession)
    if ratings:
        out.append(ratings)
    return out


def collect_filing_text(company):
    """Latest 10-K, plus the latest 10-Q if it is newer, fetched from EDGAR and reduced to excerpts."""
    H = {"User-Agent": os.getenv("SEC_USER_AGENT", "")}
    cik = company["cik"]
    sub = get_json(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=H)
    company["industry"] = sub.get("sicDescription") or None
    rec = sub["filings"]["recent"]
    rows = [dict(zip(rec, v)) for v in zip(*rec.values())]
    pick_ = {}
    for r in sorted(rows, key=lambda r: r["filingDate"], reverse=True):
        if r["form"] in ("10-K", "10-Q") and r["form"] not in pick_ and r.get("primaryDocument"):
            pick_[r["form"]] = r
    if "10-K" in pick_ and "10-Q" in pick_ and pick_["10-Q"]["filingDate"] < pick_["10-K"]["filingDate"]:
        del pick_["10-Q"]
    used, out, budget = set(), [], TEXT_BUDGET
    for form in ("10-Q", "10-K"):             # current period first, so its paragraphs are kept in a tie
        r = pick_.get(form)
        if not r:
            continue
        time.sleep(0.2)
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{r['accessionNumber'].replace('-', '')}/{r['primaryDocument']}"
        resp = requests.get(url, headers=H, timeout=60)
        resp.raise_for_status()
        ex = extract_excerpts(resp.text, form, r.get("reportDate") or r["filingDate"], url, used, budget,
                              r["filingDate"], r["accessionNumber"])
        budget -= sum(len(e["text"]) for e in ex)
        out += ex
    return sorted(out, key=lambda e: (e["topic"], e["form"]))


DESC_MAX = 500   # characters for company["description"]
SENT_END = re.compile(r"(?<=[.!?])(?<!\bInc\.)(?<!\bCorp\.)(?<!\bCo\.)(?<!\bLtd\.)(?<!\bNo\.)(?<!\bU\.S\.)(?<!\bvs\.)[\"”]?\s+(?=[A-Z\"“(])")
DESC_CUE = re.compile(r"\b(is|are) (a|an|the|one of|among)\b", re.I)
DESC_SKIP = re.compile(r"fiscal year|\b52- or 53-week|incorporated (in|under)|principal (executive )?offices", re.I)


def short_description(ft):
    """The opening sentences of the 10-K business overview, verbatim and at most DESC_MAX characters
    (always at least one sentence), for the line under the company name. None if there is no overview."""
    ex = next((e for e in ft if e["topic"] == "business_overview" and e["form"] == "10-K"), None) \
        or next((e for e in ft if e["topic"] == "business_overview"), None)
    if not ex:
        return None
    paras = [p.strip() for p in ex["text"].split("\n\n") if p.strip()]
    # first paragraph whose opening sentence describes the company (skips e.g. Alphabet's founders' quote)
    first = next((p for p in paras[:5] if DESC_CUE.search(SENT_END.split(p)[0]) or OV_CUES.search(SENT_END.split(p)[0])),
                 paras[0] if paras else "")
    out = ""
    for s in SENT_END.split(first):
        if out and DESC_SKIP.search(s):   # e.g. Apple's "fiscal year is the 52- or 53-week period..."
            continue
        if out and len(out) + 1 + len(s) > DESC_MAX:
            break
        out = f"{out} {s}".strip()
    return out or None


def write_json(doc, path):
    one = lambda o: json.dumps(o, separators=(", ", ": "))
    ft = doc["filing_text"]
    L = ["{", f'  "company": {one(doc["company"])},', '  "filing_text": [']
    L += ["    " + one(e) + ("," if i < len(ft) - 1 else "") for i, e in enumerate(ft)]
    L += ["  ]", "}"]
    Path(path).write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Pull filing text excerpts from SEC EDGAR and write them as JSON")
    ap.add_argument("ticker", nargs="?", default="AAPL")
    ap.add_argument("--out", metavar="PATH", help="output path (default context_<TICKER>.json)")
    a = ap.parse_args()
    ticker = a.ticker.upper()
    if not os.getenv("SEC_USER_AGENT"):
        sys.exit("SEC_USER_AGENT is not set (EDGAR requires it). Put it in .env, e.g. SEC_USER_AGENT=Your Name you@email.com")
    path = a.out or f"context_{ticker}.json"
    try:
        company = lookup_company(ticker, {"User-Agent": os.environ["SEC_USER_AGENT"]})
        ft = collect_filing_text(company)
        company["description"] = short_description(ft)
    except Exception as e:
        sys.exit(f"filing text NOT written: {type(e).__name__}: {str(e)[:200]}")
    write_json({"company": company, "filing_text": ft}, path)
    print(f"{company['name']} ({ticker}): {len(ft)} excerpts "
          f"({', '.join(sorted({e['topic'] for e in ft})) or 'none'}) -> {path}")
    missing = [t[0] for t in TOPICS if t[0] not in {e["topic"] for e in ft}]   # credit_ratings is optional: many filers omit them
    if missing:
        print(f"WARNING: no text found for: {', '.join(missing)}", file=sys.stderr)