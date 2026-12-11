#!/usr/bin/env python3
"""
Build the data bundle the memo app reads: data/bundles/<TICKER>/ (see docs/INTEGRATION.md).

    python3 pipeline/run.py BBWI
    python3 pipeline/run.py BBWI YETI --skip-reputation
    python3 pipeline/run.py BBWI --raw engine/data/BBWI.json --skip-context --skip-reputation

Steps per ticker (each one a subprocess, output captured, time-limited):
    pull        engine/pull_sec_data.py            -> raw.json          (required; --raw copies a file instead)
    engine      python -m memo_metrics.engine      -> metrics.json      (required)
    report      python -m memo_metrics.report      -> report.html
    context     context.py --out                   -> context.json
    debt_review debt_review.py (cheap LLM)         -> debt_review.json  (re-runs engine + report if it names lines)
    reputation  reputation.py (cwd = scratch dir)  -> reputation.json
    source_check / cross_check (--cross-check)     -> source_check.json, cross_check.json
The bundle is built in a temporary folder and swapped into place only when pull and engine succeed,
so the app never sees a half-written bundle and a failed refresh keeps the previous one.

Standard library only (Python 3.10+).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENGINE_DIR = REPO / "engine"
DEFAULT_BUNDLES = REPO / "data" / "bundles"
DEFAULT_TIMEOUT = 300
OUTPUT_TAIL = 800

# Scripts run by the pipeline. Tests point these at stand-ins.
SCRIPTS = {
    "pull": ENGINE_DIR / "pull_sec_data.py",
    "context": REPO / "context.py",
    "reputation": REPO / "reputation.py",
    "debt_review": REPO / "debt_review.py",
    "source_check": REPO / "source_check.py",
}
REQUIRED = ("pull", "engine")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
SECRET_HINTS = ("KEY", "SECRET", "TOKEN", "PASSWORD", "PASS")
_UMASK = os.umask(0)
os.umask(_UMASK)
FILE_MODE = 0o666 & ~_UMASK   # mkstemp/mkdtemp create 0600/0700; give bundle files normal permissions
DIR_MODE = 0o777 & ~_UMASK

# engine metric -> source_check metric (cross-check)
CROSS_CHECK_METRICS = {"revenue": "revenue", "ebitda": "ebitda", "total_funded_debt": "total_debt", "cash": "cash"}
CROSS_CHECK_TOLERANCE = 0.02


# --------------------------------------------------------------------------- env

def parse_env_file(path: Path) -> dict[str, str]:
    """KEY=value lines; '#' comments and blank lines ignored; optional 'export '; surrounding quotes stripped."""
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        if s.startswith("export "):
            s = s[len("export "):].lstrip()
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        elif " #" in v:                      # unquoted value with a trailing comment
            v = v.split(" #", 1)[0].rstrip()
        if k:
            out[k] = v
    return out


def load_env(repo: Path = REPO, base: dict[str, str] | None = None) -> dict[str, str]:
    """<repo>/.env.local first, then <repo>/.env (first file wins per key); real environment variables win over both,
    except that an EMPTY environment value never hides a value from the files.
    When PIPELINE_ENV_FILES_WIN=1 (set by the web app, whose environment is a snapshot of .env.local taken when it
    started), non-empty file values win, so a key added or changed in .env.local works without restarting the app."""
    files: dict[str, str] = {}
    for name in (".env.local", ".env"):
        for k, v in parse_env_file(repo / name).items():
            files.setdefault(k, v)
    env = dict(os.environ if base is None else base)
    merged = dict(files)
    for k, v in env.items():
        if v == "" and files.get(k):
            continue
        merged[k] = v
    if env.get("PIPELINE_ENV_FILES_WIN") == "1":
        merged.update({k: v for k, v in files.items() if v})
    return merged


def _secret_values(env: dict[str, str]) -> list[str]:
    return sorted({v for k, v in env.items() if v and len(v) >= 6 and any(h in k.upper() for h in SECRET_HINTS)},
                  key=len, reverse=True)


def redact(text: str, env: dict[str, str]) -> str:
    for v in _secret_values(env):
        text = text.replace(v, "***")
    return text


# --------------------------------------------------------------------------- file helpers

def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1)
            f.write("\n")
        os.chmod(tmp, FILE_MODE)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def copy_atomic(src: Path, dst: Path) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=dst.parent)
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, FILE_MODE)
        os.replace(tmp, dst)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _tail(text: str, n: int = OUTPUT_TAIL) -> str:
    text = text.strip()
    return text if len(text) <= n else "..." + text[-n:]


def _last_line(text: str) -> str:
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    return lines[-1][:300] if lines else ""


# --------------------------------------------------------------------------- steps

class StepResult(dict):
    """{"ok", "seconds", "error", "output"} (a dict so it goes straight into the manifest)."""

    @classmethod
    def make(cls, ok: bool, seconds: float, error: str | None = None, output: str = "") -> "StepResult":
        return cls(ok=ok, seconds=round(seconds, 2), error=error, output=output)


def run_cmd(cmd: list[str], cwd: Path, env: dict[str, str], timeout: float) -> StepResult:
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else (e.stdout or b"").decode("utf-8", "replace")
        err = (e.stderr or "") if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", "replace")
        return StepResult.make(False, time.monotonic() - t0, f"timed out after {timeout:g}s",
                               _tail(redact(out + "\n" + err, env)))
    except OSError as e:
        return StepResult.make(False, time.monotonic() - t0, f"could not start: {e}")
    combined = (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")
    output = _tail(redact(combined, env))   # mask first: a key cut by the trim would no longer match
    if p.returncode != 0:
        msg = _last_line(p.stderr) or _last_line(p.stdout) or ""
        return StepResult.make(False, time.monotonic() - t0,
                               redact(f"exit code {p.returncode}" + (f": {msg}" if msg else ""), env), output)
    return StepResult.make(True, time.monotonic() - t0, None, output)


def _fail(res: StepResult, error: str) -> StepResult:
    res["ok"] = False
    res["error"] = error
    return res


def _expect_json(res: StepResult, path: Path, what: str) -> StepResult:
    """A step that exited 0 still fails if its output file is missing or not valid JSON."""
    if not res["ok"]:
        path.unlink(missing_ok=True)
        return res
    if not path.is_file():
        return _fail(res, f"{what} was not written")
    try:
        read_json(path)
    except (ValueError, OSError) as e:
        path.unlink(missing_ok=True)
        return _fail(res, f"{what} is not valid JSON: {e}")
    return res


def validate_raw(raw, ticker: str) -> str | None:
    """Problem with a raw SEC JSON for this ticker, or None."""
    if not isinstance(raw, dict) or not isinstance(raw.get("company"), dict):
        return "raw JSON has no 'company' block (not pull_sec_data.py output)"
    got = str(raw["company"].get("ticker") or "").upper()
    if got != ticker:
        return f"raw JSON is for {got or 'an unknown ticker'}, not {ticker}"
    if not raw.get("line_items"):
        return "raw JSON has no line_items"
    return None


def validate_metrics(metrics, ticker: str) -> str | None:
    """Problem with engine output for this ticker, or None (the engine exits 0 even on empty input)."""
    if not isinstance(metrics, dict) or not isinstance(metrics.get("metrics"), dict):
        return "metrics.json has no metrics"
    got = str((metrics.get("company") or {}).get("ticker") or "").upper()
    if got != ticker:
        return f"metrics.json is for {got or 'an unknown ticker'}, not {ticker}"
    if not metrics.get("sources"):
        return "engine used no SEC sources (nothing to build a memo from)"
    if not str((metrics.get("periods") or {}).get("headline") or "").startswith("FY"):
        return "engine found no fiscal-year headline period"
    return None


# --------------------------------------------------------------------------- cross-check

def _engine_period_ends(metrics: dict) -> dict[str, str]:
    """Period label (FY2025) -> period-end date, from the engine's series (labels as fallback)."""
    ends: dict[str, str] = {}
    for rows in (metrics.get("series") or {}).values():
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, dict) and r.get("label") and r.get("period_end"):
                    ends.setdefault(r["label"], r["period_end"])
    labels = (metrics.get("periods") or {}).get("labels") or {}
    for key, text in labels.items():          # "FY2025 (ended 31 Jan 2026)"
        if key in ends:
            continue
        m = re.search(r"ended (\d{1,2} \w{3} \d{4})", str(text))
        if m:
            try:
                ends[key] = datetime.strptime(m.group(1), "%d %b %Y").date().isoformat()
            except ValueError:
                pass
    return ends


