import pytest

from memo_metrics.config import Config
from memo_metrics.context import Context
from memo_metrics.metrics import debt, fccr, leverage
from memo_metrics.result import Status
from tests.helpers import load, make_raw

_c = {}


def ctx(t):
    if t not in _c:
        _c[t] = Context.build(load(t), Config())
    return _c[t]


M = 1_000_000


def test_bbwi_gross_leverage_fy2025():
    m = leverage.compute(ctx("BBWI"))["gross_leverage"]["FY2025"]
    assert m.value == pytest.approx(3_892 / 1_380)
    # BBWI tags D&A only as "Depreciation" -> EBITDA is a flagged stand-in
    assert m.status == Status.ESTIMATED and "depreciation_excludes_amortization" in m.flags


def test_bbwi_net_leverage_fy2025():
    assert leverage.compute(ctx("BBWI"))["net_leverage"]["FY2025"].value == pytest.approx((3_892 - 953) / 1_380)


def test_fccr_always_estimated_bbwi():
    m = fccr.compute(ctx("BBWI"))["fccr"]["FY2025"]
    assert m.status == Status.ESTIMATED and "capex_as_maintenance_capex_proxy" in m.flags
    assert m.value == pytest.approx((1_380 - 237) / (276 + 284))


def test_fccr_unavailable_aapl_ltm():
    assert fccr.compute(ctx("AAPL"))["fccr"]["FY2026"].status == Status.UNAVAILABLE


def test_fccr_reference_is_screening_only():
    m = fccr.compute(ctx("BBWI"))["fccr_reference"]["FY2025"]
    assert m.value == 1.20 and "screening_only" in m.flags


def test_maturity_buckets_labelled_by_fy_bbwi():
    mats = debt.compute(ctx("BBWI"))["maturities"]
    assert list(mats)[0] == "FY2026" and mats["FY2026"].value == 284 * M
    assert list(mats)[-1] == "After FY2030"


def test_peak_window_share_bbwi():
    m = debt.compute(ctx("BBWI"))["peak_2y_window_share"]["FY2025"]
    assert m.value == pytest.approx((482 + 844) / 3_892)   # FY2029-FY2030 buckets


def test_implied_rate_flagged_bbwi():
    m = debt.compute(ctx("BBWI"))["implied_interest_rate"]["FY2025"]
    assert m.status == Status.OK and "not_contractual_coupon" in m.flags and 0 < m.value < 0.2


def _zero_debt_ctx():
    y = ("2025-01-01", "2025-12-31")
    rows = [{"item": "revenue", "value": 1000, "period_start": y[0], "period_end": y[1]},
            {"item": "operating_income", "value": 100, "period_start": y[0], "period_end": y[1]},
            {"item": "da", "value": 20, "period_start": y[0], "period_end": y[1]},
            {"item": "capex", "value": 30, "period_start": y[0], "period_end": y[1]},
            {"item": "interest_expense", "value": 0, "period_start": y[0], "period_end": y[1]},
            {"item": "ltd_total", "value": 0, "period_end": y[1]},
            {"item": "cash", "value": 50, "period_end": y[1]},
            {"item": "current_assets", "value": 60, "period_end": y[1]}]
    return Context.build(make_raw(rows), Config())


def test_zero_debt_company():   # Review Focus 4
    c = _zero_debt_ctx()
    lev = leverage.compute(c)["gross_leverage"]["FY2025"]
    assert lev.value == 0.0 and lev.status == Status.OK
    assert fccr.compute(c)["fccr"]["FY2025"].status == Status.NOT_MEANINGFUL
    d = debt.compute(c)
    assert d["cash_to_debt"]["FY2025"].status == Status.NOT_MEANINGFUL
    assert d["implied_interest_rate"]["FY2025"].status in (Status.NOT_MEANINGFUL, Status.UNAVAILABLE)


def test_financial_leverage_not_applicable():
    rows = [{"item": "revenue", "value": 1, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    c = Context.build(make_raw(rows, sic="6021"), Config())
    assert leverage.compute(c)["gross_leverage"]["FY2025"].status == Status.NOT_APPLICABLE
    assert fccr.compute(c)["fccr"]["FY2025"].status == Status.NOT_APPLICABLE
