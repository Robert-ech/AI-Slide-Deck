"""Chart-ready lists. Charts loop over these; missing points keep their status (draw a gap, not a zero)."""
from .context import Context
from .metrics.debt_composition import bars as debt_bars
from .result import Status


def _v(metrics, name, key):
    m = metrics.get(name, {}).get(key)
    return (m.value, m.status) if m else (None, Status.UNAVAILABLE)


def _point(metrics, key, end, fields: dict[str, str]) -> dict:
    pt, worst = {"label": key, "period_end": end}, Status.OK
    for out_name, metric_name in fields.items():
        v, st = _v(metrics, metric_name, key)
        pt[out_name] = v
        worst = max(worst, st)
    pt["status"] = str(worst)
    return pt


def build(ctx: Context, metrics: dict) -> dict:
    annual = [{"label": p.key, "period_end": p.end, "value": metrics["revenue"][p.key].value,
               "yoy": metrics["revenue_yoy"][p.key].value, "status": str(metrics["revenue"][p.key].status)}
              for p in ctx.trend]
    margin = [_point(metrics, p.key, p.end, {"gross": "gross_margin", "operating": "operating_margin",
                                             "net": "net_margin", "ebitda": "ebitda_margin"}) for p in ctx.trend]
    lev = [_point(metrics, p.key, p.end, {"gross_leverage": "gross_leverage", "net_leverage": "net_leverage",
                                          "total_funded_debt": "total_funded_debt", "ebitda": "ebitda"})
           for p in ctx.trend]
    mats = [{"label": k, "value": m.value, "status": str(m.status)} for k, m in metrics.get("maturities", {}).items()]
    wc = [_point(metrics, p.key, p.end, {"dio": "dio", "dso": "dso", "dpo": "dpo", "ccc": "ccc"})
          for p in ctx.trend + (ctx.cal.quarters[-8:] if ctx.cfg.quarterly_working_capital else [])]
    quarterly = [{"label": k, "period_end": next((q.end for q in ctx.cal.quarters if q.key == k), None),
                  "value": m.value, "status": str(m.status)} for k, m in metrics.get("quarterly_revenue", {}).items()]
    return {"annual_revenue": annual, "quarterly_revenue": quarterly, "margin_trend": margin, "leverage_by_year": lev,
            "maturities": mats, "working_capital_days": wc,
            "debt_composition": debt_bars(ctx)}
