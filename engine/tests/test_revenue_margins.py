import pytest

from memo_metrics.config import Config
from memo_metrics.context import Context
from memo_metrics.metrics import margins, revenue
from memo_metrics.result import Status
from tests.helpers import load, make_raw

_c = {}


def ctx(t):
    if t not in _c:
        _c[t] = Context.build(load(t), Config())
    return _c[t]


def two_years(gp1, gp2, extra=()):
    rows = [{"item": "revenue", "value": 1000, "period_start": "2024-01-01", "period_end": "2024-12-31"},
            {"item": "revenue", "value": 1000, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "gross_profit", "value": gp1, "period_start": "2024-01-01", "period_end": "2024-12-31"},
            {"item": "gross_profit", "value": gp2, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}, *extra]
    return Context.build(make_raw(rows), Config())


def test_bbwi_fy2025_revenue_and_yoy():
    out = revenue.compute(ctx("BBWI"))
    cal = ctx("BBWI").cal
    assert out["revenue"]["FY2025"].value == 7_291_000_000
    prior = cal.flow("revenue", cal.fy("FY2024")).value
    assert out["revenue_yoy"]["FY2025"].value == pytest.approx(7_291_000_000 / prior - 1)


def test_cagr_unavailable_with_two_years():
    out = revenue.compute(two_years(452, 441))
    assert out["revenue_cagr_3y"]["FY2025"].status == Status.UNAVAILABLE


def test_cagr_real_bbwi():
    c = ctx("BBWI").cal
    v = revenue.compute(ctx("BBWI"))["revenue_cagr_3y"]["FY2025"].value
    assert v == pytest.approx((7_291_000_000 / c.flow("revenue", c.fy("FY2022")).value) ** (1 / 3) - 1)


def test_margin_change_in_bp():
    out = margins.compute(two_years(452, 441))
    assert out["gross_margin_change_bp"]["FY2025"].value == pytest.approx(-110.0)
    assert out["gross_margin"]["FY2025"].value == pytest.approx(0.441)


def test_gross_profit_derived_from_cogs():
    rows = [{"item": "revenue", "value": 1000, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "cogs", "value": 600, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    m = margins.compute(Context.build(make_raw(rows), Config()))["gross_margin"]["FY2025"]
    assert m.value == pytest.approx(0.4) and "gross_profit_derived" in m.flags


def test_ltm_yoy_computed_bbwi_when_ltm_on():
    c = Context.build(load("BBWI"), Config(show_ltm=True))
    assert revenue.compute(c)["revenue_yoy"]["LTM"].status == Status.OK


def test_financial_margins_not_applicable():
    rows = [{"item": "revenue", "value": 1000, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    out = margins.compute(Context.build(make_raw(rows, sic="6021"), Config()))
    assert out["gross_margin"]["FY2025"].status == Status.NOT_APPLICABLE
