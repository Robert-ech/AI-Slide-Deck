from memo_metrics.facts import FactStore
from tests.helpers import make_raw, load


def test_latest_filed_wins_and_restatement_logged():
    s = FactStore(make_raw([
        {"item": "revenue", "value": 100, "period_start": "2024-02-04", "period_end": "2025-02-01", "filed": "2025-03-14"},
        {"item": "revenue", "value": 105, "period_start": "2024-02-04", "period_end": "2025-02-01", "filed": "2026-03-12"}]))
    assert s.get("revenue", "2024-02-04", "2025-02-01").value == 105
    assert s.restatements[0]["original"] == 100 and s.restatements[0]["restated"] == 105


def test_tag_preference_net_income_over_profit_loss():
    rows = [{"item": "net_income", "tag": "ProfitLoss", "value": 9, "period_start": "a", "period_end": "b"},
            {"item": "net_income", "tag": "NetIncomeLoss", "value": 8, "period_start": "a", "period_end": "b"}]
    assert FactStore(make_raw(rows)).get("net_income", "a", "b").value == 8


def test_tag_switch_keeps_both_periods():   # Review Focus 2
    rows = [{"item": "revenue", "tag": "SalesRevenueNet", "value": 1, "period_start": "2018-01-01", "period_end": "2018-12-31"},
            {"item": "revenue", "tag": "Revenues", "value": 2, "period_start": "2019-01-01", "period_end": "2019-12-31"}]
    s = FactStore(make_raw(rows))
    assert s.get("revenue", "2018-01-01", "2018-12-31").value == 1
    assert s.get("revenue", "2019-01-01", "2019-12-31").value == 2


def test_balance_item_has_no_start():
    s = FactStore(make_raw([{"item": "cash", "value": 7, "period_end": "2025-12-31"}]))
    assert s.get("cash", None, "2025-12-31").value == 7
    assert s.periods("cash") == [(None, "2025-12-31")]


def test_ever_reported():
    s = FactStore(make_raw([{"item": "cash", "value": 7, "period_end": "2025-12-31"}]))
    assert s.ever_reported("dividends") is False and s.ever_reported("cash") is True


def test_wrong_unit_ignored():
    s = FactStore(make_raw([{"item": "revenue", "value": 5, "unit": "EUR", "period_start": "a", "period_end": "b"}]))
    assert s.get("revenue", "a", "b") is None


def test_real_bbwi_restatements_logged():
    assert len(FactStore(load("BBWI")).restatements) > 0