def cross_check(metrics: dict, source_check, tolerance: float = CROSS_CHECK_TOLERANCE) -> dict:
    """Engine FY values (headline + columns) vs source_check.py fy values on the same period end."""
    sc_list = source_check.get("metrics", []) if isinstance(source_check, dict) else (source_check or [])
    sc: dict[str, dict[str, float | None]] = {}
    for e in sc_list:
        if not isinstance(e, dict):
            continue
        for v in e.get("values") or []:
            if isinstance(v, dict) and v.get("basis") == "fy" and v.get("period_end"):
                sc.setdefault(e.get("name"), {})[v["period_end"]] = v.get("value")
    periods = metrics.get("periods") or {}
    wanted = list(dict.fromkeys((periods.get("columns") or []) + ([periods["headline"]] if periods.get("headline") else [])))
    ends = _engine_period_ends(metrics)
    rows = []
    for eng_name, sc_name in CROSS_CHECK_METRICS.items():
        by_period = (metrics.get("metrics") or {}).get(eng_name) or {}
        for label in wanted:
            pe = ends.get(label)
            if not pe or pe not in sc.get(sc_name, {}):
                continue
            ev = (by_period.get(label) or {}).get("value")
            sv = sc[sc_name][pe]
            diff = None
            if ev is None or sv is None:
                flag = "missing_engine" if ev is None else "missing_source_check"
            elif sv == 0:
                flag = "ok" if ev == 0 else "diff"
            else:
                diff = round((ev - sv) / abs(sv), 6)
                flag = "ok" if abs(diff) <= tolerance else "diff"
            rows.append({"metric": eng_name, "period": label, "period_end": pe, "engine": ev,
                         "source_check": sv, "diff_pct": diff, "flag": flag})
    return {"tolerance": tolerance, "flagged": sum(r["flag"] != "ok" for r in rows), "rows": rows}


