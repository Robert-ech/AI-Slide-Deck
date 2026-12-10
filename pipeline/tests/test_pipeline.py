"""Offline tests for pipeline/run.py and pipeline/batch_test.py (no SEC, news or LLM calls).

    python3 -m pytest -q pipeline/tests            (from the repo root)

Raw SEC fixtures: set PIPELINE_RAW_DIR to a folder with <TICKER>.json files
(default: engine/data, then /home/claude/cmp/daksh/data). Tests that need them skip if missing.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

PIPE = Path(__file__).resolve().parent.parent
REPO = PIPE.parent
sys.path.insert(0, str(PIPE))
import batch_test  # noqa: E402
import run  # noqa: E402

SIX = ["AAPL", "BBWI", "COST", "NKE", "TSLA", "YETI"]


def _raw_dir() -> Path | None:
    for d in (os.getenv("PIPELINE_RAW_DIR"), REPO / "engine" / "data", "/home/claude/cmp/daksh/data"):
        if d and (Path(d) / "BBWI.json").is_file():
            return Path(d)
    return None


RAW = _raw_dir()
needs_raw = pytest.mark.skipif(RAW is None, reason="no raw SEC JSON fixtures (set PIPELINE_RAW_DIR)")
OFFLINE = ["--skip-context", "--skip-reputation", "--skip-logo", "--skip-debt-review"]


@pytest.fixture(autouse=True)
def _no_network_logo(monkeypatch):
    """Tests never download a real logo; the logo step's own tests pass a stand-in downloader."""
    def offline(url, timeout):
        raise OSError("network disabled in tests")
    monkeypatch.setattr(run, "_http_get", offline)


@pytest.fixture(autouse=True)
def _no_llm_debt_review(monkeypatch, tmp_path_factory):
    """Tests never call the LLM: the debt review step gets a stand-in that names nothing."""
    stub = tmp_path_factory.mktemp("stub") / "debt_review_stub.py"
    stub.write_text("import json, sys\nout = sys.argv[sys.argv.index('--out') + 1]\n"
                    "open(out, 'w').write(json.dumps({'skipped': 'tests'}))\nprint('skipped')\n")
    monkeypatch.setitem(run.SCRIPTS, "debt_review", stub)


def _main(*args) -> int:
    return run.main([str(a) for a in args])


def _leftovers(bundles: Path) -> list[str]:
    return [p.name for p in bundles.iterdir() if ".tmp." in p.name or ".old." in p.name]


# (a) full offline run ------------------------------------------------------------------------------
@needs_raw
def test_full_run_with_raw(tmp_path):
    rc = _main("BBWI", "--raw", RAW / "BBWI.json", *OFFLINE, "--bundles-dir", tmp_path, "--timeout", 120)
    assert rc == 0
    b = tmp_path / "BBWI"
    for f in ("raw.json", "metrics.json", "manifest.json", "report.html"):
        assert (b / f).is_file(), f
    m = json.loads((b / "manifest.json").read_text())
    assert m["ticker"] == "BBWI" and m["ok"] is True
    assert m["created_at"].endswith("+00:00")
    assert set(m["steps"]) == {"pull", "engine", "report"}
    for name, s in m["steps"].items():
        assert s["ok"] is True and s["error"] is None and isinstance(s["seconds"], float), name
    metrics = json.loads((b / "metrics.json").read_text())
    assert metrics["company"]["ticker"] == "BBWI"
    assert {"periods", "metrics", "series", "checks"} <= set(metrics)
    assert json.loads((b / "raw.json").read_text()) == json.loads((RAW / "BBWI.json").read_text())
    assert _leftovers(tmp_path) == []


# (b) required step fails ----------------------------------------------------------------------------
@needs_raw
def test_required_failure_keeps_previous_bundle(tmp_path):
    bundles = tmp_path / "bundles"
    assert _main("BBWI", "--raw", RAW / "BBWI.json", *OFFLINE, "--bundles-dir", bundles) == 0
    before = (bundles / "BBWI" / "manifest.json").read_text()

    bad = tmp_path / "corrupt.json"
    bad.write_text('{"company": {"ticker": "BBWI"')            # truncated JSON
    assert _main("BBWI", "--raw", bad, *OFFLINE, "--bundles-dir", bundles) == 1
    assert (bundles / "BBWI" / "manifest.json").read_text() == before   # previous bundle untouched
    failed = json.loads((bundles / "BBWI.failed.json").read_text())
    assert failed["ok"] is False and failed["steps"]["pull"]["ok"] is False
    assert "engine" not in failed["steps"]
    assert _leftovers(bundles) == []

    # a later success clears the failure record
    assert _main("BBWI", "--raw", RAW / "BBWI.json", *OFFLINE, "--bundles-dir", bundles) == 0
    assert not (bundles / "BBWI.failed.json").exists()


