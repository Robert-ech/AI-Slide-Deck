from ..context import Context
from .. import inputs
from ..result import Metric, combine, ratio
from . import bp_change, na, prior, review_if, table_periods

MARGINS = ("gross_margin", "operating_margin", "net_margin", "ebitda_margin")


def _gross_profit(ctx, p) -> Metric:
    gp = ctx.cal.flow("gross_profit", p)
    if gp.value is not None:
        return gp
    rev, cogs = ctx.cal.flow("revenue", p), ctx.cal.flow("cogs", p)
    v = None if rev.value is None or cogs.value is None else rev.value - cogs.value
    return combine(v, {"revenue": rev, "cogs": cogs}, unit="usd", formula="revenue - cogs",
                   extra_flags=["gross_profit_derived"])


def _margins(ctx, p) -> dict[str, Metric]:
    rev = ctx.cal.flow("revenue", p)
    eb = inputs.ebitda(ctx, p)
    lines = {"gross_margin": _gross_profit(ctx, p), "operating_margin": inputs.operating_income(ctx, p),
             "net_margin": ctx.cal.flow("net_income", p), "ebitda_margin": eb}
    out = {"ebitda": eb}
    lo, hi = ctx.cfg.margin_limits
    for name, line in lines.items():
        m = ratio(line, rev, unit="fraction", formula=f"{name.replace('_margin', '')} / revenue",
                  num_name=name.replace("_margin", ""), den_name="revenue")
        out[name] = review_if(m, m.value is not None and not lo <= m.value <= hi)
    return out


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    names = ("ebitda",) + MARGINS + tuple(f"{m}_change_bp" for m in ("gross_margin", "operating_margin", "ebitda_margin"))
    out = {n: {} for n in names}
    for p in table_periods(ctx):
        if ctx.kind == "financial":
            for n in names:
                out[n][p.key] = na("bp" if n.endswith("_bp") else ("usd" if n == "ebitda" else "fraction"), n)
            continue
        cur = _margins(ctx, p)
        for n, m in cur.items():
            out[n][p.key] = m
        pp = prior(ctx, p)
        if pp is not None:
            prev = _margins(ctx, pp)
            for n in ("gross_margin", "operating_margin", "ebitda_margin"):
                out[f"{n}_change_bp"][p.key] = bp_change(cur[n], prev[n])
    return out
