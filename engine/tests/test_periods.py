import pytest

from memo_metrics.facts import FactStore
from memo_metrics.periods import Calendar, days, kind
from memo_metrics.result import Status
from tests.helpers import make_raw, load


def rev(start, end, v, form="10-Q"):
    return {"item": "revenue", "value": v, "period_start": start, "period_end": end, "form": form}


def cfo(start, end, v, form="10-Q"):
    return {"item": "cfo", "value": v, "period_start": start, "period_end": end, "form": form}


BASE = [
    rev("2025-01-01", "2025-12-31", 1000, "10-K"),
    rev("2025-01-01", "2025-03-31", 200), rev("2025-04-01", "2025-06-30", 250), rev("2025-07-01", "2025-09-30", 250),
    cfo("2025-01-01", "2025-03-31", 50), cfo("2025-01-01", "2025-06-30", 120), cfo("2025-01-01", "2025-09-30", 200),
    cfo("2025-01-01", "2025-12-31", 300, "10-K"),
    rev("2026-01-01", "2026-03-31", 220),
    {"item": "current_assets", "value": 1, "period_end": "2026-03-31"},
]


def cal(rows=BASE):
    return Calendar(FactStore(make_raw(rows)))


def q(c, key):
    return next(p for p in c.quarters if p.key == key)


def test_kind_by_days():
    assert kind("2025-01-01", "2025-12-31") == "annual" and kind("2025-01-01", "2025-03-31") == "quarter"
    assert kind("2025-01-01", "2025-06-30") == "ytd6" and kind("2025-01-01", "2025-09-30") == "ytd9"
    assert days("2025-01-01", "2025-01-31") == 30


def test_q4_derived_income():
    c = cal()
    m = c.flow("revenue", q(c, "Q4 FY25"))
    assert m.value == 300 and "q4_derived" in m.flags and m.status == Status.OK


def test_cash_flow_quarters_from_ytd():
    c = cal()
    assert [c.flow("cfo", q(c, f"Q{i} FY25")).value for i in (1, 2, 3, 4)] == [50, 70, 80, 100]


def test_ltm_sum_matches_cross_check():
    c = cal()
    m = c.flow("revenue", c.ltm)
    assert c.ltm.end == "2026-03-31" and m.value == 250 + 250 + 300 + 220 and "review" not in m.flags


def test_missing_q2_is_unavailable_not_estimated():   # Review Focus 3
    c = cal([r for r in BASE if not (r["item"] == "revenue" and r["period_end"] == "2025-06-30")])
    m = c.flow("revenue", q(c, "Q2 FY25"))
    assert m.status == Status.UNAVAILABLE and m.value is None and "Q2" in m.reason


def test_ltm_equals_fy_when_latest_filing_is_10k():   # Review Focus 1
    c = Calendar(FactStore(load("AAPL")))
    assert c.ltm.end == c.fiscal_years[-1].end == "2026-09-26"
    assert c.flow("revenue", c.ltm).value == c.flow("revenue", c.fiscal_years[-1]).value


@pytest.mark.parametrize("t,key,end", [("BBWI", "FY2025", "2026-01-31"), ("YETI", "FY2025", "2026-01-03"),
                                       ("AAPL", "FY2026", "2026-09-26")])
def test_fiscal_labels_real(t, key, end):
    fy = Calendar(FactStore(load(t))).fiscal_years[-1]
    assert (fy.key, fy.end) == (key, end)


def test_real_quarters_sum_to_year():
    c = Calendar(FactStore(load("BBWI")))
    fy = next(p for p in c.fiscal_years if p.key == "FY2024")
    qs = [p for p in c.quarters if p.fy_key == "FY2024"]
    assert len(qs) == 4
    assert sum(c.flow("revenue", p).value for p in qs) == c.flow("revenue", fy).value


def test_prior_year_same_quarter():
    c = Calendar(FactStore(load("BBWI")))
    p = c.prior_year(q(c, "Q2 FY26"))
    assert p.key == "Q2 FY25"


def test_bbwi_labels_unique_and_anchored_on_latest_10k():
    keys = [(p.key, p.end) for p in Calendar(FactStore(load("BBWI"))).fiscal_years]
    assert len({k for k, _ in keys}) == len(keys)
    assert ("FY2019", "2020-02-01") in keys and ("FY2018", "2019-02-02") in keys


def test_yeti_q1_with_one_day_overlapping_start():
    c = Calendar(FactStore(load("YETI")))
    assert c.flow("revenue", q(c, "Q1 FY26")).value == 380_414_000
    assert c.flow("revenue", c.ltm).status == Status.OK


def test_ltm_flags_do_not_carry_quarter_flags():
    m = Calendar(FactStore(load("BBWI"))).flow("revenue", Calendar(FactStore(load("BBWI"))).ltm)
    assert "q4_derived" not in m.flags