def test_required_failure_without_previous_bundle(tmp_path):
    bad = tmp_path / "corrupt.json"
    bad.write_text("not json")
    assert _main("ZZZZ", "--raw", bad, *OFFLINE, "--bundles-dir", tmp_path / "b") == 1
    assert not (tmp_path / "b" / "ZZZZ").exists()
    assert (tmp_path / "b" / "ZZZZ.failed.json").is_file()


def test_engine_failure_is_required(tmp_path):
    raw = tmp_path / "raw.json"                                 # passes the raw check, gives the engine nothing
    raw.write_text('{"company": {"ticker": "ZZZZ"}, "line_items": [{"item": "revenue"}]}')
    assert _main("ZZZZ", "--raw", raw, *OFFLINE, "--bundles-dir", tmp_path / "b") == 1
    failed = json.loads((tmp_path / "b" / "ZZZZ.failed.json").read_text())
    assert failed["steps"]["pull"]["ok"] is True
    assert failed["steps"]["engine"]["ok"] is False and failed["steps"]["engine"]["error"]
    assert "report" not in failed["steps"]
    assert not (tmp_path / "b" / "ZZZZ").exists()


def test_raw_that_is_not_a_pull_is_rejected(tmp_path):
    raw = tmp_path / "raw.json"
    raw.write_text('{"unexpected": true}')
    assert _main("ZZZZ", "--raw", raw, *OFFLINE, "--bundles-dir", tmp_path / "b") == 1
    failed = json.loads((tmp_path / "b" / "ZZZZ.failed.json").read_text())
    assert "no 'company' block" in failed["steps"]["pull"]["error"]


@needs_raw
def test_raw_for_another_ticker_is_rejected(tmp_path):
    assert _main("YETI", "--raw", RAW / "BBWI.json", *OFFLINE, "--bundles-dir", tmp_path) == 1
    failed = json.loads((tmp_path / "YETI.failed.json").read_text())
    assert "is for BBWI, not YETI" in failed["steps"]["pull"]["error"]


@needs_raw
def test_batch_continues_after_a_failed_ticker(tmp_path):
    raws = tmp_path / "raw"
    raws.mkdir()
    (raws / "BBWI.json").write_bytes((RAW / "BBWI.json").read_bytes())
    (raws / "ZZZZ.json").write_text("{")
    rc = _main("ZZZZ", "BBWI", "--raw", raws, *OFFLINE, "--bundles-dir", tmp_path / "b")
    assert rc == 1
    assert (tmp_path / "b" / "BBWI" / "metrics.json").is_file()


# (c) optional step fails, bundle still written --------------------------------------------------------
def _script(path: Path, body: str) -> Path:
    path.write_text(body)
    return path


@needs_raw
def test_optional_failures_recorded_bundle_written(tmp_path, monkeypatch):
    fail = _script(tmp_path / "fail.py", "import sys\nprint('no network here')\nsys.exit('context: EDGAR unreachable')\n")
    # reputation stand-in behaves like Dom's script: writes ./data/<T>_reputation.json in its cwd
    rep = _script(tmp_path / "rep.py", (
        "import json, sys, pathlib\n"
        "t = sys.argv[1]\n"
        "pathlib.Path('data').mkdir(exist_ok=True)\n"
        "pathlib.Path('data', t + '_reputation.json').write_text(json.dumps({'reputation_flag': {'value': 'low'},"
        " 'headlines': [], 'reputation_summary': {'text': 'x'}}))\n"
        "print('Wrote data/' + t + '_reputation.json')\n"))
    monkeypatch.setitem(run.SCRIPTS, "context", fail)
    monkeypatch.setitem(run.SCRIPTS, "reputation", rep)
    monkeypatch.setitem(run.SCRIPTS, "source_check", fail)

    rc = _main("BBWI", "--raw", RAW / "BBWI.json", "--cross-check", "--bundles-dir", tmp_path / "b")
    assert rc == 0                                              # optional failures do not fail the run
    b = tmp_path / "b" / "BBWI"
    m = json.loads((b / "manifest.json").read_text())
    assert m["ok"] is True
    assert m["steps"]["context"]["ok"] is False
    assert "EDGAR unreachable" in m["steps"]["context"]["error"]
    assert "no network here" in m["steps"]["context"]["output"]
    assert m["steps"]["reputation"]["ok"] is True
    assert m["steps"]["source_check"]["ok"] is False and m["steps"]["cross_check"]["ok"] is False
    assert not (b / "context.json").exists() and not (b / "cross_check.json").exists()
    assert json.loads((b / "reputation.json").read_text())["reputation_flag"]["value"] == "low"
    assert sorted(p.name for p in b.iterdir()) == ["debt_review.json", "manifest.json", "metrics.json", "raw.json",
                                                   "report.html", "reputation.json"]   # scratch dir removed