# --------------------------------------------------------------------------- one ticker

# --------------------------------------------------------------------------- logo (FMP profile image)

# Bump when the pipeline adds or changes a step; the app rebuilds bundles made by an older version.
# 1: first integration  2: logo step + reputation retry  3: debt split rules + debt_review step  4: quarterly revenue series  5: credit ratings excerpt  6: implied carrying adjustment (MSFT)
PIPELINE_VERSION = 6

REPUTATION_ATTEMPTS = 3
REPUTATION_RETRY_WAIT = 3.0   # seconds

LOGO_HOSTS = ("images.financialmodelingprep.com", "financialmodelingprep.com")
LOGO_MAX_BYTES = 500_000
_IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"), (b"RIFF", "webp"))


def _http_get(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (memo pipeline)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 (host allow-listed by caller)
        return r.read(LOGO_MAX_BYTES + 1)


def fetch_logo(metrics: dict, dest_dir: Path, timeout: float = 20, get=None) -> StepResult:
    """Save the company logo from the FMP profile URL (metrics.market.logo_url) as logo.<ext>.
    Optional: no URL is fine (ok, nothing written); only FMP image hosts are fetched; the file must be an image."""
    t0 = time.monotonic()
    url = ((metrics or {}).get("market") or {}).get("logo_url") or ""
    if not url:
        return StepResult.make(True, time.monotonic() - t0, None, "no logo_url in market data (FMP key missing or no profile)")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in LOGO_HOSTS:
        return StepResult.make(False, time.monotonic() - t0, f"logo URL host not allowed: {parsed.hostname}")
    try:
        data = (get or _http_get)(url, timeout)
    except Exception as e:   # network, HTTP 4xx/5xx, timeout
        return StepResult.make(False, time.monotonic() - t0, f"logo download failed: {type(e).__name__}: {e}"[:300])
    if len(data) > LOGO_MAX_BYTES:
        return StepResult.make(False, time.monotonic() - t0, "logo larger than 500 KB")
    ext = next((e for magic, e in _IMAGE_MAGIC if data.startswith(magic) and (e != "webp" or data[8:12] == b"WEBP")), None)
    if not ext:
        return StepResult.make(False, time.monotonic() - t0, "logo URL did not return a PNG/JPEG/GIF/WebP image")
    out = dest_dir / f"logo.{ext}"
    out.write_bytes(data)
    return StepResult.make(True, time.monotonic() - t0, None, f"saved {out.name} ({len(data)} bytes)")


def _resolve_raw(raw: str | None, ticker: str) -> Path | None:
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p / f"{ticker}.json" if p.is_dir() else p


def build_bundle(ticker: str, *, bundles_dir: Path, env: dict[str, str], python: str = sys.executable,
                 raw: str | None = None, skip_context: bool = False, skip_reputation: bool = False, skip_logo: bool = False,
                 skip_debt_review: bool = False,
                 cross: bool = False, timeout: float = DEFAULT_TIMEOUT, log=print) -> dict:
    """Run every step for one ticker and swap the bundle into place. Returns the manifest."""
    bundles_dir.mkdir(parents=True, exist_ok=True)
    final = bundles_dir / ticker
    work = Path(tempfile.mkdtemp(prefix=f"{ticker}.tmp.", dir=bundles_dir))
    os.chmod(work, DIR_MODE)
    steps: dict[str, StepResult] = {}
    manifest = {"ticker": ticker, "pipeline_version": PIPELINE_VERSION,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "ok": False, "raw_source": None, "steps": steps}

    def step(name: str, res: StepResult) -> StepResult:
        steps[name] = res
        log(f"  {ticker} {name:<12} {'ok' if res['ok'] else 'FAILED'} ({res['seconds']:.1f}s)"
            + ("" if res["ok"] else f" - {res['error']}"))
        return res

    try:
        # 1. pull (or copy --raw)
        raw_path = _resolve_raw(raw, ticker)
        if raw_path is not None:
            t0 = time.monotonic()
            manifest["raw_source"] = str(raw_path)
            try:
                problem = validate_raw(read_json(raw_path), ticker)
                if problem:
                    res = StepResult.make(False, time.monotonic() - t0, f"--raw file unusable: {problem}")
                else:
                    copy_atomic(raw_path, work / "raw.json")
                    res = StepResult.make(True, time.monotonic() - t0, None, f"copied {raw_path}")
            except (OSError, ValueError) as e:
                res = StepResult.make(False, time.monotonic() - t0, f"--raw file unusable: {type(e).__name__}: {e}"[:300])
        else:
            manifest["raw_source"] = "sec"
            out = ENGINE_DIR / "data" / f"{ticker}.json"
            started = time.time()
            res = run_cmd([python, str(SCRIPTS["pull"]), ticker], ENGINE_DIR, env, timeout)
            if res["ok"]:
                if not out.is_file() or out.stat().st_mtime < started - 1:
                    _fail(res, f"{out.relative_to(REPO)} was not written")
                else:
                    try:
                        problem = validate_raw(read_json(out), ticker)
                        if problem:
                            _fail(res, problem)
                        else:
                            copy_atomic(out, work / "raw.json")
                    except (OSError, ValueError) as e:
                        _fail(res, f"pulled file unusable: {e}")
        step("pull", res)

        # 2. engine
        if res["ok"]:
            res = run_cmd([python, "-m", "memo_metrics.engine", str(work / "raw.json"), str(work / "metrics.json")],
                          ENGINE_DIR, env, timeout)
            res = _expect_json(res, work / "metrics.json", "metrics.json")
            if res["ok"]:
                problem = validate_metrics(read_json(work / "metrics.json"), ticker)
                if problem:
                    _fail(res, problem)
            step("engine", res)

        if not all(steps.get(s, {}).get("ok") for s in REQUIRED):
            manifest["ok"] = False
            fail_path = bundles_dir / f"{ticker}.failed.json"
            write_json_atomic(fail_path, manifest)
            return manifest

        # 3. report
        res = run_cmd([python, "-m", "memo_metrics.report", str(work / "metrics.json"), "-o", str(work / "report.html")],
                      ENGINE_DIR, env, timeout)
        if res["ok"] and not (work / "report.html").is_file():
            _fail(res, "report.html was not written")
        step("report", res)

        # 3b. logo (optional, used in every memo page header)
        if not skip_logo:
            step("logo", fetch_logo(read_json(work / "metrics.json"), work, timeout=min(timeout, 30)))

        # 4. context
        if not skip_context:
            res = run_cmd([python, str(SCRIPTS["context"]), ticker, "--out", str(work / "context.json")],
                          REPO, env, timeout)
            step("context", _expect_json(res, work / "context.json", "context.json"))

        # 4b. debt review: a cheap LLM names debt lines that count the same debt twice. It never gives a number;
        # the engine drops the named lines only if its split then adds up to total funded debt.
        if not skip_debt_review:
            review = work / "debt_review.json"
            args = [str(work / "raw.json"), str(work / "metrics.json")] + \
                   ([str(work / "context.json")] if (work / "context.json").is_file() else [])
            res = _expect_json(run_cmd([python, str(SCRIPTS["debt_review"]), *args, "--out", str(review)],
                                       REPO, env, timeout), review, "debt_review.json")
            if res["ok"] and any(y.get("exclude") for y in (read_json(review).get("years") or {}).values()):
                redo = work / "metrics.reviewed.json"
                eng = run_cmd([python, "-m", "memo_metrics.engine", str(work / "raw.json"), str(redo),
                               "--debt-review", str(review)], ENGINE_DIR, env, timeout)
                eng = _expect_json(eng, redo, "metrics.reviewed.json")
                problem = validate_metrics(read_json(redo), ticker) if eng["ok"] else eng["error"]
                if problem:
                    redo.unlink(missing_ok=True)
                    _fail(res, f"engine re-run with the review failed, first result kept: {problem}")
                else:
                    os.replace(redo, work / "metrics.json")
                    rep_res = run_cmd([python, "-m", "memo_metrics.report", str(work / "metrics.json"),
                                       "-o", str(work / "report.html")], ENGINE_DIR, env, timeout)
                    res["output"] = (res.get("output") or "") + " | engine re-run" + \
                        ("" if rep_res["ok"] else f" | report re-run failed: {rep_res['error']}")
            step("debt_review", res)

        # 5. reputation: writes ./data/<T>_reputation.json relative to its cwd, so give it a scratch dir
        if not skip_reputation:
            scratch = work / "_reputation_scratch"
            scratch.mkdir()
            try:
                # Google News sometimes returns a feed reputation.py cannot parse (ParseError); a retry usually works.
                # Up to REPUTATION_ATTEMPTS tries; the manifest notes how many were needed.
                for attempt in range(1, REPUTATION_ATTEMPTS + 1):
                    res = run_cmd([python, str(SCRIPTS["reputation"]), ticker], scratch, env, timeout)
                    if res["ok"] or attempt == REPUTATION_ATTEMPTS:
                        break
                    time.sleep(REPUTATION_RETRY_WAIT)
                if attempt > 1:
                    res["output"] = f"(attempt {attempt} of {REPUTATION_ATTEMPTS}) " + (res.get("output") or "")
                produced = scratch / "data" / f"{ticker}_reputation.json"
                if res["ok"]:
                    if produced.is_file():
                        os.replace(produced, work / "reputation.json")
                    else:
                        _fail(res, f"data/{ticker}_reputation.json was not written")
                step("reputation", _expect_json(res, work / "reputation.json", "reputation.json"))
            finally:
                shutil.rmtree(scratch, ignore_errors=True)

        # 6. optional cross-check
        if cross:
            scratch = work / "_source_check_scratch"
            scratch.mkdir()
            try:
                res = run_cmd([python, str(SCRIPTS["source_check"]), ticker, "fy", "--out", str(work / "source_check.json")],
                              scratch, env, timeout)
                if res["ok"] and "JSON NOT written" in res["output"]:
                    _fail(res, _last_line(res["output"]))
                step("source_check", _expect_json(res, work / "source_check.json", "source_check.json"))
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
            t0 = time.monotonic()
            if res["ok"]:
                try:
                    cc = cross_check(read_json(work / "metrics.json"), read_json(work / "source_check.json"))
                    write_json_atomic(work / "cross_check.json", cc)
                    step("cross_check", StepResult.make(True, time.monotonic() - t0, None,
                                                        f"{len(cc['rows'])} rows, {cc['flagged']} flagged"))
                except Exception as e:  # noqa: BLE001 - optional step, record and continue
                    step("cross_check", StepResult.make(False, time.monotonic() - t0, f"{type(e).__name__}: {e}"))
            else:
                step("cross_check", StepResult.make(False, 0.0, "skipped: source_check failed"))

        manifest["ok"] = True
        for r in steps.values():           # show the final bundle path, not the temp build folder
            r["output"] = (r.get("output") or "").replace(str(work), str(final))
        write_json_atomic(work / "manifest.json", manifest)

        # swap into place: old -> .old, work -> final, delete .old
        old = None
        if final.exists():
            old = bundles_dir / f"{ticker}.old.{os.getpid()}.{int(time.time())}"
            os.replace(final, old)
        os.replace(work, final)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
        (bundles_dir / f"{ticker}.failed.json").unlink(missing_ok=True)
        return manifest
    finally:
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)


