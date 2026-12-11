import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
import requests
from bs4 import BeautifulSoup


try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

# STEP 1: FIND THE COMPANY AND ITS LATEST 10K filing

## Constants (unchanging variables through the entirety of the program's execution)
SEC_HEADERS = {"User-Agent": os.getenv("SEC_USER_AGENT", "")} # gets the SEC Edgar environment variable API key stored locally in the .env file in the os 
TIMEOUT = 30

## Now the two lookup functions:

def find_company(ticker):
    rows = requests.get("https://www.sec.gov/files/company_tickers.json", 
                        headers=SEC_HEADERS,
                        timeout=TIMEOUT)
    rows.raise_for_status()
    rows = rows.json()
    for row in rows.values():
        if row['ticker'].upper() == ticker:
            return {
                "name": row['title'], 
                "ticker": ticker,
                "cik": str(row["cik_str"]).zfill(10)
            }
    sys.exit(f"Ticker {ticker} not found on EDGAR")

def latest_10K(cik):
    subs = requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json",
                        headers=SEC_HEADERS,
                        timeout=TIMEOUT)
    subs.raise_for_status()
    subs = subs.json()
    recent = subs["filings"]["recent"]
    for i, form in enumerate(recent["form"]):
        if form == "10-K":
            acc = recent["accessionNumber"][i]
            url = (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"f"{acc.replace('-','')}/{recent['primaryDocument'][i]}")
            return {"accession": acc,
                    "filed": recent["filingDate"][i],
                    "url": url}
    sys.exit("No 10-k found")


# STEP 2: PULL OUT ITEM 3, LEGAL PROCEEDINGS (and the contingencies note it points to)

ITEM3 = re.compile(r"item\s*3\s*[.:\-]?\s*legal\s+proceedings", re.I)
ITEM3_END = re.compile(r"item\s*4\s*[.:\-]?\s*mine\s+safety|item\s*4\s*[.:\-]?\s*\(?removed|part\s+ii\b", re.I)
# Text just before a cross-reference, e.g. 'see the disclosures under the caption "Item 3. Legal Proceedings"'
CROSS_REF_BEFORE = re.compile(r"(see|under|caption|in|and)\W{0,4}$|[\"“']\s*$", re.I)
LEGAL_CAP = 12000
NOTE_CAP = 8000


def filing_text(url):
    html = requests.get(url, headers=SEC_HEADERS, timeout=TIMEOUT).text
    text = BeautifulSoup(html, "html.parser").get_text(" ")
    return re.sub(r"\s+", " ", text.replace("\xa0", " "))


def item3_from_text(text):
    """The real Item 3 section: skip the table of contents and cross-references
    in the risk factors / notes, which the old 'longest match' rule picked up for large filers."""
    best = ""
    for m in ITEM3.finditer(text):
        before = text[max(0, m.start() - 40): m.start()]
        after = text[m.end(): m.end() + 3]
        if CROSS_REF_BEFORE.search(before) or re.match(r"\s*[\"”,]", after):
            continue
        end = ITEM3_END.search(text, m.end())
        stop = end.start() if end else m.end() + LEGAL_CAP
        chunk = text[m.start(): min(stop, m.start() + LEGAL_CAP)]
        if len(chunk) > len(best):  # the table of contents entry is the short one
            best = chunk
    return best.strip()


def legal_note_from_text(text, item3):
    """When Item 3 says 'see Note 9', pull that note: it usually holds the named cases,
    accrued amounts and settlement figures that Item 3 only summarizes."""
    m = re.search(r"Note\s+(\d{1,2})\b", item3)
    if not m:
        return ""
    n = int(m.group(1))
    head = re.compile(rf"(?:Note\s*)?\b{n}\s*[.:\-–—]?\s*(?:Commitments\s+and\s+)?(?:Contingenc|Legal|Litigation)", re.I)
    nxt = re.compile(rf"(?:Note\s*)?\b{n + 1}\s*[.:\-–—]\s*[A-Z][a-z]+")
    best = ""
    for h in head.finditer(text):
        end = nxt.search(text, h.end() + 200)
        chunk = text[h.start(): min(end.start() if end else len(text), h.start() + NOTE_CAP)]
        if len(chunk) > len(best):
            best = chunk
    return best.strip() if len(best) > 300 else ""


def item3_text(url):
    return item3_from_text(filing_text(url))


# STEP 3: GRAB RECENT HEADLINES FROM GOOGLE NEWS
# One plain query returns mostly consumer and lifestyle stories (sales, recipes, gift guides).
# Two more queries go after what a lender cares about: legal and regulatory exposure, and
# capital-structure and management news. Results are merged, de-duplicated and ranked.

NEWS_QUERIES = {
    "general": '"{name}"',
    "legal": '"{name}" (lawsuit OR sued OR settlement OR "class action" OR investigation OR probe OR SEC OR DOJ OR FTC OR fine OR penalty OR recall OR breach OR fraud)',
    "credit": '"{name}" (debt OR bonds OR notes OR refinancing OR downgrade OR "credit rating" OR Moody\'s OR Fitch OR "S&P" OR layoffs OR restructuring OR guidance OR CEO OR CFO OR acquisition OR "credit facility" OR bankruptcy)',
}
RISK_WORDS = r"\b(?:lawsuit|sue[sd]?|settle|class action|investigat|probe|subpoena|SEC\b|DOJ|FTC|fined|fines\b|penalt|recall|breach|hack|fraud|antitrust|indict|charged|whistleblower|bankrupt|default|going concern|restat)"
CREDIT_WORDS = r"\b(?:debt|bond|notes? offering|refinanc|downgrad|upgrad|rating|Moody|Fitch|S&P|credit|loan|leverage|layoff|job cuts|restructur|guidance|outlook|CEO|CFO|steps down|resign|acqui|merger|buyback|dividend|impairment|write-?down|store closures|earnings|profit warning|misses|cuts? forecast)"
NOISE_WORDS = r"\bdeals?\b|\bsale\b|% off|coupon|black friday|cyber monday|gift|advent|candle day|recipe|how to get|here'?s how|we tried|i tried|best .* to buy|shop(ping)? guide|my career|heiress|celebrity|tiktok"
NEWS_POOL = 30   # candidates the model reviews
NEWS_KEEP = 10   # headlines written to the JSON


def _feed(query):
    try:
        r = requests.get("https://news.google.com/rss/search",
                         params={"q": f"{query} when:90d", "hl": "en-US", "gl": "US", "ceid": "US:en"},
                         timeout=TIMEOUT)
        return ET.fromstring(r.content).iter("item")
    except (requests.RequestException, ET.ParseError) as e:
        print(f"News query skipped ({type(e).__name__}): {query[:60]}", file=sys.stderr)
        return []


def keyword_score(title, query_kind):
    score = 3 * bool(re.search(RISK_WORDS, title, re.I)) + 2 * bool(re.search(CREDIT_WORDS, title, re.I))
    score -= 3 * bool(re.search(NOISE_WORDS, title, re.I))
    return score + (query_kind != "general")


def headlines(name, limit=NEWS_POOL):
    core = next((w for w in re.findall(r"[A-Za-z0-9]+", name) if len(w) >= 3), name).lower()
    cutoff = (date.today() - timedelta(days=90)).isoformat()
    seen, stories, out = set(), [], []
    for kind, template in NEWS_QUERIES.items():
        for item in _feed(template.format(name=name)):
            title = item.findtext("title", "")
            outlet = item.findtext("source", "")
            if outlet and title.endswith(" - " + outlet):
                title = title[: -len(" - " + outlet)]
            key = re.sub(r"\W+", " ", title.lower()).strip()
            # untitled filings ("Document" from SEC.gov) and stories that never name the company
            if key in seen or len(key) < 15 or core not in key:
                continue
            seen.add(key)
            # the same story syndicated under different headlines (e.g. one recall, eight outlets)
            words = {w.rstrip("s") for w in key.split() if len(w) >= 4 and w != core}
            if any(len(words & s) >= 0.5 * min(len(words), len(s)) for s in stories if s and words):
                continue
            try:
                published = parsedate_to_datetime(item.findtext("pubDate")).date().isoformat()
            except (TypeError, ValueError):
                continue
            if published < cutoff:  # Google drops when:90d on some OR queries
                continue
            stories.append(words)
            out.append({"title": title, "url": item.findtext("link", ""), "outlet": outlet,
                        "date": published, "score": keyword_score(title, kind), "kind": kind})
    # Balance the pool across the three queries so a flood of minor lawsuits
    # (common for very large companies) doesn't crowd out debt and management news
    out.sort(key=lambda n: (n["score"], n["date"]), reverse=True)
    groups = [[n for n in out if n["kind"] == k] for k in NEWS_QUERIES]
    pool = []
    while len(pool) < limit and any(groups):
        for g in groups:
            if g and len(pool) < limit:
                pool.append(g.pop(0))
    pool.sort(key=lambda n: (n["score"], n["date"]), reverse=True)
    return pool


# STEP 4: HAVE LLM SUMMARIZE (provider of the specific LLM set in .env)
SYSTEM = ("You are a senior credit analyst at a commercial bank, reviewing a borrower for a loan. "
          "You care about anything that changes the company's ability and willingness to repay: cash flow, "
          "liquidity, leverage, refinancing access, contingent liabilities, regulatory standing and management credibility. "
          "You are skeptical and specific. Use only the sources you are given. Reply with JSON only.")

LEVELS = ("Low", "Medium", "High")
SENTIMENTS = ("Positive", "Neutral", "Mixed", "Negative")
RELEVANCE = ("High", "Medium", "Low", "None")
TAGS = ("Legal", "Regulatory", "Fraud", "Distress", "Cyber/Safety", "Credit", "Leadership", "-")


def summarize(company, legal, note, news):
    key = os.getenv("LLM_API_KEY")
    if not key:
        return None
    from openai import OpenAI
    client = OpenAI(api_key=key,
                    base_url=os.getenv("LLM_BASE_URL") or None,
                    timeout=90,
                    max_retries=2)
    lines = "\n".join(f'[news-{i + 1}] {n["date"]} {n["outlet"]}: {n["title"]}' for i, n in enumerate(news))
    note_block = f"\n[10k-note] Legal contingencies note referenced by Item 3:\n{note}\n" if note else ""
    prompt = f"""Assess the reputational and legal risk of {company['name']} as a lender would.
[10k] is Item 3 Legal Proceedings from the latest 10-K. [news-N] are headlines from the last 90 days.

[10k] {legal or 'No Item 3 text found.'}
{note_block}
{lines or 'No headlines found.'}

How to judge:
- Lender's view, not an equity investor's. Debt-funded buybacks, leveraged M&A, rating downgrades,
  executive departures, guidance cuts and large unaccrued claims are negative for creditors even if
  the stock rises. Product launches, promotions and marketing are not credit news.
- For the 10-K: say whether any matter is named, quantified or accrued, and whether it could plausibly
  hit liquidity. "Ordinary course, not material" boilerplate with no named matters means routine legal risk; say so plainly.
- Do not pad. If nothing in the news matters to a lender, say that news flow is routine or promotional.
- Never invent amounts, parties or outcomes that are not in the text.

Reply with JSON only:
{{"level": "Low" | "Medium" | "High",
  "sentiment": "Positive" | "Neutral" | "Mixed" | "Negative",
  "summary": "2-3 sentences, under 55 words. Lead with the credit takeaway, state the sentiment and the specific reason (name the matter, agency or event).",
  "legal": "one sentence, under 30 words, on the 10-K legal disclosure and its potential liquidity impact",
  "key_points": [{{"point": "under 20 words", "impact": "Negative" | "Positive" | "Neutral", "sources": ["10k" | "10k-note" | "news-N", ...]}}],
  "headlines": {{"news-1": {{"relevance": "High" | "Medium" | "Low" | "None",
                             "tag": "Legal" | "Regulatory" | "Fraud" | "Distress" | "Cyber/Safety" | "Credit" | "Leadership" | "-",
                             "sentiment": "Positive" | "Neutral" | "Negative"}}, ...}}}}

Rate every headline. relevance: High = could move cash flow, liquidity, leverage, ratings, contingent
liabilities or management credibility (litigation or enforcement against the company, rating actions,
debt raises, guidance cuts, restructurings, large M&A, CEO/CFO exits, breaches, major recalls);
Medium = earnings results, analyst calls, strategy shifts, store footprint changes; Low = routine
business news; None = promotions, deals, lifestyle, or not really about this company.
tag "-" means not a risk (the company suing someone else is "-"). sentiment is for a lender.
key_points: at most 4, most important first, only credit-relevant items.
level: Low = nothing material; Medium = notable matters worth monitoring but not threatening repayment;
High = material litigation, enforcement, fraud, or financial distress."""

    try:
        resp = client.chat.completions.create(
            model=os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"),
            messages=[{"role": "system", "content": SYSTEM},
                      {"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=4000,
            reasoning_effort="low"
        )
        content = resp.choices[0].message.content or ""
        result = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip()))
    except Exception as e:
        print(f"LLM summary skipped: {type(e).__name__}: {e}", file=sys.stderr)
        return None
    return clean_summary(result, len(news), bool(note))


def clean_summary(result, n_news, has_note):
    """Don't trust the shape blindly: coerce every enum, drop citations to sources that don't exist."""
    def pick(value, allowed, default=None):
        return value if value in allowed else default

    if result.get("level") not in LEVELS:
        print(f"LLM gave an unexpected level: {result.get('level')!r}", file=sys.stderr)
    valid_ids = {"10k", *(["10k-note"] if has_note else []), *(f"news-{i + 1}" for i in range(n_news))}
    rated = result.get("headlines") if isinstance(result.get("headlines"), dict) else {}
    points = []
    for p in result.get("key_points") or []:
        if isinstance(p, dict) and isinstance(p.get("point"), str) and p["point"].strip():
            points.append({"point": p["point"].strip(),
                           "impact": pick(p.get("impact"), ("Negative", "Positive", "Neutral"), "Neutral"),
                           "sources": [s for s in p.get("sources") or [] if s in valid_ids]})
    return {
        "level": pick(result.get("level"), LEVELS),
        "sentiment": pick(result.get("sentiment"), SENTIMENTS),
        "summary": result.get("summary") if isinstance(result.get("summary"), str) else None,
        "legal": result.get("legal") if isinstance(result.get("legal"), str) else None,
        "key_points": points[:4],
        "headlines": {k: {"relevance": pick(v.get("relevance"), RELEVANCE, "Low"),
                          "tag": pick(v.get("tag"), TAGS, "-"),
                          "sentiment": pick(v.get("sentiment"), ("Positive", "Neutral", "Negative"), "Neutral")}
                      for k, v in rated.items() if isinstance(v, dict) and k in valid_ids},
    }

# STEP 5: WRITE THE JSON AND WIRE IT ALL TOGETHER

## This step packs everything into the same shape as Saksham's metrics JSON and add `get_reputation(ticker)`, the function the backend calls

def build(tenk, legal, note, news, summary):
    summary = summary or {}
    rated = summary.get("headlines", {})
    rows = []
    for i, n in enumerate(news):
        r = rated.get(f"news-{i + 1}")
        rows.append({"date": n["date"],
                     "tag": r["tag"] if r else "-",
                     "relevance": r["relevance"] if r else None,
                     "sentiment": r["sentiment"] if r else None,
                     "title": n["title"],
                     "outlet": n["outlet"],
                     "url": n["url"],
                     "_id": f"news-{i + 1}"})
    if rated:
        # Most credit-relevant first (the UI shows the top few); promotional noise is dropped
        rank = {"High": 0, "Medium": 1, "Low": 2}
        rows = [r for r in rows if r["relevance"] != "None"]
        rows.sort(key=lambda r: r["date"], reverse=True)
        rows.sort(key=lambda r: rank.get(r["relevance"], 3))  # stable sort: newest first within each band
    rows = rows[:NEWS_KEEP]
    # Headlines were re-ordered, so point key-point citations at their new position
    # (news-N matches the order the frontend numbers news sources in)
    new_id = {r.pop("_id"): f"news-{j + 1}" for j, r in enumerate(rows)}
    key_points = [{**p, "sources": [new_id.get(s, s) for s in p["sources"] if s in new_id or not s.startswith("news-")]}
                  for p in summary.get("key_points", [])]
    flag = {
        "unit": "label",
        "period": "90d",
        "value": summary.get("level"),
        "sources": [{"name": "EDGAR", "type": "direct"},
                    {"name": "Google News", "type": "derived"}],
        "spread_pct": None,
        "link": tenk["url"]
    }
    text = summary.get("summary") or "Not summarized: no LLM_API_KEY set."
    return {
        "reputation_flag": flag,
        "headlines": rows,
        "reputation_summary": {
            "text": text,
            "sentiment": summary.get("sentiment"),
            "legal_assessment": summary.get("legal"),
            "key_points": key_points,
            "legal_excerpt": legal[:4000] or None,
            "legal_note_excerpt": note[:4000] or None,
            "as_of": date.today().isoformat()
        }
    }

## the one function the backend calls; return the reputation dictionary object

def get_reputation(ticker):
    company = find_company(ticker.upper())
    tenk = latest_10K(company["cik"])
    text = filing_text(tenk["url"])
    legal = item3_from_text(text)
    note = legal_note_from_text(text, legal) if legal else ""
    name = re.sub(r"[,\s]+(inc\.?|corp\.?|corporation|co\.?|ltd\.?|plc)\b.*$", "", company["name"], flags=re.I)
    news = headlines(name)
    summary = summarize(company, legal, note, news)

    return build(tenk, legal, note, news, summary)


 # manual test that only runs if reputations.py file is executed directly, as a manual test; so this block doesn't run when this file is called from a website query
if __name__ == "__main__":
    # only: python reputation.py WMT
    ticker = (sys.argv[1] if len(sys.argv) > 1 else "WMT").upper()
    out = get_reputation(ticker)
    rs = out["reputation_summary"]
    print("Flag:", out["reputation_flag"]["value"], "| Sentiment:", rs["sentiment"])
    print("Summary:", rs["text"])
    if rs["legal_assessment"]:
        print("Legal:", rs["legal_assessment"])
    for p in rs["key_points"]:
        print("  *", p["impact"], "|", p["point"], p["sources"])
    for h in out["headlines"]:
        print(" ", h["date"], h["relevance"] or "?", h["sentiment"] or "?", h["tag"], "|", h["title"])
    Path("data").mkdir(exist_ok=True)
    path = Path("data") / f'{ticker}_reputation.json'
    path.write_text(json.dumps(out, indent=2))
    print("Wrote", path)