@needs_raw
def test_optional_step_timeout_and_bad_json(tmp_path, monkeypatch):
    slow = _script(tmp_path / "slow.py", "import time\ntime.sleep(30)\n")
    badjson = _script(tmp_path / "bad.py", "import sys\nopen(sys.argv[sys.argv.index('--out') + 1], 'w').write('{')\n")
    monkeypatch.setitem(run.SCRIPTS, "context", badjson)
    monkeypatch.setitem(run.SCRIPTS, "reputation", slow)
    monkeypatch.setattr(run, "REPUTATION_RETRY_WAIT", 0)
    rc = _main("BBWI", "--raw", RAW / "BBWI.json", "--bundles-dir", tmp_path / "b", "--timeout", 2)
    assert rc == 0
    m = json.loads((tmp_path / "b" / "BBWI" / "manifest.json").read_text())
    assert "not valid JSON" in m["steps"]["context"]["error"]
    assert m["steps"]["reputation"]["error"] == "timed out after 2s"
    assert not (tmp_path / "b" / "BBWI" / "context.json").exists()


def test_secrets_redacted_from_output(tmp_path, monkeypatch):
    leak = _script(tmp_path / "leak.py", "import os, sys\nprint('key=' + os.environ['LLM_API_KEY'])\nsys.exit(1)\n")
    env = {**os.environ, "LLM_API_KEY": "super-secret-value-123"}
    res = run.run_cmd([sys.executable, str(leak)], tmp_path, env, 30)
    assert res["ok"] is False and "super-secret-value-123" not in res["output"] + res["error"]
    assert "***" in res["output"]


def test_invalid_ticker_rejected():
    with pytest.raises(SystemExit):
        run.parse_args(["../etc"])


# (d) env loader -----------------------------------------------------------------------------------------
def test_env_loader(tmp_path):
    (tmp_path / ".env").write_text(
        "# comment\nSEC_USER_AGENT=\"From Env agent@example.com\"\nLLM_MODEL='m-env'\nFMP_API_KEY=abc # trailing\n"
        "export EXPORTED=1\nBROKEN LINE\n\nSHARED=env\n")
    (tmp_path / ".env.local").write_text("SHARED=local\nLOCAL_ONLY=yes\n")
    env = run.load_env(tmp_path, base={"LLM_MODEL": "from-real-env", "PATH": "/bin"})
    assert env["SEC_USER_AGENT"] == "From Env agent@example.com"   # quotes stripped
    assert env["LLM_MODEL"] == "from-real-env"                     # real environment wins
    assert env["SHARED"] == "local"                                # .env.local beats .env
    assert env["LOCAL_ONLY"] == "yes" and env["EXPORTED"] == "1"
    assert env["FMP_API_KEY"] == "abc"
    assert env["PATH"] == "/bin" and "BROKEN LINE" not in env


def test_env_loader_missing_files(tmp_path):
    assert run.load_env(tmp_path, base={"A": "1"}) == {"A": "1"}