def summary_line(m: dict) -> str:
    st = m["steps"]
    failed = [k for k, v in st.items() if not v["ok"]]
    status = "OK" if m["ok"] else "FAILED"
    secs = sum(v["seconds"] for v in st.values())
    tail = f" | failed: {', '.join(failed)}" if failed else ""
    if not m["ok"]:
        first = next((v["error"] for k, v in st.items() if not v["ok"]), "")
        tail += f" | {first}" + " | previous bundle kept (if any)"
    return f"{m['ticker']}: {status} | {len(st) - len(failed)}/{len(st)} steps ok | {secs:.1f}s{tail}"


# --------------------------------------------------------------------------- CLI

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Build data/bundles/<TICKER>/ for the memo app")
    ap.add_argument("tickers", nargs="+", metavar="TICKER")
    ap.add_argument("--raw", metavar="PATH",
                    help="use this raw SEC JSON instead of pulling (a file for one ticker, or a folder with <TICKER>.json)")
    ap.add_argument("--skip-context", action="store_true", help="do not run context.py")
    ap.add_argument("--skip-reputation", action="store_true", help="do not run reputation.py")
    ap.add_argument("--skip-logo", action="store_true", help="do not download the company logo")
    ap.add_argument("--skip-debt-review", action="store_true", help="do not run the LLM check of the debt split")
    ap.add_argument("--cross-check", action="store_true", help="also run source_check.py and write cross_check.json")
    ap.add_argument("--bundles-dir", metavar="DIR", default=str(DEFAULT_BUNDLES))
    ap.add_argument("--python", metavar="EXE", default=sys.executable, help="interpreter for the steps")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="SECONDS", help="per step (default 300)")
    ap.add_argument("--quiet", action="store_true", help="only print the summary lines")
    a = ap.parse_args(argv)
    a.tickers = [t.strip().upper() for t in a.tickers]
    bad = [t for t in a.tickers if not TICKER_RE.match(t)]
    if bad:
        ap.error(f"invalid ticker(s): {', '.join(bad)}")
    if a.raw and len(a.tickers) > 1 and not Path(a.raw).expanduser().is_dir():
        ap.error("--raw with several tickers must be a folder containing <TICKER>.json files")
    return a


