from ..context import Context
from ..periods import Period, days
from ..result import Metric, combine, missing, ratio
from . import na, review_if

ANNUAL_DAYS = 365


def _days_in(p: Period) -> int | None:
    if p.kind == "fy":
        return ANNUAL_DAYS
    return days(p.start, p.end) + 1 if p.start and p.end else None


def _days_metric(ctx, bal_item, flow_item, p, d, name) -> Metric:
    bal, flow = ctx.cal.balance(bal_item, p.end), ctx.cal.flow(flow_item, p)
    r = ratio(bal, flow, unit="days", formula=f"{bal_item} / {flow_item} x {d} days", num_name=bal_item,
              den_name=flow_item)
    if r.value is not None:
        r.value *= d
    return review_if(r, (r.value or 0) > ctx.cfg.days_review)


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    out = {"dio": {}, "dso": {}, "dpo": {}, "ccc": {}}
    for p in ctx.trend + (ctx.cal.quarters[-8:] if ctx.cfg.quarterly_working_capital else []):
        if ctx.kind == "financial":
            for n in out:
                out[n][p.key] = na("days", n)
            continue
        d = _days_in(p)
        if d is None or p.end is None:
            for n in out:
                out[n][p.key] = missing("days", n, f"no reported period for {p.key}")
            continue
        dio = _days_metric(ctx, "inventory", "cogs", p, d, "dio")
        dso = _days_metric(ctx, "receivables", "revenue", p, d, "dso")
        dpo = _days_metric(ctx, "payables", "cogs", p, d, "dpo")
        vals = (dio.value, dso.value, dpo.value)
        ccc = combine(None if None in vals else dio.value + dso.value - dpo.value,
                      {"dio": dio, "dso": dso, "dpo": dpo}, unit="days", formula="dio + dso - dpo")
        out["dio"][p.key], out["dso"][p.key], out["dpo"][p.key], out["ccc"][p.key] = dio, dso, dpo, ccc
    return out
