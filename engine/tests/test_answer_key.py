"""Accuracy evidence: filed figures that a person checked against the 10-K PDF.
A company is tested only once 'verified_by' is filled in."""
import json
from pathlib import Path

import pytest

from memo_metrics.engine import compute_metrics
from tests.helpers import load

KEY = json.loads((Path(__file__).parent / "answer_key.json").read_text())


def _get(out, item):
    node = out["metrics"][item["metric"]][item["period"]]
    for part in item["field"].split("."):
        node = node[part]
    return node


@pytest.mark.parametrize("ticker", sorted(KEY))
def test_answer_key(ticker):
    entry = KEY[ticker]
    if not entry["verified_by"]:
        pytest.skip(f"{ticker}: not yet hand-verified against the 10-K")
    out = compute_metrics(load(ticker))
    for item in entry["items"]:
        assert abs(_get(out, item) - item["expected"]) < 0.5, item


def test_answer_key_has_six_items_each():
    assert all(len(v["items"]) == 6 for v in KEY.values())
