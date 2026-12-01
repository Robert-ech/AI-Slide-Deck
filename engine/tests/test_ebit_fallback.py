"""Operating income missing (Nike reports EBIT): EBIT = pre-tax income - net interest income, flagged as a stand-in."""
import json

import pytest

from memo_metrics.engine import compute_metrics
from tests.helpers import load

_O = {}


def out(t):
    if t not in _O:
        _O[t] = compute_metrics(load(t))
    return _O[t]


def test_nike_ebitda_from_ebit_matches_10k():
    m = out("NKE")["metrics"]["ebitda"]["FY2024"]
    assert m["value"] == (6_700 - 161 + 796) * 1_000_000          # Nike FY2024 EBIT $6,539m + D&A $796m
    assert m["status"] == "estimated" and "ebit_used_for_operating_income" in m["flags"]


def test_nike_operating_margin_uses_ebit():
    m = out("NKE")["metrics"]["operating_margin"]["FY2025"]
    assert m["value"] == pytest.approx((3_885 - 107) / 46_309)


def test_net_interest_income_never_used_as_interest_expense():
    m = out("NKE")["metrics"]["fccr"]["FY2025"]
    assert m["inputs"]["interest"] != 107_000_000
    assert "interest_paid_fallback" in m["flags"] or m["status"] == "unavailable"


def test_finished_goods_inventory_flagged_stand_in():
    m = out("NKE")["metrics"]["dio"]["FY2026"]
    assert m["value"] is not None and m["status"] == "estimated" and "inventory_finished_goods_only" in m["flags"]


def test_companies_with_operating_income_unchanged():
    m = out("COST")["metrics"]["ebitda"]["FY2025"]
    assert m["status"] == "ok" and "ebit_used_for_operating_income" not in m["flags"]
