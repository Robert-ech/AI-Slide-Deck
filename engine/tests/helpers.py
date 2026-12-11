import json
from pathlib import Path

from memo_metrics.config import TAGS

FIX = Path(__file__).parent / "fixtures"


def load(ticker: str) -> dict:
    return json.loads((FIX / f"{ticker}.json").read_text())


def make_raw(rows: list[dict], sic: str = "5990", fye: str = "0131") -> dict:
    """Tiny arithmetic test inputs. Never real data, never reaches a memo."""
    full = []
    for r in rows:
        d = {"unit": "USD", "form": "10-K", "filed": "2026-03-01", "accn": "A1", "taxonomy": "us-gaap",
             "filing_fy": None, "filing_fp": None, "source_url": "u", "period_start": None, "frame": None}
        d.update(r)
        d.setdefault("tag", TAGS[d["item"]][0])
        full.append(d)
    return {"company": {"ticker": "TEST", "cik": "0", "name": "Test Co", "sic": sic,
                        "sic_description": "", "fiscal_year_end": fye},
            "filings": [], "line_items": full}


def with_xbrl(ticker: str = "BBWI") -> dict:
    """Real fixture plus the per-instrument debt rows from its two saved 10-K XBRL files."""
    from xbrl_debt import extract_debt_rows
    raw = load(ticker)
    rows = []
    for path in sorted((FIX / "xbrl").glob(f"{ticker}_*.xml")):
        f = next((f for f in raw["filings"] if f["form"] == "10-K" and f["report_date"] == path.stem.split("_")[1]),
                 {"form": "10-K", "accn": path.stem, "filed": path.stem.split("_")[1], "index_url": "u"})
        rows += extract_debt_rows(path.read_bytes(), f)
    raw["debt_instruments"] = rows
    return raw
