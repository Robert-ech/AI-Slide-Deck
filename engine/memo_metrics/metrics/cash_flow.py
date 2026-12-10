from .. import inputs
from ..context import Context
from ..result import Metric


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    out = {"cfo": {}, "capex": {}, "fcf": {}, "distributions": {}}
    for p in ctx.columns:
        f, dist = inputs.fcf(ctx, p), inputs.distributions(ctx, p)
        out["cfo"][p.key], out["capex"][p.key] = ctx.cal.flow("cfo", p), inputs.capex(ctx, p)
        out["fcf"][p.key], out["distributions"][p.key] = f, dist
    return out
