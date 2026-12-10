"""Regression tests for the final-review findings."""
import pytest

from memo_metrics import inputs
from memo_metrics.config import Config
from memo_metrics.context import Context
from memo_metrics.engine import compute_metrics
from memo_metrics.metrics import debt, leverage
from memo_metrics.result import Status
from tests.helpers import load, make_raw

Y = ("2025-01-01", "2025-12-31")
RFC, REV = "RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"


def _r(tag, s, e, v, form="10-Q"):
    return {"item": "revenue", "tag": tag, "value": v, "period_start": s, "period_end": e, "form": form}


def test_c1_q4_never_mixes_tags():
    rows = [_r(RFC, *Y, 900, "10-K"), _r(REV, *Y, 1200, "10-K"),
            _r(REV, "2025-01-01", "2025-03-31", 300), _r(REV, "2025-04-01", "2025-06-30", 300),
            _r(REV, "2025-07-01", "2025-09-30", 300),
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    c = Context.build(make_raw(rows))
    q4 = next(p for p in c.cal.quarters if p.key == "Q4 FY25")
    assert c.cal.flow("revenue", q4).value == 300           # 1200 - 900 within the Revenues tag, never 900 - 900
    out = compute_metrics(make_raw(rows))
    assert not all(ch["passed"] for ch in out["checks"] if ch["name"] == "quarters_sum_to_year")


def test_i1_i3_proxy_tags_flagged_and_net_interest_never_used_as_expense():
    rows = [_r(RFC, *Y, 1000, "10-K"),
            {"item": "interest_expense", "tag": "InterestCostsIncurred", "value": 40,
             "period_start": Y[0], "period_end": Y[1]},
            {"item": "net_interest_nonoperating", "tag": "InterestIncomeExpenseNonoperatingNet", "value": 25,
             "period_start": Y[0], "period_end": Y[1]},
            {"item": "da", "tag": "Depreciation", "value": 10, "period_start": Y[0], "period_end": Y[1]},
            {"item": "current_assets", "value": 1, "period_end": Y[1]}]
    c = Context.build(make_raw(rows))
    i = inputs.interest(c, c.cal.ltm)
    assert i.value == 40 and i.status == Status.ESTIMATED and "interest_includes_capitalized_interest" in i.flags
    d = c.cal.flow("da", c.cal.ltm)
    assert d.status == Status.ESTIMATED and "depreciation_excludes_amortization" in d.flags


def test_i2_missing_current_debt_is_unavailable_unless_last_reported_zero():
    rows = [_r(RFC, *Y, 1000, "10-K"),
            {"item": "ltd_noncurrent", "value": 90, "period_end": "2025-12-31"},
            {"item": "ltd_current", "value": 4, "period_end": "2025-12-31"},
            {"item": "ltd_noncurrent", "value": 88, "period_end": "2026-03-31"},
            _r(RFC, "2026-01-01", "2026-03-31", 200),
            {"item": "current_assets", "value": 1, "period_end": "2026-03-31"}]
    c = Context.build(make_raw(rows))
    assert inputs.total_funded_debt(c, c.cal.ltm).status == Status.UNAVAILABLE


def test_i4_company_that_never_tags_debt_has_zero_debt_flagged():
    rows = [_r(RFC, *Y, 1000, "10-K"), {"item": "cash", "value": 50, "period_end": Y[1]},
            {"item": "current_assets", "value": 1, "period_end": Y[1]}]
    c = Context.build(make_raw(rows))
    m = inputs.total_funded_debt(c, c.cal.ltm)
    assert m.value == 0 and "no_debt_reported_treated_as_zero" in m.flags
    assert debt.compute(c)["cash_to_debt"]["FY2025"].status == Status.NOT_MEANINGFUL


def test_i5_debt_current_not_added_to_short_term_borrowings():
    rows = [_r(RFC, *Y, 1000, "10-K"),
            {"item": "ltd_noncurrent", "value": 500, "period_end": Y[1]},
            {"item": "debt_current", "value": 150, "period_end": Y[1]},
            {"item": "short_term_borrowings", "value": 100, "period_end": Y[1]},
            {"item": "current_assets", "value": 1, "period_end": Y[1]}]
    c = Context.build(make_raw(rows))
    assert inputs.total_funded_debt(c, c.cal.ltm).value == 650


def test_i6_bank_without_revenue_or_current_assets_does_not_crash():
    rows = [{"item": "cash", "value": 5, "period_end": "2025-12-31"}]
    out = compute_metrics(make_raw(rows, sic="6021"))
    assert out["metrics"]["revenue"].get("LTM", {"status": "unavailable"})["status"] == "unavailable"


def test_i8_bank_debt_ratios_not_applicable():
    rows = [_r(RFC, *Y, 1000, "10-K"), {"item": "cash", "value": 5, "period_end": Y[1]},
            {"item": "ltd_total", "value": 50, "period_end": Y[1]},
            {"item": "current_assets", "value": 1, "period_end": Y[1]}]
    c = Context.build(make_raw(rows, sic="6021"))
    d = debt.compute(c)
    assert d["cash_to_debt"]["FY2025"].status == Status.NOT_APPLICABLE
    assert d["implied_interest_rate"]["FY2025"].status == Status.NOT_APPLICABLE
