from ..context import Context
from ..result import Metric, combine, missing, ratio
from . import growth, prior, review_if, table_periods


def latest_10q_quarter(ctx: Context):
    """The most recent quarter, if it was filed on a 10-Q (i.e. ends after the last fiscal year)."""
    qs = [q for q in ctx.cal.quarters if q.end]
    if not qs or not ctx.cal.fiscal_years or qs[-1].end <= ctx.cal.fiscal_years[-1].end:
        return None
    return qs[-1]


QUARTERS_SHOWN = 8


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    cal, cfg = ctx.cal, ctx.cfg
    out = {"revenue": {}, "revenue_yoy": {}, "revenue_cagr_3y": {}}
    periods = table_periods(ctx)  # 10-K years only; quarters are not compared (Ashley)
    for p in periods:
        cur = cal.flow("revenue", p)
        out["revenue"][p.key] = cur
        pp = prior(ctx, p)
        if pp is None:
            out["revenue_yoy"][p.key] = missing("fraction", "revenue / prior-year revenue - 1",
                                                f"no prior-year period for {p.key}")
            continue
        g = growth(cur, cal.flow("revenue", pp), "revenue / prior-year revenue - 1")
        if p.kind == "fy":
            review_if(g, abs(g.value or 0) > cfg.yoy_review)
        out["revenue_yoy"][p.key] = g

    # Latest 10-Q revenue box (Ashley: 10-Qs only for context + revenue). None if the latest filing is a 10-K.
    out["latest_quarter_revenue"], out["ytd_revenue"] = {}, {}
    lq = latest_10q_quarter(ctx)
    if lq is not None:
        out["latest_quarter_revenue"][lq.key] = cal.flow("revenue", lq)
        cum = cal._cum("revenue", lq.fy_key, lq.q)
        out["ytd_revenue"][lq.key] = (cal._m(cum) if cum else
                                      missing("usd", "year-to-date revenue", f"no year-to-date revenue for {lq.key}"))

    # Quarterly revenue for the chart beside the performance narrative (Ashley: quarterly revenue, not YoY growth).
    # The last QUARTERS_SHOWN quarters with a filed period end; Q4 is derived as annual - (Q1+Q2+Q3).
    out["quarterly_revenue"] = {q.key: cal.flow("revenue", q) for q in [q for q in cal.quarters if q.end][-QUARTERS_SHOWN:]}

    fys = cal.fiscal_years
    if fys:
        last = fys[-1]
        base = next((f for f in fys if int(f.key[2:]) == int(last.key[2:]) - 3), None)
        if base is None:
            out["revenue_cagr_3y"][last.key] = missing("fraction", "(FY / FY-3)^(1/3) - 1",
                                                       f"needs {last.key[:2]}{int(last.key[2:]) - 3} revenue")
        else:
            r = ratio(cal.flow("revenue", last), cal.flow("revenue", base), unit="fraction",
                      formula="(FY / FY-3)^(1/3) - 1", num_name=last.key, den_name=base.key)
            if r.value is not None:
                r.value = r.value ** (1 / 3) - 1
            out["revenue_cagr_3y"][last.key] = r

    return out