# (e) cross-check ------------------------------------------------------------------------------------------
def test_cross_check_comparison():
    metrics = {
        "periods": {"headline": "FY2025", "columns": ["FY2024", "FY2025"],
                    "labels": {"FY2024": "FY2024 (ended 1 Feb 2025)", "FY2025": "FY2025 (ended 31 Jan 2026)"}},
        "series": {"annual_revenue": [{"label": "FY2025", "period_end": "2026-01-31", "value": 100}]},
        "metrics": {
            "revenue": {"FY2024": {"value": 90}, "FY2025": {"value": 100}},
            "ebitda": {"FY2025": {"value": 20}},
            "total_funded_debt": {"FY2025": {"value": None, "status": "unavailable"}},
            "cash": {"FY2025": {"value": 5}},
        },
    }
    sc = {"metrics": [
        {"name": "revenue", "values": [{"period_end": "2025-02-01", "basis": "fy", "value": 90.5},
                                       {"period_end": "2026-01-31", "basis": "fy", "value": 100},
                                       {"period_end": "2026-10-31", "basis": "ttm", "value": 120}]},
        {"name": "ebitda", "values": [{"period_end": "2026-01-31", "basis": "fy", "value": 25}]},
        {"name": "total_debt", "values": [{"period_end": "2026-01-31", "basis": "fy", "value": 50}]},
        {"name": "cash", "values": [{"period_end": "2026-01-31", "basis": "latest", "value": 5}]},
    ]}
    out = run.cross_check(metrics, sc)
    assert out["tolerance"] == 0.02
    rows = {(r["metric"], r["period_end"]): r for r in out["rows"]}
    assert rows[("revenue", "2025-02-01")]["flag"] == "ok"          # period end from the label fallback
    assert rows[("revenue", "2026-01-31")]["diff_pct"] == 0
    assert rows[("ebitda", "2026-01-31")]["flag"] == "diff" and rows[("ebitda", "2026-01-31")]["diff_pct"] == -0.2
    assert rows[("total_funded_debt", "2026-01-31")]["flag"] == "missing_engine"
    assert not any(r["metric"] == "cash" for r in out["rows"])      # basis 'latest' is not compared
    assert len(out["rows"]) == 4 and out["flagged"] == 2
    assert run.cross_check(metrics, sc["metrics"])["rows"] == out["rows"]   # bare list accepted too


# batch summary over the six fixtures ------------------------------------------------------------------------
@pytest.mark.skipif(RAW is None or not all((RAW / f"{t}.json").is_file() for t in SIX), reason="fixtures missing")
def test_batch_summary_six(tmp_path, capsys):
    assert _main(*SIX, "--raw", RAW, *OFFLINE, "--bundles-dir", tmp_path) == 0
    rows = batch_test.summarize(tmp_path, SIX + ["NOPE"])
    md, csv_path = batch_test.write_summary(rows, tmp_path)
    assert md.is_file() and csv_path.is_file()
    by = {r["ticker"]: r for r in rows}
    assert by["NOPE"]["bundle"] == "missing"
    for t in SIX:
        r = by[t]
        assert r["bundle"] == "ok" and r["headline"].startswith("FY") and r["revenue"], t
        assert "/" in r["checks"]
    with capsys.disabled():
        print("\n" + batch_test.to_markdown(rows))


# ---- review fixes

def test_secret_masked_even_when_cut_by_tail(monkeypatch):
    key = "sk-" + "A" * 40
    env = {"LLM_API_KEY": key}
    noisy = ("x" * (run.OUTPUT_TAIL - 10)) + key
    res = run.run_cmd([sys.executable, "-c", f"print({noisy!r})"], Path.cwd(), {**os.environ, **env}, 30)
    assert key[-10:] not in res["output"]
    assert "***" in res["output"]


@pytest.mark.skipif(RAW is None, reason="no raw SEC fixtures")
def test_sigterm_cleans_temp_folder(tmp_path):
    import signal as _signal
    import subprocess as _sp
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(60)\n")
    code = (
        "import sys; sys.path.insert(0, %r); import run\n"
        "run.SCRIPTS['context'] = %r\n"
        "sys.exit(run.main(['BBWI', '--raw', %r, '--skip-reputation', '--bundles-dir', %r, '--quiet']))\n"
    ) % (str(Path(run.__file__).parent), str(slow), str(RAW / "BBWI.json"), str(tmp_path / "b"))
    p = _sp.Popen([sys.executable, "-c", code])
    deadline = time.time() + 60
    while time.time() < deadline and not list((tmp_path / "b").glob("BBWI.tmp.*")):
        time.sleep(0.2)
    time.sleep(1.5)
    p.send_signal(_signal.SIGTERM)
    p.wait(timeout=30)
    assert not list((tmp_path / "b").glob("BBWI.tmp.*"))


def test_clean_stale_removes_old_temp_dirs(tmp_path):
    old = tmp_path / "BBWI.tmp.abc"
    old.mkdir()
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    fresh = tmp_path / "YETI.tmp.def"
    fresh.mkdir()
    run.clean_stale(tmp_path)
    assert not old.exists() and fresh.exists()


def test_empty_env_value_does_not_hide_file_value(tmp_path):
    (tmp_path / ".env.local").write_text("FMP_API_KEY=filekey\nOTHER=fromfile\n")
    env = run.load_env(tmp_path, base={"FMP_API_KEY": "", "OTHER": "fromenv"})
    assert env["FMP_API_KEY"] == "filekey"      # empty env never wins
    assert env["OTHER"] == "fromenv"            # normal rule: real env wins


