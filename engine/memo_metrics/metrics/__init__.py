"""Shared helpers for metric modules. Every module exposes compute(ctx) -> {metric: {period_key: Metric}}."""
from ..context import Context
from ..periods import Period
from ..result import Metric, Status, combine, ratio


def table_periods(ctx: Context) -> list[Period]:
    seen, out = set(), []
    for p in ctx.trend + ctx.columns:
        if p.key not in seen:
            seen.add(p.key)
            out.append(p)
    return out


def prior(ctx: Context, p: Period) -> Period | None:
    """Same period one year earlier (fiscal year, same fiscal quarter, or LTM a year back)."""
    if p.kind in ("fy", "q"):
        return ctx.cal.prior_year(p)
    anchor = next((q for q in ctx.cal.quarters if q.end == p.end), None)
    pq = ctx.cal.prior_year(anchor) if anchor else None
    if pq is None or pq.end is None:
        return None
    return Period("LTM-1", f"LTM to {pq.end}", None, pq.end, "ltm", pq.fy_key)


def growth(cur: Metric, prev: Metric, formula: str) -> Metric:
    r = ratio(cur, prev, unit="fraction", formula=formula, num_name="current", den_name="prior")
    if r.value is not None:
        r.value -= 1
    return r


def bp_change(cur: Metric, prev: Metric) -> Metric:
    v = None if cur.value is None or prev.value is None else (cur.value - prev.value) * 10_000
    return combine(v, {"current": cur, "prior": prev}, unit="bp", formula="(current - prior) * 10000")


def review_if(m: Metric, condition: bool) -> Metric:
    if m.value is not None and condition and "review" not in m.flags:
        m.flags.append("review")
    return m


def na(unit: str, formula: str) -> Metric:
    return Metric(None, unit, Status.NOT_APPLICABLE, formula, reason="not applicable for financial companies")
