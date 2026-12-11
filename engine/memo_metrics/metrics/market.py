from .. import inputs
from ..context import Context
from ..result import Metric, Status, combine, missing, ratio


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    keys = ("market_cap", "enterprise_value", "ev_to_ebitda")
    mk = ctx.store.market or {}
    price = mk.get("price")
    if price is None:
        return {k: {ctx.headline.key: missing("usd" if k != "ev_to_ebitda" else "x", k, "no share price in input")} for k in keys}
    px = Metric(float(price), "usd", Status.OK, f"price as of {mk.get('as_of')} ({mk.get('source')})")
    periods = ctx.store.periods("shares_outstanding")
    if periods:
        f = ctx.store.get("shares_outstanding", *max(periods, key=lambda p: p[1]))
        shares = Metric(f.value, "shares", Status.OK, "reported (dei)", sources=[f.accn])
        cap = combine(px.value * shares.value, {"price": px, "shares_outstanding": shares}, unit="usd",
                      formula="price x shares_outstanding")
    else:
        # Shares not tagged as one number (e.g. Nike's two share classes): use FMP's own market cap, labelled.
        quote = (ctx.store.fmp or {}).get("quote")
        fmp_cap = quote[0].get("marketCap") if isinstance(quote, list) and quote else None
        if fmp_cap is None:
            return {k: {ctx.headline.key: missing("usd" if k != "ev_to_ebitda" else "x", k, "shares outstanding not reported")}
                    for k in keys}
        cap = Metric(float(fmp_cap), "usd", Status.OK, f"FMP quote market cap as of {mk.get('as_of')}",
                     inputs={"price": px.value}, flags=["market_cap_from_fmp_quote"])
    hp = ctx.headline
    debt, cash = inputs.total_funded_debt(ctx, hp), inputs.cash(ctx, hp)
    vals = (cap.value, debt.value, cash.value)
    ev = combine(None if None in vals else cap.value + debt.value - cash.value,
                 {"market_cap": cap, "total_funded_debt": debt, "cash": cash}, unit="usd",
                 formula="market_cap + total_funded_debt - cash")
    multiple = ratio(ev, inputs.ebitda(ctx, hp), unit="x", formula=f"enterprise_value / ebitda ({hp.key})",
                     num_name="enterprise_value", den_name="ebitda")
    k = hp.key
    return {"market_cap": {k: cap}, "enterprise_value": {k: ev}, "ev_to_ebitda": {k: multiple}}
