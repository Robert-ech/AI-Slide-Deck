from .. import inputs
from ..context import Context
from ..result import Metric, Status, combine, missing, ratio
from . import na, prior

BUCKETS = ("maturity_y1", "maturity_y2", "maturity_y3", "maturity_y4", "maturity_y5", "maturity_after_y5")


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    cal = ctx.cal
    out = {"maturities": {}, "largest_maturity": {}, "peak_2y_window_share": {}, "implied_interest_rate": {},
           "cash_to_debt": {}}
    if ctx.kind == "financial":  # debt is not_applicable for banks/insurers, so are ratios built on it
        for p in ctx.columns:
            out["cash_to_debt"][p.key] = na("fraction", "cash / total_funded_debt")
        out["implied_interest_rate"][ctx.headline.key] = na("fraction", "interest / average total_funded_debt")
        return out
    for p in ctx.columns:
        out["cash_to_debt"][p.key] = ratio(inputs.cash(ctx, p), inputs.total_funded_debt(ctx, p), unit="fraction",
                                           formula="cash / total_funded_debt", num_name="cash",
                                           den_name="total_funded_debt")
    if not cal.fiscal_years:
        return out
    fy = cal.fiscal_years[-1]
    n = int(fy.key[2:])
    labels = [f"FY{n + i}" for i in range(1, 6)] + [f"After FY{n + 5}"]
    reported = [cal.balance(b, fy.end) for b in BUCKETS]
    if any(m.value is not None for m in reported):
        debt_now = inputs.total_funded_debt(ctx, fy).value
        tagged = sum(m.value for m in reported if m.value is not None)
        reconciles = bool(debt_now) and abs(tagged - debt_now) <= ctx.cfg.maturity_tolerance * debt_now
        for label, b, m in zip(labels, BUCKETS, reported):
            if m.value is not None:
                out["maturities"][label] = m
            elif reconciles:   # the tagged years already account for all the debt: an untagged bucket is empty
                out["maturities"][label] = inputs._optional_balance(ctx, b, fy.end)
            else:
                out["maturities"][label] = missing(
                    "usd", "reported", f"{label} bucket not tagged; tagged years cover ${tagged / 1e6:,.0f}m of "
                    f"${(debt_now or 0) / 1e6:,.0f}m total funded debt")
        vals = [(lbl, m) for lbl, m in out["maturities"].items() if m.value is not None]
        lbl, big = max(vals, key=lambda x: x[1].value)
        out["largest_maturity"][fy.key] = combine(big.value, {lbl: big}, unit="usd", formula=f"largest bucket ({lbl})")
        debt = inputs.total_funded_debt(ctx, fy)
        yearly = [(lbl, out["maturities"][lbl]) for lbl in labels[:5]]
        best = max(zip(yearly, yearly[1:]), key=lambda w: (w[0][1].value or 0) + (w[1][1].value or 0))
        (l1, m1), (l2, m2) = best
        s = combine(None if None in (m1.value, m2.value) else m1.value + m2.value, {l1: m1, l2: m2}, unit="usd",
                    formula=f"{l1} + {l2}")
        share = ratio(s, debt, unit="fraction", formula=f"({l1} + {l2}) / total_funded_debt",
                      num_name=f"{l1}+{l2}", den_name="total_funded_debt")
        out["peak_2y_window_share"][fy.key] = share
    else:
        for label in labels:
            out["maturities"][label] = missing("usd", "reported", f"no maturity schedule tagged at {fy.end}")

    hp = ctx.headline
    intr, close = inputs.interest(ctx, hp), inputs.total_funded_debt(ctx, hp)
    fy_match = next((f for f in cal.fiscal_years if f.end == hp.end), None)
    pp = cal.prior_year(fy_match) if fy_match else prior(ctx, hp)
    opening = inputs.total_funded_debt(ctx, pp) if pp else missing("usd", "", "no opening debt a year earlier")
    avg = combine(None if None in (opening.value, close.value) else (opening.value + close.value) / 2,
                  {"opening_debt": opening, "closing_debt": close}, unit="usd", formula="(opening + closing) / 2")
    r = ratio(intr, avg, unit="fraction", formula="interest / average total_funded_debt", num_name="interest",
              den_name="average_debt")
    r.flags.append("not_contractual_coupon")
    out["implied_interest_rate"][hp.key] = r
    return out
