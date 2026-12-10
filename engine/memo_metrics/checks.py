"""Self-checks that travel with every output."""
from . import inputs
from .context import Context


def _close(a, b, tol):
    return abs(a - b) <= tol * max(abs(a), abs(b), 1)


def run(ctx: Context, metrics: dict, series: dict | None = None) -> list[dict]:
    cal, out = ctx.cal, []
    for b in (series or {}).get("debt_composition", []):
        if "classified_sum" in b and b["total"]:
            out.append({"name": "debt_blocks_match_total", "period": b["label"],
                        "passed": _close(b["classified_sum"], b["total"], ctx.cfg.debt_split_tolerance),
                        "detail": f"debt blocks {b['classified_sum']} vs total funded debt {b['total']}"})
    for fy in cal.fiscal_years[-ctx.cfg.trend_years:]:
        qs = [q for q in cal.quarters if q.fy_key == fy.key]
        vals = [cal.flow("revenue", q).value for q in qs]
        total = cal.flow("revenue", fy).value
        if len(qs) == 4 and None not in vals and total is not None:
            out.append({"name": "quarters_sum_to_year", "period": fy.key, "passed": _close(sum(vals), total, ctx.cfg.quarter_sum_tolerance),
                        "detail": f"quarters {sum(vals)} vs annual {total}"})
    for p in ctx.columns:
        a, le = cal.balance("total_assets", p.end).value, cal.balance("liabilities_and_equity", p.end).value
        if a is not None and le is not None:
            out.append({"name": "balance_sheet_balances", "period": p.key, "passed": _close(a, le, 1e-3),
                        "detail": f"assets {a} vs liabilities+equity {le}"})
    mats = [m.value for m in metrics.get("maturities", {}).values() if m.value is not None]
    if mats and cal.fiscal_years:
        fy = cal.fiscal_years[-1]
        debt = inputs.total_funded_debt(ctx, fy).value
        if debt:
            out.append({"name": "maturities_match_debt", "period": fy.key,
                        "passed": _close(sum(mats), debt, ctx.cfg.maturity_tolerance),
                        "detail": f"maturities {sum(mats)} vs total funded debt {debt}"})
    ltm_rev = cal.flow("revenue", cal.ltm) if cal.ltm.end not in [f.end for f in cal.fiscal_years] else None
    if ltm_rev is not None and ltm_rev.value is not None:
        out.append({"name": "ltm_cross_check", "period": "LTM", "passed": "review" not in ltm_rev.flags,
                    "detail": ltm_rev.reason or ""})
    return out
