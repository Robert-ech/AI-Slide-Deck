"""compute_metrics(raw_json, config) -> metrics JSON (spec section 6). CLI:
    python -m memo_metrics.engine <raw.json> <out.json>"""
import json
import sys
from pathlib import Path

from . import checks, series
from .config import Config
from .context import Context
from .metrics import cash_flow, debt, fccr, leverage, liquidity, margins, market, revenue, working_capital
from .metrics.revenue import latest_10q_quarter

MODULES = (revenue, margins, leverage, fccr, debt, liquidity, working_capital, cash_flow, market)


def compute_metrics(raw: dict, config: Config = Config()) -> dict:
    ctx = Context.build(raw, config)
    metrics: dict = {}
    for mod in MODULES:
        metrics.update(mod.compute(ctx))

    # source ids S1, S2... in order of first use
    by_accn = {}
    for r in raw.get("line_items", []):
        by_accn.setdefault(r.get("accn"), {"form": r.get("form"), "filed": r.get("filed"),
                                           "url": r.get("source_url"), "period": r.get("period_end")})
    for f in raw.get("filings", []):
        if f.get("accn") in by_accn:
            by_accn[f["accn"]].update({"form": f["form"], "filed": f["filed"], "url": f.get("doc_url") or
                                       by_accn[f["accn"]]["url"], "period": f.get("report_date")})
    ids: dict[str, str] = {}
    out_metrics = {}
    for name, per in metrics.items():
        out_metrics[name] = {}
        for pk, m in per.items():
            d = m.to_dict()
            d["sources"] = [ids.setdefault(a, f"S{len(ids) + 1}") for a in m.sources if a]
            out_metrics[name][pk] = d
    ser = series.build(ctx, metrics)
    for b in ser["debt_composition"]:
        for seg in b["segments"]:
            seg["source"] = ids.setdefault(seg["accn"], f"S{len(ids) + 1}") if seg.get("accn") else None
    sources = [{"id": sid, **by_accn.get(a, {"form": None, "filed": None, "url": None, "period": None})}
               for a, sid in ids.items()]

    lq = latest_10q_quarter(ctx)
    latest_10q = None
    if lq is not None:
        f = max((f for f in raw.get("filings", []) if f.get("form", "").startswith("10-Q")
                 and f.get("report_date") == lq.end), key=lambda f: f.get("filed", ""), default=None)
        latest_10q = {"quarter": lq.key, "period_end": lq.end, "form": f["form"] if f else "10-Q",
                      "filed": f.get("filed") if f else None, "accn": f.get("accn") if f else None,
                      "url": (f.get("doc_url") or f.get("index_url")) if f else None}

    labels = {p.key: p.label for p in ctx.cal.fiscal_years + ctx.cal.quarters + [ctx.cal.ltm]}
    c = ctx.store.company
    return {
        "company": {"ticker": c.get("ticker"), "name": c.get("name"), "cik": c.get("cik"), "sic": c.get("sic"),
                    "sic_description": c.get("sic_description"), "fiscal_year_end": c.get("fiscal_year_end"),
                    "kind": ctx.kind},
        "periods": {"headline": ctx.headline.key, "columns": [p.key for p in ctx.columns],
                    "labels": labels},
        "market": raw.get("market"),
        "latest_10q": latest_10q,
        "metrics": out_metrics,
        "series": ser,
        "sources": sources,
        "checks": checks.run(ctx, metrics, ser),
        "restatements": ctx.store.restatements,
        "config_used": config.to_dict(),
    }


def main(argv: list[str]) -> None:
    """python -m memo_metrics.engine raw.json metrics.json [--debt-review debt_review.json]"""
    src, dst = Path(argv[0]), Path(argv[1])
    raw = json.loads(src.read_text())
    if "--debt-review" in argv:
        raw["debt_review"] = json.loads(Path(argv[argv.index("--debt-review") + 1]).read_text())
    out = compute_metrics(raw)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, indent=1))
    bad = [c for c in out["checks"] if not c["passed"]]
    print(f"{out['company']['ticker']}: {len(out['metrics'])} metrics, {len(out['sources'])} sources, "
          f"{len(out['checks']) - len(bad)}/{len(out['checks'])} checks passed -> {dst}")


if __name__ == "__main__":
    main(sys.argv[1:])
