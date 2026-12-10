"""Building blocks shared by several metrics. Each returns a Metric; nothing is guessed."""
from .context import Context
from .periods import Period
from .result import Metric, Status, combine, missing



def operating_income(ctx: Context, p: Period) -> Metric:
    """Reported operating income; if the company has no such line (e.g. Nike reports EBIT), use
    EBIT = pre-tax income - net interest income, marked ESTIMATED. Never invented: both inputs are filed."""
    op = ctx.cal.flow("operating_income", p)
    if op.value is not None or ctx.store.ever_reported("operating_income"):
        return op
    pre, ni = ctx.cal.flow("pretax_income", p), ctx.cal.flow("net_interest_nonoperating", p)
    v = None if pre.value is None or ni.value is None else pre.value - ni.value
    m = combine(v, {"pretax_income": pre, "net_interest_income": ni}, unit="usd",
                formula="pretax_income - net_interest_income (EBIT)", extra_flags=["ebit_used_for_operating_income"])
    if m.value is not None:
        m.status = max(m.status, Status.ESTIMATED)
    elif m.reason:
        m.reason = f"operating_income not tagged; EBIT inputs incomplete ({m.reason})"
    return m


def ebitda(ctx: Context, p: Period) -> Metric:
    op, da = operating_income(ctx, p), ctx.cal.flow("da", p)
    v = None if op.value is None or da.value is None else op.value + da.value
    return combine(v, {"operating_income": op, "da": da}, unit="usd", formula="operating_income + da")


DEBT_ITEMS = ("ltd_total", "ltd_noncurrent", "ltd_current", "debt_current", "short_term_borrowings")


def _last_reported_before(ctx: Context, item: str, on: str):
    """Latest earlier balance (may be a 10-Q; used only for the flagged, estimated zero stand-in)."""
    dates = [e for s, e in ctx.store.periods(item) if s is None and e < on]
    return ctx.store.get(item, None, max(dates)) if dates else None


def _optional_balance(ctx: Context, item: str, on: str) -> Metric:
    """A component that may legitimately not exist. Nothing is assumed beyond what was filed:
    - never reported by the company -> 0, flagged (status OK)
    - last reported value before this date was 0 -> 0, flagged, ESTIMATED
    - otherwise -> UNAVAILABLE"""
    m = ctx.cal.balance(item, on)
    if m.value is not None:
        return m
    if not ctx.store.ever_reported(item):
        return Metric(0.0, "usd", Status.OK, "not reported", flags=[f"{item}_not_reported_treated_as_zero"])
    prev = _last_reported_before(ctx, item, on)
    if prev is not None and prev.value == 0:
        return Metric(0.0, "usd", Status.ESTIMATED, f"last reported {prev.end} as 0", sources=[prev.accn],
                      flags=[f"{item}_zero_at_last_report"])
    return missing("usd", "reported", f"{item} reported in other periods but not at {on}")


def total_funded_debt(ctx: Context, p: Period) -> Metric:
    on = ctx.balance_date(p)
    if on is None:
        return missing("usd", "total funded debt", "no reported balance date")
    if not any(ctx.store.ever_reported(i) for i in DEBT_ITEMS):
        return Metric(0.0, "usd", Status.OK, "no debt tags in any filing", flags=["no_debt_reported_treated_as_zero"])
    ltd = ctx.cal.balance("ltd_total", on)
    stb_included = False
    if ltd.value is not None:
        parts = {"long_term_debt": ltd}
    else:
        nc = ctx.cal.balance("ltd_noncurrent", on)
        if nc.value is None:
            return missing("usd", "long_term_debt + short_term_borrowings",
                           f"total funded debt: no long-term debt reported at {on}")
        cur = ctx.cal.balance("ltd_current", on)
        if cur.value is None:
            cur = ctx.cal.balance("debt_current", on)
            stb_included = cur.value is not None   # DebtCurrent already contains short-term borrowings
        if cur.value is None:
            cur = _optional_balance(ctx, "ltd_current", on)
        parts = {"long_term_debt_noncurrent": nc, "current_debt": cur}
    if not stb_included:
        parts["short_term_borrowings"] = _optional_balance(ctx, "short_term_borrowings", on)
    formula = " + ".join(parts)
    if ctx.cfg.leases_in_debt:
        parts["operating_lease_liability"] = ctx.cal.balance("op_lease_liability", on)
        formula += " + operating_lease_liability"
    v = None if any(m.value is None for m in parts.values()) else sum(m.value for m in parts.values())
    return combine(v, parts, unit="usd", formula=formula)


def cash(ctx: Context, p: Period) -> Metric:
    return ctx.cal.balance("cash", ctx.balance_date(p))


def net_debt(ctx: Context, p: Period) -> Metric:
    debt, c = total_funded_debt(ctx, p), cash(ctx, p)
    parts = {"total_funded_debt": debt, "cash": c}
    formula = "total_funded_debt - cash"
    if ctx.cfg.net_debt_deducts_st_investments:
        parts["st_investments"] = _optional_balance(ctx, "st_investments", ctx.balance_date(p))
        formula += " - st_investments"
    if any(m.value is None for m in parts.values()):
        return combine(None, parts, unit="usd", formula=formula)
    v = debt.value - c.value - (parts["st_investments"].value if "st_investments" in parts else 0)
    return combine(v, parts, unit="usd", formula=formula)


def interest(ctx: Context, p: Period) -> Metric:
    ie = ctx.cal.flow("interest_expense", p)
    if ie.value is not None:
        return ie
    ip = ctx.cal.flow("interest_paid", p)
    if ip.value is not None:
        ip.status = max(ip.status, Status.ESTIMATED)
        ip.flags.append("interest_paid_fallback")
        ip.formula = "interest paid (cash flow statement)"
        return ip
    return missing("usd", "interest expense", f"no interest expense or interest paid reported for {p.key}")


def capex(ctx: Context, p: Period) -> Metric:
    return ctx.cal.flow("capex", p)


def fcf(ctx: Context, p: Period) -> Metric:
    cfo, cx = ctx.cal.flow("cfo", p), capex(ctx, p)
    v = None if cfo.value is None or cx.value is None else cfo.value - cx.value
    return combine(v, {"cfo": cfo, "capex": cx}, unit="usd", formula="cfo - capex")


def _optional_flow(ctx: Context, item: str, p: Period) -> Metric:
    m = ctx.cal.flow(item, p)
    if m.value is None and not ctx.store.ever_reported(item):
        return Metric(0.0, "usd", Status.OK, "not reported", flags=["not_reported_treated_as_zero"])
    if m.value is None:
        m.reason = f"{item} reported in other periods but not for {p.key}"
    return m


def distributions(ctx: Context, p: Period) -> Metric:
    d, b = _optional_flow(ctx, "dividends", p), _optional_flow(ctx, "buybacks", p)
    v = None if d.value is None or b.value is None else d.value + b.value
    return combine(v, {"dividends": d, "buybacks": b}, unit="usd", formula="dividends + buybacks")
