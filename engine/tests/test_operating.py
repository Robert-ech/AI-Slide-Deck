import pytest

from memo_metrics.config import Config
from memo_metrics.context import Context
from memo_metrics.metrics import cash_flow, liquidity, market, working_capital
from memo_metrics.result import Status
from tests.helpers import load, make_raw

Y = ("2025-01-01", "2025-12-31")


def test_bbwi_current_ratio_fy2025():
    c = Context.build(load("BBWI"))
    ca, cl = c.cal.balance("current_assets", "2026-01-31").value, c.cal.balance("current_liabilities", "2026-01-31").value
    assert liquidity.compute(c)["current_ratio"]["FY2025"].value == pytest.approx(ca / cl)


def test_quick_ratio_subtracts_inventory():
    rows = [{"item": "revenue", "value": 1, "period_start": Y[0], "period_end": Y[1]},
            {"item": "current_assets", "value": 100, "period_end": Y[1]},
            {"item": "current_liabilities", "value": 50, "period_end": Y[1]},
            {"item": "inventory", "value": 40, "period_end": Y[1]}]
    assert liquidity.compute(Context.build(make_raw(rows)))["quick_ratio"]["FY2025"].value == pytest.approx(1.2)


def test_quarterly_dio_uses_actual_days():
    rows = [{"item": "revenue", "value": 400, "period_start": Y[0], "period_end": Y[1], "form": "10-K"},
            {"item": "revenue", "value": 100, "period_start": "2025-01-01", "period_end": "2025-03-31"},
            {"item": "cogs", "value": 90, "period_start": "2025-01-01", "period_end": "2025-03-31"},
            {"item": "inventory", "value": 30, "period_end": "2025-03-31"},
            {"item": "current_assets", "value": 1, "period_end": Y[1]}]
    m = working_capital.compute(Context.build(make_raw(rows), Config(quarterly_working_capital=True)))["dio"]["Q1 FY25"]
    assert m.value == pytest.approx(30 / 90 * 90)   # 1 Jan - 31 Mar = 90 days


def test_annual_dio_uses_365_days_bbwi():
    c = Context.build(load("BBWI"))
    inv = c.cal.balance("inventory", "2026-01-31").value
    cogs = c.cal.flow("cogs", c.cal.fy("FY2025")).value
    assert working_capital.compute(c)["dio"]["FY2025"].value == pytest.approx(inv / cogs * 365)


def test_negative_fcf():
    rows = [{"item": "revenue", "value": 1, "period_start": Y[0], "period_end": Y[1]},
            {"item": "cfo", "value": 10, "period_start": Y[0], "period_end": Y[1]},
            {"item": "capex", "value": 50, "period_start": Y[0], "period_end": Y[1]},
            {"item": "dividends", "value": 5, "period_start": Y[0], "period_end": Y[1]},
            {"item": "current_assets", "value": 1, "period_end": Y[1]}]
    out = cash_flow.compute(Context.build(make_raw(rows)))
    assert out["fcf"]["FY2025"].value == -40


@pytest.mark.parametrize("t", ["AAPL", "BBWI", "YETI"])
def test_market_unavailable_without_price(t):
    raw = load(t)
    raw.pop("market", None)
    c = Context.build(raw)
    out = market.compute(c)
    k = c.headline.key
    assert all(out[n][k].status == Status.UNAVAILABLE for n in ("market_cap", "enterprise_value", "ev_to_ebitda"))
    assert "price" in out["market_cap"][k].reason


def test_market_with_price_bbwi():
    raw = load("BBWI")
    raw["market"] = {"price": 30.0, "as_of": "2026-11-09", "source": "test"}
    c = Context.build(raw)
    shares = max(c.store.periods("shares_outstanding"), key=lambda p: p[1])
    sh = c.store.get("shares_outstanding", *shares).value
    assert market.compute(c)["market_cap"][c.headline.key].value == pytest.approx(30.0 * sh)
