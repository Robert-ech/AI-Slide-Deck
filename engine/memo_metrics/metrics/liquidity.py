from .. import inputs
from ..context import Context
from ..result import Metric, combine, ratio


def compute(ctx: Context) -> dict[str, dict[str, Metric]]:
    out = {"cash": {}, "current_ratio": {}, "quick_ratio": {}}
    for p in ctx.columns:
        on = p.end
        ca, cl = ctx.cal.balance("current_assets", on), ctx.cal.balance("current_liabilities", on)
        inv = inputs._optional_balance(ctx, "inventory", on)
        out["cash"][p.key] = inputs.cash(ctx, p)
        out["current_ratio"][p.key] = ratio(ca, cl, unit="x", formula="current_assets / current_liabilities",
                                            num_name="current_assets", den_name="current_liabilities")
        quick_num = combine(None if None in (ca.value, inv.value) else ca.value - inv.value,
                            {"current_assets": ca, "inventory": inv}, unit="usd", formula="current_assets - inventory")
        q = ratio(quick_num, cl, unit="x", formula="(current_assets - inventory) / current_liabilities",
                  num_name="current_assets_less_inventory", den_name="current_liabilities")
        out["quick_ratio"][p.key] = q
    return out