def _on_sigterm(signum, frame):
    """The app's timeout sends SIGTERM. Raise so subprocess.run kills the running step and build_bundle's
    finally removes the temp build folder (Python's default SIGTERM exits without cleanup)."""
    raise SystemExit(128 + signum)


def clean_stale(bundles_dir: Path, max_age_s: float = 3600) -> None:
    """Remove <T>.tmp.* / <T>.old.* folders left by a run that was killed (older than max_age_s)."""
    if not bundles_dir.is_dir():
        return
    now = time.time()
    for d in bundles_dir.iterdir():
        if d.is_dir() and (".tmp." in d.name or ".old." in d.name):
            try:
                if now - d.stat().st_mtime > max_age_s:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    signal.signal(signal.SIGTERM, _on_sigterm)
    a = parse_args(argv)
    env = load_env()
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if not a.raw and not env.get("SEC_USER_AGENT"):
        print("warning: SEC_USER_AGENT is not set (.env.local / .env / environment); SEC requests may be refused",
              file=sys.stderr)
    bundles = Path(a.bundles_dir).expanduser().resolve()
    clean_stale(bundles)
    log = (lambda *_: None) if a.quiet else (lambda s: print(s, flush=True))
    all_ok = True
    for t in a.tickers:
        m = build_bundle(t, bundles_dir=bundles, env=env, python=a.python, raw=a.raw,
                         skip_context=a.skip_context, skip_reputation=a.skip_reputation, skip_logo=a.skip_logo,
                         skip_debt_review=a.skip_debt_review,
                         cross=a.cross_check, timeout=a.timeout, log=log)
        all_ok &= m["ok"]
        print(summary_line(m), flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
