"""Memo figures come from 10-Ks; 10-Qs are cited only for revenue (latest-quarter box and the quarterly revenue chart).
Failed checks are flagged."""
import copy
from memo_metrics.engine import compute_metrics
from memo_metrics.report.render import render_report
from tests.helpers import load


def test_10q_cited_only_by_latest_box_or_flagged_estimates():
    for t in ["AAPL", "BBWI", "YETI", "COST", "NKE"]:
        out = compute_metrics(load(t))
        q = {s["id"] for s in out["sources"] if (s.get("form") or "").startswith("10-Q")}
        for name, per in out["metrics"].items():
            if name in ("latest_quarter_revenue", "ytd_revenue", "quarterly_revenue"):
                continue
            for k, r in per.items():
                if set(r["sources"]) & q:
                    assert r["status"] == "estimated" and r["flags"], (t, name, k)


def test_quarter_check_still_runs_in_background():
    out = compute_metrics(load("BBWI"))
    assert any(c["name"] == "quarters_sum_to_year" for c in out["checks"])
    assert "peak_quarter_share" not in out["metrics"]
    # quarterly revenue is charted (revenue only, no quarterly growth or other quarterly metrics)
    qs = out["series"]["quarterly_revenue"]
    assert 0 < len(qs) <= 8 and all(set(p) == {"label", "period_end", "value", "status"} for p in qs)


def test_failed_check_flagged_at_top():
    out = compute_metrics(load("BBWI"))
    html = render_report(out)
    assert 'class="alert"' not in html
    bad = copy.deepcopy(out)
    bad["checks"][0]["passed"] = False
    html = render_report(bad)
    assert 'class="alert"' in html and html.index('class="alert"') < html.index('id="key"')


def test_tables_use_same_columns():
    out = compute_metrics(load("BBWI"))
    html = render_report(out)
    liq = html[html.index('id="liquidity"'):html.index('id="cashflow"')]
    first_col = out["periods"]["columns"][0]
    earlier = f"FY{int(first_col[2:]) - 1}"
    assert earlier not in liq
