"""Self-checks that travel with every output."""
from . import inputs
from .context import Context


def _close(a, b, tol):
    return abs(a - b) <= tol * max(abs(a), abs(b), 1)


def run(ctx: Context, metrics: dict, series: dict | None = None) -> list[dict]:
    cal, out = ctx.cal, []
    for b in (series or {}).get("debt_composition", []):
        # Only a split that is drawn needs checking; a split that does not add up is already replaced by
        # one "Not split" bar whose reason the memo shows, so it is not a failure.
        if "classified_sum" in b and b["total"] and b["status"] == "ok":
            out.append({"name": "debt_blocks_match_total", "period": b["label"],
                        "passed": _close(b["classified_sum"], b["total"], ctx.cfg.debt_split_tolerance),
                        "detail": f"debt blocks {b['classified_sum']} vs total funded debt {b['total']}"})
    for fy in cal.fiscal_years[-ctx.cfg.trend_years:]:
        qs = [q for q in cal.quarters if q.fy_key == fy.key]
        vals = [cal.flow("revenue", q).value for q in qs]
        total = cal.flow("revenue", fy).value
        if len(qs) == 4 and None not in vals and total is not None:
            out.append({"name": "quarters_sum_to_year", "period": fy.key, "passed": _close(sum(vals), total, ctx.cfg.quarter_sum_tolerance),
                        "detail": f"quarters {sum(vals)} vs annual {total}"})
    for p in ctx.columns:
        a, le = cal.balance("total_assets", p.end).value, cal.balance("liabilities_and_equity", p.end).value
        if a is not None and le is not None:
            out.append({"name": "balance_sheet_balances", "period": p.key, "passed": _close(a, le, 1e-3),
                        "detail": f"assets {a} vs liabilities+equity {le}"})
    mats = [m.value for m in metrics.get("maturities", {}).values() if m.value is not None]
    if mats and cal.fiscal_years:
        fy = cal.fiscal_years[-1]
        # The maturity schedule covers long-term debt only, so compare it with total debt less short-term
        # borrowings (e.g. commercial paper) and leases, which have no schedule.
        total = inputs.total_funded_debt(ctx, fy)
        debt = None if total.value is None else total.value - sum(
            v or 0 for k, v in total.inputs.items() if k in ("short_term_borrowings", "operating_lease_liability"))
        # the schedule is principal; when the debt split showed principal differs from the carrying amount only by
        # discounts / premiums / issuance costs (debt_composition "principal"), compare with that principal
        principal = next((b.get("principal") for b in (series or {}).get("debt_composition", [])
                          if b.get("label") == fy.key and b.get("principal")), None)
        if debt:
            ok = _close(sum(mats), debt, ctx.cfg.maturity_tolerance)
            if not ok and principal and _close(sum(mats), principal, ctx.cfg.maturity_tolerance):
                out.append({"name": "maturities_match_debt", "period": fy.key, "passed": True,
                            "detail": f"maturities {sum(mats)} vs principal {principal} (long-term debt {debt} is after "
                                      f"discounts, premiums and issuance costs)"})
            else:
                out.append({"name": "maturities_match_debt", "period": fy.key, "passed": ok,
                            "detail": f"maturities {sum(mats)} vs long-term debt {debt}"})
    ltm_rev = cal.flow("revenue", cal.ltm) if cal.ltm.end not in [f.end for f in cal.fiscal_years] else None
    if ltm_rev is not None and ltm_rev.value is not None:
        out.append({"name": "ltm_cross_check", "period": "LTM", "passed": "review" not in ltm_rev.flags,
                    "detail": ltm_rev.reason or ""})
    return out