def test_app_mode_file_values_win_over_stale_env(tmp_path):
    (tmp_path / ".env.local").write_text("LLM_API_KEY=newkey\nBLANK=\n")
    env = run.load_env(tmp_path, base={"LLM_API_KEY": "stale", "BLANK": "keep", "PIPELINE_ENV_FILES_WIN": "1"})
    assert env["LLM_API_KEY"] == "newkey"
    assert env["BLANK"] == "keep"               # an empty file value does not erase the environment's


# ---- logo step

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_logo_saved_from_fmp_host(tmp_path):
    m = {"market": {"logo_url": "https://images.financialmodelingprep.com/symbol/YETI.png"}}
    res = run.fetch_logo(m, tmp_path, get=lambda url, t: PNG)
    assert res["ok"] and (tmp_path / "logo.png").read_bytes() == PNG


def test_logo_missing_url_is_ok_and_writes_nothing(tmp_path):
    res = run.fetch_logo({"market": None}, tmp_path, get=lambda url, t: PNG)
    assert res["ok"] and not list(tmp_path.glob("logo.*"))


def test_logo_rejects_other_hosts_non_images_and_errors(tmp_path):
    bad_host = run.fetch_logo({"market": {"logo_url": "https://evil.example.com/x.png"}}, tmp_path, get=lambda u, t: PNG)
    assert not bad_host["ok"] and "not allowed" in bad_host["error"]
    html = run.fetch_logo({"market": {"logo_url": "https://images.financialmodelingprep.com/x.png"}}, tmp_path,
                          get=lambda u, t: b"<html>not an image</html>")
    assert not html["ok"] and "image" in html["error"]

    def boom(u, t):
        raise OSError("offline")
    down = run.fetch_logo({"market": {"logo_url": "https://images.financialmodelingprep.com/x.png"}}, tmp_path, get=boom)
    assert not down["ok"] and "offline" in down["error"]
    assert not list(tmp_path.glob("logo.*"))


@needs_raw
def test_reputation_retried_after_a_bad_news_feed(tmp_path, monkeypatch):
    # fails like Dom's script on a bad Google News feed the first time, then succeeds
    counter = tmp_path / "attempts"
    flaky = _script(tmp_path / "flaky.py", (
        "import json, sys, pathlib\n"
        f"c = pathlib.Path({str(counter)!r}); n = int(c.read_text()) + 1 if c.exists() else 1; c.write_text(str(n))\n"
        "if n == 1: sys.exit('xml.etree.ElementTree.ParseError: not well-formed (invalid token): line 1, column 252')\n"
        "t = sys.argv[1]; pathlib.Path('data').mkdir(exist_ok=True)\n"
        "pathlib.Path('data', t + '_reputation.json').write_text(json.dumps({'reputation_flag': {'value': 'Low'},"
        " 'headlines': [], 'reputation_summary': {'text': 'x'}}))\n"))
    monkeypatch.setitem(run.SCRIPTS, "reputation", flaky)
    monkeypatch.setattr(run, "REPUTATION_RETRY_WAIT", 0)
    rc = _main("BBWI", "--raw", RAW / "BBWI.json", "--skip-context", "--skip-logo", "--bundles-dir", tmp_path / "b")
    assert rc == 0
    m = json.loads((tmp_path / "b" / "BBWI" / "manifest.json").read_text())
    assert m["steps"]["reputation"]["ok"] is True
    assert m["steps"]["reputation"]["output"].startswith("(attempt 2 of 3)")
    assert counter.read_text() == "2"


@needs_raw
def test_debt_review_flags_rerun_engine(tmp_path, monkeypatch):
    # stand-in reviewer names one line; the engine re-runs with it and the bundle keeps a valid metrics.json
    stub = _script(tmp_path / "review.py", (
        "import json, sys\nout = sys.argv[sys.argv.index('--out') + 1]\n"
        "open(out, 'w').write(json.dumps({'model': 'stub', 'years': {'2099-01-01': {'exclude': ['X'], 'why': {}}}}))\n"))
    monkeypatch.setitem(run.SCRIPTS, "debt_review", stub)
    rc = _main("BBWI", "--raw", RAW / "BBWI.json", "--skip-context", "--skip-reputation", "--skip-logo",
               "--bundles-dir", tmp_path / "b")
    assert rc == 0
    m = json.loads((tmp_path / "b" / "BBWI" / "manifest.json").read_text())
    assert m["steps"]["debt_review"]["ok"] is True and "engine re-run" in m["steps"]["debt_review"]["output"]
    assert json.loads((tmp_path / "b" / "BBWI" / "metrics.json").read_text())["company"]["ticker"] == "BBWI"
    assert not (tmp_path / "b" / "BBWI" / "metrics.reviewed.json").exists()
