from .. import inputs
from ..context import Context
from ..result import Metric, ratio
from . import na, prior, review_if, table_periods


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    cfg = ctx.cfg
    names = ("total_funded_debt", "net_debt", "gross_leverage", "net_leverage", "interest_coverage")
    out = {n: {} for n in names}
    col_keys = {p.key for p in ctx.columns}
    for p in table_periods(ctx):
        if ctx.kind == "financial":
            for n in names:
                out[n][p.key] = na("usd" if "debt" in n else "x", n)
            continue
        debt, nd, eb = inputs.total_funded_debt(ctx, p), inputs.net_debt(ctx, p), inputs.ebitda(ctx, p)
        out["total_funded_debt"][p.key], out["net_debt"][p.key] = debt, nd
        g = ratio(debt, eb, unit="x", formula="total_funded_debt / ebitda", num_name="total_funded_debt",
                  den_name="ebitda")
        n = ratio(nd, eb, unit="x", formula="net_debt / ebitda", num_name="net_debt", den_name="ebitda")
        swing = False
        pp = prior(ctx, p) if p.kind == "fy" else None
        if pp is not None:
            for now, before in ((eb, inputs.ebitda(ctx, pp)), (debt, inputs.total_funded_debt(ctx, pp))):
                if now.value is not None and before.value and abs(now.value / before.value - 1) > cfg.yoy_review:
                    swing = True
        for m in (g, n):
            review_if(m, (m.value or 0) > cfg.leverage_review or swing)
        out["gross_leverage"][p.key], out["net_leverage"][p.key] = g, n
        if p.key in col_keys:
            out["interest_coverage"][p.key] = ratio(eb, inputs.interest(ctx, p), unit="x",
                                                    formula="ebitda / interest", num_name="ebitda",
                                                    den_name="interest")
    return out
