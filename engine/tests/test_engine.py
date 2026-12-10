import json
import subprocess
import sys

import pytest

from memo_metrics.engine import compute_metrics
from tests.helpers import load, make_raw


@pytest.mark.parametrize("t", ["AAPL", "BBWI", "YETI", "COST"])
def test_real_company_runs_and_checks_pass(t):
    out = compute_metrics(load(t))
    assert out["company"]["ticker"] == t and json.dumps(out)
    assert all(c["passed"] for c in out["checks"]), [c for c in out["checks"] if not c["passed"]]
    assert len(out["series"]["annual_revenue"]) >= 3
    ids = {s["id"] for s in out["sources"]}
    for m in out["metrics"].values():
        for p in m.values():
            assert all(s in ids for s in p["sources"])


def test_output_shape_bbwi():
    out = compute_metrics(load("BBWI"))
    assert out["periods"]["columns"] == ["FY2023", "FY2024", "FY2025"]
    assert out["periods"]["labels"]["FY2025"] == "FY2025 (ended 31 Jan 2026)"
    assert out["metrics"]["gross_leverage"]["FY2025"]["status"] == "estimated"   # D&A tagged as Depreciation
    assert out["series"]["maturities"][0] == {"label": "FY2026", "value": 284_000_000, "status": "ok"}
    lev = out["series"]["leverage_by_year"]
    assert [p["label"] for p in lev] == ["FY2022", "FY2023", "FY2024", "FY2025"]
    assert out["sources"][0]["url"].startswith("https://www.sec.gov/")
    assert out["restatements"] and out["config_used"]["fccr_reference"] == 1.2


def test_financial_company_not_applicable():   # Review Focus 5
    rows = [{"item": "revenue", "value": 100, "period_start": "2025-01-01", "period_end": "2025-12-31"},
            {"item": "current_assets", "value": 1, "period_end": "2025-12-31"}]
    out = compute_metrics(make_raw(rows, sic="6021"))
    assert out["company"]["kind"] == "financial"
    assert out["metrics"]["gross_leverage"]["FY2025"]["status"] == "not_applicable"
    assert out["metrics"]["revenue"]["FY2025"]["status"] == "ok"


def test_cli_writes_file(tmp_path):
    dst = tmp_path / "BBWI.metrics.json"
    subprocess.run([sys.executable, "-m", "memo_metrics.engine", "tests/fixtures/BBWI.json", str(dst)], check=True)
    assert json.loads(dst.read_text())["company"]["ticker"] == "BBWI"
