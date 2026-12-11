"""Ashley: headline metrics from 10-Ks only; 10-Qs only for context + a revenue box."""
import re

from memo_metrics.config import Config
from memo_metrics.engine import compute_metrics
from memo_metrics.report.render import render_report
from tests.helpers import load

_O = {}


def out(t):
    if t not in _O:
        _O[t] = compute_metrics(load(t))
    return _O[t]


def test_columns_are_last_three_fiscal_years():
    assert out("BBWI")["periods"]["columns"] == ["FY2023", "FY2024", "FY2025"]
    assert out("NKE")["periods"]["columns"] == ["FY2024", "FY2025", "FY2026"]
    assert out("BBWI")["periods"]["headline"] == "FY2025"


def test_no_ltm_figures_in_headline_metrics():
    for name in ("gross_leverage", "fccr", "current_ratio", "fcf", "implied_interest_rate", "ev_to_ebitda"):
        assert "LTM" not in out("BBWI")["metrics"][name], name


def test_implied_rate_and_valuation_on_latest_fy():
    m = out("NKE")["metrics"]
    assert "FY2026" in m["implied_interest_rate"] and "FY2026" in m["ev_to_ebitda"]
    assert m["ev_to_ebitda"]["FY2026"]["inputs"]["ebitda"] == m["ebitda"]["FY2026"]["value"]


def test_latest_10q_revenue_box_bbwi():
    o = out("BBWI")
    q = o["latest_10q"]
    assert q["period_end"] == "2026-08-01" and q["form"] == "10-Q" and q["url"].startswith("https://www.sec.gov/")
    assert q["quarter"] == "Q2 FY26"
    assert o["metrics"]["latest_quarter_revenue"]["Q2 FY26"]["value"] == 1_514_000_000
    assert o["metrics"]["ytd_revenue"]["Q2 FY26"]["value"] == 1_378_000_000 + 1_514_000_000


def test_no_10q_box_when_latest_filing_is_10k():
    o = out("AAPL")
    assert o["latest_10q"] is None


def test_page_has_fy_columns_and_revenue_only_box():
    page = render_report(out("BBWI"))
    key = page[page.index('id="key"'):page.index('id="revenue"')]
    assert "<th>LTM</th>" not in key and "<th>FY2023</th>" in key
    box = key[key.index("Latest quarter"):]
    assert "$1.51bn" in box and "10-Q" in box
    assert "margin" not in box.lower() and "debt" not in box.lower()


def test_page_says_no_newer_10q_for_apple():
    assert "no 10-Q since" in render_report(out("AAPL"))


def test_working_capital_fiscal_years_only():
    wc = out("BBWI")["series"]["working_capital_days"]
    assert all(p["label"].startswith("FY") for p in wc)


def test_ltm_switch_brings_it_back():
    o = compute_metrics(load("BBWI"), Config(show_ltm=True))
    assert o["periods"]["columns"][-1] == "LTM"
