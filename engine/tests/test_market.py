"""Valuation from FMP market data: price x SEC shares, else FMP's own market cap (labelled)."""
import pytest

from memo_metrics.engine import compute_metrics
from memo_metrics.report.render import render_report
from tests.helpers import load

_O = {}


def out(t):
    if t not in _O:
        _O[t] = compute_metrics(load(t))
    return _O[t]


def test_nike_market_cap_falls_back_to_fmp_quote():
    m = out("NKE")["metrics"]["market_cap"]["FY2026"]
    assert m["value"] == 59_234_116_619 and m["status"] == "ok" and "market_cap_from_fmp_quote" in m["flags"]


def test_nike_ev_and_multiple_computed():
    o = out("NKE")["metrics"]
    ev = o["enterprise_value"]["FY2026"]
    assert ev["value"] == pytest.approx(59_234_116_619 + o["total_funded_debt"]["FY2026"]["value"] - o["cash"]["FY2026"]["value"])
    assert o["ev_to_ebitda"]["FY2026"]["value"] == pytest.approx(ev["value"] / o["ebitda"]["FY2026"]["value"])


def test_page_shows_valuation_box_with_source():
    page = render_report(out("NKE"))
    key = page[page.index('id="key"'):page.index('id="revenue"')]
    assert "Market cap" in key and "$59.23bn" in key and "EV / EBITDA" in key
    assert "Price $39.88" in key and "FMP" in key


def test_no_price_still_shows_not_disclosed():
    page = render_report(out("BBWI"))
    key = page[page.index('id="key"'):page.index('id="revenue"')]
    assert "Market cap" in key and "not disclosed" in key
