"""Fixes found on Nike (a company whose tags differ from our lists)."""
import re

from memo_metrics.engine import compute_metrics
from memo_metrics.report.render import render_report
from tests.helpers import load

_O = {}


def out(t):
    if t not in _O:
        _O[t] = compute_metrics(load(t))
    return _O[t]


def test_untagged_after_y5_is_unavailable_when_buckets_dont_reconcile():
    m = out("NKE")["metrics"]["maturities"]
    after = m["After FY2031"]
    assert after["status"] == "unavailable" and after["value"] is None
    assert "3,500" in after["reason"] or "3500" in after["reason"]


def test_untagged_bucket_still_zero_when_buckets_reconcile_yeti():
    after = out("YETI")["metrics"]["maturities"]["After FY2030"]
    assert after["value"] == 0 and after["status"] == "ok"


def _quality(page):
    return page[page.index('id="quality"'):page.index('id="sources"')]


def _no_op_income():
    """A real company with its operating-income rows removed (and no EBIT inputs in this older pull)."""
    if "BBWI-noop" not in _O:
        raw = load("BBWI")
        raw["line_items"] = [r for r in raw["line_items"] if r["item"] != "operating_income"]
        _O["BBWI-noop"] = compute_metrics(raw)
    return _O["BBWI-noop"]


def test_quality_lists_root_causes_not_every_metric():
    q = _quality(render_report(_no_op_income()))
    assert q.count("<li>") <= 8
    assert "operating_income" in q


def test_row_missing_everywhere_collapses_to_one_cell():
    page = render_report(_no_op_income())
    key = page[page.index('id="key"'):page.index('id="revenue"')]
    row = re.search(r"<tr><td>EBITDA</td>(.*?)</tr>", key).group(1)
    assert 'colspan="3"' in row and "operating_income" in row


def test_chart_with_no_data_replaced_by_note():
    page = render_report(_no_op_income())
    debt = page[page.index('id="debt"'):page.index('id="liquidity"')]
    assert "Leverage chart not available" in debt
