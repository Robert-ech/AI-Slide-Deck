import html as html_mod
import json
import re
import subprocess
import sys

import pytest

from memo_metrics.report.format import fmt, fmt_value, status_class, title_for


@pytest.mark.parametrize("v,u,out", [(7_291_000_000, "usd", "$7.29bn"), (284_000_000, "usd", "$284m"), (950, "usd", "$950"),
                                     (-14_045_000_000, "usd", "-$14.05bn"), (2.8203, "x", "2.8x"), (-0.978, "x", "-1.0x"),
                                     (0.12823, "fraction", "12.8%"), (35.36, "bp", "+35bp"), (-1.97, "bp", "-2bp"),
                                     (78.2, "days", "78 days")])
def test_fmt_value(v, u, out):
    assert fmt_value(v, u) == out


def test_fmt_status_text():
    assert fmt({"value": None, "unit": "x", "status": "unavailable", "reason": "r"}) == "not disclosed"
    assert fmt({"value": None, "unit": "x", "status": "not_meaningful"}) == "n.m."
    assert fmt({"value": None, "unit": "x", "status": "not_applicable"}) == "n/a"
    assert fmt({"value": 2.0, "unit": "x", "status": "estimated"}) == "2.0x"
    assert status_class("estimated") == "est" and status_class("unavailable") == "na" and status_class("ok") == "ok"


def test_title_lists_formula_flags_reason():
    t = title_for({"formula": "a / b", "inputs": {"a": 1}, "flags": ["f1"], "reason": "why"})
    assert "a / b" in t and "f1" in t and "why" in t


from memo_metrics.report.charts import bar_chart


def test_bar_count_and_order():
    s = bar_chart([{"label": "A", "v": 1}, {"label": "B", "v": 2}], "v", unit="usd")
    assert s.count('class="bar') == 2 and s.index(">A<") < s.index(">B<")


def test_null_is_gap_not_bar():
    s = bar_chart([{"label": "A", "v": None}, {"label": "B", "v": 2}], "v", unit="usd")
    assert s.count('class="bar') == 1 and 'class="gap"' in s


def test_negative_bar_renders():
    s = bar_chart([{"label": "A", "v": -1.0}, {"label": "B", "v": 2.0}], "v", unit="x")
    assert s.count('class="bar') == 2 and "-1.0x" in s


def test_highlight_and_marker():
    s = bar_chart([{"label": "A", "v": 1, "m": 0.5}, {"label": "B", "v": 3, "m": 1}], "v", unit="x",
                  highlight_max=True, marker_key="m")
    assert 'class="bar hi"' in s and s.count('class="marker"') == 2


def test_top_labels():
    s = bar_chart([{"label": "A", "v": 1, "y": 0.05}], "v", unit="usd", top_key="y", top_unit="fraction")
    assert "5.0%" in s


from memo_metrics.engine import compute_metrics
from memo_metrics.report.render import render_report
from tests.helpers import load, make_raw

_OUT = {}


def out_for(t):
    if t not in _OUT:
        _OUT[t] = compute_metrics(load(t))
    return _OUT[t]


@pytest.mark.parametrize("t", ["AAPL", "BBWI", "YETI", "COST"])
def test_page_complete(t):
    out = out_for(t)
    page = render_report(out)
    assert page.startswith("<!DOCTYPE html>")
    assert "Metrics preview — not the client memo" in page
    assert not re.search(r"\bNone\b|\bnan\b", page)
    for k in ["revenue", "gross_leverage", "fccr", "current_ratio"]:
        for p in out["periods"]["columns"]:
            assert html_mod.escape(fmt(out["metrics"][k][p])) in page
    for sid in set(re.findall(r'href="#(S\d+)"', page)):
        assert f'id="{sid}"' in page
    for m in out["metrics"].values():
        for rec in m.values():
            if rec["status"] == "unavailable":
                assert html_mod.escape(rec["reason"]) in page
    for sec in ["key", "revenue", "margins", "debt", "liquidity", "cashflow", "quality", "sources"]:
        assert f'id="{sec}"' in page
    assert "screening only" in page and "not a contractual coupon" in page


def test_name_escaped():
    out = json.loads(json.dumps(out_for("BBWI")))
    out["company"]["name"] = "A & <B>"
    assert "A &amp; &lt;B&gt;" in render_report(out)


def test_bank_renders_na():
    rows = [{"item": "revenue", "value": 100, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    page = render_report(compute_metrics(make_raw(rows, sic="6021")))
    assert "n/a" in page and not re.search(r"\bNone\b|\bnan\b", page)


def test_cli_writes_report(tmp_path):
    src = tmp_path / "m.json"
    src.write_text(json.dumps(out_for("YETI")))
    dst = tmp_path / "r.html"
    subprocess.run([sys.executable, "-m", "memo_metrics.report", str(src), "-o", str(dst)], check=True)
    assert dst.read_text().startswith("<!DOCTYPE html>")


def test_tables_scroll_on_narrow_screens():
    page = render_report(out_for("BBWI"))
    assert page.count('<div class="tw"><table>') == page.count("<table>")


def test_quality_items_grouped_by_reason():
    page = render_report(out_for("BBWI"))
    q = page[page.index('id="quality"'):page.index('id="sources"')]
    assert q.count("<li>") <= 10          # ~40 metric-periods collapse into a few reasons
    assert "depreciation_excludes_amortization (FY2022, FY2023" in q.replace("</b>", "").replace("<b>", "")
    assert "Affects: ebitda" in q


def test_check_detail_money_formatted():
    page = render_report(out_for("BBWI"))
    assert "7561000000" not in page and "$7,561m" in page


def test_largest_maturity_labelled_with_bucket_year():
    page = render_report(out_for("BBWI"))
    assert "Largest maturity (After FY2030)" in page and "Largest maturity (FY2025)" not in page


def test_estimated_bars_styled():
    s = bar_chart([{"label": "A", "v": 1, "status": "estimated"}, {"label": "B", "v": 2, "status": "ok"}], "v", unit="x")
    assert s.count('class="bar est"') == 1


def test_check_detail_keeps_difference_visible():
    page = render_report(out_for("BBWI"))
    assert "$7,561m vs annual $7,560m" in page




def test_stacked_debt_chart_and_no_payout():
    from tests.helpers import with_xbrl
    out = compute_metrics(with_xbrl())
    html = render_report(out)
    segs = sum(len(b["segments"]) for b in out["series"]["debt_composition"])
    assert html.count('<rect class="seg ') == segs == 6
    assert "Senior · With subsidiary guarantee" in html and "Seniority not stated · Without subsidiary guarantee" in html
    assert "6.625% notes due Oct 2030" in html and "Debt by type" in html
    assert "Payout" not in html and "payout" not in out["metrics"]


def test_unsplit_debt_bar_explains_why():
    html = render_report(compute_metrics(load("BBWI")))
    assert "Not split" in html and "per-instrument debt not in the input" in html


def test_amber_only_means_estimated():
    css = render_report(compute_metrics(load("BBWI"))).split("<style>")[1].split("</style>")[0]
    for amber in ("#c0782b", "#e0a15a"):
        assert amber not in css
    s = bar_chart([{"label": "A", "v": 1}, {"label": "B", "v": 3}], "v", unit="usd", highlight_max=True)
    assert 'class="tag"' in s and ">largest<" in s
