from .. import inputs
from ..context import Context
from ..periods import Period
from ..result import Metric, Status, combine, ratio
from . import na

PROXY_FLAG = "capex_as_maintenance_capex_proxy"


def _principal(ctx: Context, p: Period) -> Metric:
    """Scheduled principal due in the next 12 months."""
    is_fy_end = any(f.end == p.end for f in ctx.cal.fiscal_years)
    if is_fy_end:
        m = ctx.cal.balance("maturity_y1", p.end)
        if m.value is not None:
            return m
    cur = ctx.cal.balance("ltd_current", p.end)
    if cur.value is None:
        cur = ctx.cal.balance("debt_current", p.end)
    if cur.value is None:
        cur = inputs._optional_balance(ctx, "ltd_current", p.end)
    cur.flags = cur.flags + ["principal_from_current_debt"]
    if cur.value is not None and cur.status == Status.OK and not cur.formula.startswith("not reported"):
        cur.status = Status.ESTIMATED
    return cur


def _fccr(ctx: Context, p: Period) -> Metric:
    cfg = ctx.cfg
    eb, cx, intr, prin = inputs.ebitda(ctx, p), inputs.capex(ctx, p), inputs.interest(ctx, p), _principal(ctx, p)
    num_parts, den_parts = {"ebitda": eb, "capex": cx}, {"interest": intr, "principal": prin}
    num_f, den_f = "ebitda - capex", "interest + principal"
    if cfg.fccr_deduct_taxes:
        num_parts["taxes_paid"] = ctx.cal.flow("taxes_paid", p)
        num_f += " - taxes_paid"
    if cfg.fccr_deduct_distributions:
        num_parts["distributions"] = inputs.distributions(ctx, p)
        num_f += " - distributions"
    if cfg.leases_in_fixed_charges:
        den_parts["operating_lease_cost"] = ctx.cal.flow("op_lease_cost", p)
        den_f += " + operating_lease_cost"
    nv = [m.value for m in num_parts.values()]
    dv = [m.value for m in den_parts.values()]
    num = combine(None if None in nv else nv[0] - sum(nv[1:]), num_parts, unit="usd", formula=num_f)
    den = combine(None if None in dv else sum(dv), den_parts, unit="usd", formula=den_f)
    r = ratio(num, den, unit="x", formula=f"({num_f}) / ({den_f})", num_name="numerator", den_name="fixed_charges")
    r.inputs = {**{k: m.value for k, m in num_parts.items()}, **{k: m.value for k, m in den_parts.items()}}
    if r.status <= Status.ESTIMATED:
        r.status = Status.ESTIMATED
    r.flags.append(PROXY_FLAG)
    return r


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    out = {"fccr": {}, "fccr_reference": {}}
    for p in ctx.columns:
        out["fccr"][p.key] = na("x", "fccr") if ctx.kind == "financial" else _fccr(ctx, p)
    out["fccr_reference"][ctx.headline.key] = Metric(ctx.cfg.fccr_reference, "x", Status.OK, "config",
                                          flags=["screening_only"])
    return out
