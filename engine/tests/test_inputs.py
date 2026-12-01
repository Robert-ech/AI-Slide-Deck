from memo_metrics import inputs
from memo_metrics.config import Config
from memo_metrics.context import Context
from memo_metrics.result import Status
from tests.helpers import load, make_raw

_cache = {}


def ctx(t):
    if t not in _cache:
        _cache[t] = Context.build(load(t), Config())
    return _cache[t]


def fy(t, key):
    return ctx(t).cal.fy(key)


def _ltm_ctx(t):
    return Context.build(load(t), Config(show_ltm=True, fy_columns=2))


def test_columns_are_two_fys_plus_ltm_bbwi_when_ltm_on():
    assert [p.key for p in _ltm_ctx("BBWI").columns] == ["FY2024", "FY2025", "LTM"]


def test_columns_skip_fy_mirrored_by_ltm_aapl_when_ltm_on():
    assert [p.key for p in _ltm_ctx("AAPL").columns] == ["FY2024", "FY2025", "LTM"]


def test_debt_no_double_count_bbwi():
    assert inputs.total_funded_debt(ctx("BBWI"), fy("BBWI", "FY2025")).value == 3_892_000_000


def test_debt_adds_commercial_paper_aapl():
    m = inputs.total_funded_debt(ctx("AAPL"), fy("AAPL", "FY2026"))
    assert m.value == 78_114_000_000 + 1_997_000_000


def test_ebitda_bbwi_fy2025():
    m = inputs.ebitda(ctx("BBWI"), fy("BBWI", "FY2025"))
    assert m.value == 1_126_000_000 + 254_000_000
    assert m.status == Status.ESTIMATED and "depreciation_excludes_amortization" in m.flags


def test_interest_fallback_yeti():
    m = inputs.interest(ctx("YETI"), fy("YETI", "FY2025"))
    assert m.value == 4_748_000 and m.status == Status.ESTIMATED and "interest_paid_fallback" in m.flags


def test_interest_unavailable_aapl_fy2026():
    m = inputs.interest(ctx("AAPL"), fy("AAPL", "FY2026"))
    assert m.status == Status.UNAVAILABLE and "interest" in m.reason


def test_yeti_dividends_reported_once_then_missing_is_unavailable():
    # YETI tagged a dividend in FY2021 only; spec 5.2: reported elsewhere but missing now -> unavailable
    m = inputs.distributions(ctx("YETI"), fy("YETI", "FY2025"))
    assert m.status == Status.UNAVAILABLE and "dividends" in m.reason


def test_never_reported_dividends_zero_flagged():
    rows = [{"item": "revenue", "value": 10, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "buybacks", "value": 3, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    c = Context.build(make_raw(rows), Config())
    m = inputs.distributions(c, c.cal.fiscal_years[-1])
    assert m.value == 3 and "not_reported_treated_as_zero" in m.flags


def test_ebitda_missing_da_unavailable():
    rows = [{"item": "revenue", "value": 10, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "operating_income", "value": 3, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    c = Context.build(make_raw(rows), Config())
    m = inputs.ebitda(c, c.cal.fiscal_years[-1])
    assert m.status == Status.UNAVAILABLE and m.value is None and "da" in m.reason


def test_financial_kind_from_sic():
    assert Context.build(make_raw([{"item": "revenue", "value": 1, "period_start": "2025-01-01",
                                    "period_end": "2025-12-31"}], sic="6021"), Config()).kind == "financial"
