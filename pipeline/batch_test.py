#!/usr/bin/env python3
"""
Run the pipeline over many tickers and write one summary row per company.

    python3 pipeline/batch_test.py                          # default 12 tickers, live SEC pull
    python3 pipeline/batch_test.py AAPL KO DAL              # your own list
    python3 pipeline/batch_test.py --file tickers.txt       # one ticker per line ('#' comments ok)
    python3 pipeline/batch_test.py --raw-dir engine/data --skip-context --skip-reputation   # offline
    python3 pipeline/batch_test.py --summary-only AAPL BBWI # just re-read existing bundles

Writes <bundles-dir>/_batch_summary.md and _batch_summary.csv. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run as pipeline  # noqa: E402

DEFAULT_TICKERS = ["AAPL", "BBWI", "COST", "NKE", "TSLA", "YETI", "WMT", "MSFT", "KO", "F", "DAL", "HD"]
COLUMNS = ["ticker", "bundle", "steps_ok", "steps_failed", "checks", "failed_checks", "headline",
           "revenue", "ebitda", "ebitda_status", "total_funded_debt", "gross_leverage", "fccr",
           "unavailable_headline", "debt_composition", "context_excerpts", "reputation", "seconds", "error"]


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _val(metrics: dict, name: str, period: str | None):
    cell = ((metrics.get("metrics") or {}).get(name) or {}).get(period) or {}
    return cell.get("value"), cell.get("status")


def summarize_ticker(bundles_dir: Path, ticker: str) -> dict:
    row = {c: "" for c in COLUMNS}
    row["ticker"] = ticker
    bdir = bundles_dir / ticker
    manifest = _load(bdir / "manifest.json")
    failed = _load(bundles_dir / f"{ticker}.failed.json")
    # a failed refresh keeps the previous bundle; report the newer of the two manifests
    if failed and (not manifest or failed.get("created_at", "") >= manifest.get("created_at", "")):
        row["bundle"] = "FAILED" + (" (previous kept)" if manifest else "")
        steps = failed.get("steps", {})
    elif manifest:
        row["bundle"] = "ok"
        steps = manifest.get("steps", {})
    else:
        row["bundle"] = "missing"
        return row
    row["steps_ok"] = " ".join(k for k, v in steps.items() if v.get("ok"))
    row["steps_failed"] = " ".join(k for k, v in steps.items() if not v.get("ok"))
    row["seconds"] = round(sum(v.get("seconds") or 0 for v in steps.values()), 1)
    row["error"] = next((f"{k}: {v.get('error')}" for k, v in steps.items() if not v.get("ok")), "")
    if not manifest:
        return row

    m = _load(bdir / "metrics.json") or {}
    checks = m.get("checks") or []
    bad = [c for c in checks if not c.get("passed")]
    row["checks"] = f"{len(checks) - len(bad)}/{len(checks)}"
    row["failed_checks"] = " ".join(dict.fromkeys(f"{c.get('name')}" + (f"@{c['period']}" if c.get("period") else "")
                                                  for c in bad))
    h = (m.get("periods") or {}).get("headline")
    row["headline"] = h or ""
    row["revenue"], _ = _val(m, "revenue", h)
    row["ebitda"], row["ebitda_status"] = _val(m, "ebitda", h)
    row["total_funded_debt"], _ = _val(m, "total_funded_debt", h)
    row["gross_leverage"], _ = _val(m, "gross_leverage", h)
    row["fccr"], _ = _val(m, "fccr", h)
    row["unavailable_headline"] = sum(1 for per in (m.get("metrics") or {}).values()
                                      if isinstance(per, dict) and (per.get(h) or {}).get("status") == "unavailable")
    dc = next((d for d in (m.get("series") or {}).get("debt_composition") or [] if d.get("label") == h), None)
    row["debt_composition"] = (dc.get("status") or "") if dc else "none"
    ctx = _load(bdir / "context.json")
    row["context_excerpts"] = len(ctx.get("filing_text") or []) if isinstance(ctx, dict) else ""
    rep = _load(bdir / "reputation.json")
    row["reputation"] = ((rep.get("reputation_flag") or {}).get("value") or "") if isinstance(rep, dict) else ""
    for k in ("revenue", "ebitda", "total_funded_debt", "gross_leverage", "fccr"):
        if row[k] is None:
            row[k] = ""
    return row


def summarize(bundles_dir: Path, tickers: list[str]) -> list[dict]:
    return [summarize_ticker(bundles_dir, t) for t in tickers]


def _money(v) -> str:
    if v in ("", None):
        return "-"
    return f"${v / 1e9:,.2f}bn" if abs(v) >= 1e8 else f"${v / 1e6:,.1f}m"


def _x(v) -> str:
    return "-" if v in ("", None) else f"{v:.2f}x"


def to_markdown(rows: list[dict]) -> str:
    head = ["Ticker", "Bundle", "Failed steps", "Checks", "Failed checks", "FY", "Revenue", "EBITDA",
            "Funded debt", "Gross lev.", "FCCR", "Unavail.", "Debt comp.", "Excerpts", "Reputation"]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        ebitda = _money(r["ebitda"]) + (f" ({r['ebitda_status']})" if r["ebitda_status"] else "")
        cells = [r["ticker"], r["bundle"], r["steps_failed"] or "-", r["checks"] or "-", r["failed_checks"] or "-",
                 r["headline"] or "-", _money(r["revenue"]), ebitda, _money(r["total_funded_debt"]),
                 _x(r["gross_leverage"]), _x(r["fccr"]), str(r["unavailable_headline"]), r["debt_composition"] or "-",
                 str(r["context_excerpts"]) if r["context_excerpts"] != "" else "-", r["reputation"] or "-"]
        out.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    errors = [r for r in rows if r["error"]]
    if errors:
        out += ["", "Errors:"] + [f"- {r['ticker']}: {r['error']}" for r in errors]
    return "\n".join(out) + "\n"


def write_summary(rows: list[dict], bundles_dir: Path) -> tuple[Path, Path]:
    bundles_dir.mkdir(parents=True, exist_ok=True)
    md = bundles_dir / "_batch_summary.md"
    csv_path = bundles_dir / "_batch_summary.csv"
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    md.write_text(f"# Batch summary ({stamp})\n\n" + to_markdown(rows), encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return md, csv_path


def read_ticker_file(path: Path) -> list[str]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0]
        out += [t.strip().upper() for t in line.replace(",", " ").split() if t.strip()]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run pipeline/run.py over many tickers and summarize the bundles")
    ap.add_argument("tickers", nargs="*", metavar="TICKER")
    ap.add_argument("--file", metavar="PATH", help="ticker list file (one per line or comma/space separated)")
    ap.add_argument("--raw-dir", metavar="DIR", help="folder of raw <TICKER>.json files (skips the SEC pull)")
    ap.add_argument("--skip-context", action="store_true")
    ap.add_argument("--skip-reputation", action="store_true")
    ap.add_argument("--skip-logo", action="store_true")
    ap.add_argument("--cross-check", action="store_true")
    ap.add_argument("--bundles-dir", metavar="DIR", default=str(pipeline.DEFAULT_BUNDLES))
    ap.add_argument("--python", metavar="EXE", default=sys.executable)
    ap.add_argument("--timeout", type=float, default=pipeline.DEFAULT_TIMEOUT)
    ap.add_argument("--summary-only", action="store_true", help="do not run anything; summarize existing bundles")
    a = ap.parse_args(argv)

    tickers = [t.upper() for t in a.tickers] + (read_ticker_file(Path(a.file)) if a.file else [])
    tickers = list(dict.fromkeys(tickers or DEFAULT_TICKERS))
    bundles = Path(a.bundles_dir).expanduser().resolve()

    if not a.summary_only:
        for i, t in enumerate(tickers, 1):
            cmd = [a.python, str(HERE / "run.py"), t, "--bundles-dir", str(bundles), "--timeout", str(a.timeout),
                   "--python", a.python, "--quiet"]
            if a.raw_dir:
                cmd += ["--raw", str(Path(a.raw_dir).expanduser() / f"{t}.json")]
            cmd += [f for f, on in (("--skip-context", a.skip_context), ("--skip-reputation", a.skip_reputation), ("--skip-logo", a.skip_logo),
                                    ("--cross-check", a.cross_check)) if on]
            print(f"[{i}/{len(tickers)}] {t} ...", flush=True)
            p = subprocess.run(cmd, capture_output=True, text=True)
            print("   " + ((p.stdout.strip().splitlines() or [""])[-1] or p.stderr.strip()[-300:]), flush=True)
            if i < len(tickers) and not a.raw_dir:
                time.sleep(0.5)   # be polite to EDGAR between companies

    rows = summarize(bundles, tickers)
    md, csv_path = write_summary(rows, bundles)
    print()
    print(to_markdown(rows))
    print(f"wrote {md}\nwrote {csv_path}")
    return 0 if all(r["bundle"] == "ok" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
