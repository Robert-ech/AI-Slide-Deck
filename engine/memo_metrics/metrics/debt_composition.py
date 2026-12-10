"""Stacked debt bar per fiscal year: blocks = the groups the 10-K XBRL itself uses (spec 2026-11-22).
Seniority only where the filing's own names say so; blocks must add up to total funded debt."""
import re

from .. import inputs
from ..context import Context

INSTRUMENT_AXES = ("DebtInstrumentAxis", "LongtermDebtTypeAxis", "ShortTermDebtTypeAxis", "CreditFacilityAxis")
BALANCE_CONCEPTS = ("LongTermDebt", "DebtLongtermAndShorttermCombinedAmount", "DebtInstrumentCarryingAmount",
                    "LongTermDebtNoncurrent", "LineOfCredit", "LongTermLineOfCredit", "ShortTermBorrowings",
                    "SeniorNotes", "SecuredDebt", "UnsecuredDebt", "SubordinatedDebt", "ConvertibleNotesPayable")
RATE_CONCEPT = "DebtInstrumentInterestRateStatedPercentage"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
TYPES = (("subordinated", "subordinated notes"), ("convertible", "convertible notes"), ("debenture", "debentures"),
         ("termloan", "term loan"), ("revolving", "revolving credit facility"), ("lineofcredit", "line of credit"),
         ("commercialpaper", "commercial paper"), ("note", "notes"), ("bond", "bonds"))
ONE_M = 1_000_000


def _words(member: str) -> str:
    s = re.sub(r"Member$", "", member)
    s = re.sub(r"^A(?=\d)", "", s)
    s = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z])", " ", s)
    return s[:1].upper() + s[1:].lower() if s else s


def _type(member: str) -> str | None:
    low = member.lower()
    return next((label for key, label in TYPES if key in low), None)


def _due(member: str) -> str | None:
    m = re.search(r"[Dd]ue(" + "|".join(MONTHS) + r")?(\d{4})", member)
    return None if not m else (f"{m.group(1)[:3]} {m.group(2)}" if m.group(1) else m.group(2))


def instrument_name(member: str, rate: float | None) -> str:
    kind, due = _type(member), _due(member)
    if kind is None:
        return _words(member)
    parts = ([f"{rate * 100:.3f}".rstrip("0").rstrip(".") + "%"] if rate is not None else []) + [kind]
    return " ".join(parts) + (f" due {due}" if due else "")


def _seniority(text: str) -> tuple[str | None, str | None]:
    low = text.lower()
    seniority = "junior" if ("subordinat" in low or "junior" in low) else ("senior" if "senior" in low else None)
    secured = "unsecured" if "unsecured" in low else ("secured" if "secured" in low else None)
    return seniority, secured


def _instrument_axis(dims: dict) -> str | None:
    return next((a for a in INSTRUMENT_AXES if a in dims), None)


def _balances(rows: list[dict], on: str) -> dict:
    """(group_key, member) -> chosen fact at date `on`: latest-filed 10-K first, then concept order."""
    best = {}
    for r in rows:
        if r.get("instant") != on or r["concept"] not in BALANCE_CONCEPTS or r.get("unit") != "usd" \
                or not str(r.get("form", "")).startswith("10-K"):
            continue
        ax = _instrument_axis(r["dims"])
        if ax is None:
            continue
        group = tuple(sorted((a, m) for a, m in r["dims"].items() if a != ax))
        key = (group, r["dims"][ax])
        rank = (r.get("filed") or "", -BALANCE_CONCEPTS.index(r["concept"]))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, r)
    return {k: v[1] for k, v in best.items()}


def _is_subtotal(member: str, members: dict) -> bool:
    """A member whose name starts the names of others and equals their sum is their subtotal, not more debt
    (Walmart: DenominatedUSDollar = DenominatedUSDollarwithFixedRate + DenominatedUSDollarwithVariableRate)."""
    stem = re.sub(r"Member$", "", member)
    parts = [r["value"] for k, r in members.items() if k != member and k.startswith(stem)]
    return bool(parts) and abs(members[member]["value"] - sum(parts)) <= ONE_M


def _is_part(member: str, members: dict) -> bool:
    """A member whose name extends another member's name and is smaller than it is one tranche reported inside
    that member, not more debt (Alphabet: A2025USDNotesFloatingRateDueIn2028 $0.5B sits inside A2025USDNotes
    $22.5B). Only applied when counting it separately leaves the split not adding up (see bars)."""
    value = members[member]["value"]
    return any(k != member and member.startswith(re.sub(r"Member$", "", k)) and value < r["value"]
               for k, r in members.items())


def _rates(rows: list[dict]) -> dict:
    out = {}
    for r in sorted((r for r in rows if r["concept"] == RATE_CONCEPT), key=lambda r: r.get("filed") or ""):
        ax = _instrument_axis(r["dims"])
        if ax:
            out[r["dims"][ax]] = r["value"]
    return out


def _group_label(group: tuple, members: list[str]) -> str:
    if group:
        return " · ".join(_words(m) for _, m in group)
    kinds = {_type(m) for m in members} - {None}
    return kinds.pop().capitalize() if len(kinds) == 1 else "Other debt"


def _unsplit(bar: dict, total, reason: str) -> dict:
    bar.update(status="unavailable", reason=reason,
               segments=[] if not total else [{"name": "Not split", "seniority": None, "secured": None,
                                                "value": total, "instruments": [], "accn": None}])
    return bar


def _blocks(groups: dict, rates: dict, drop_parts: bool) -> list[dict]:
    blocks = []
    for g, members in groups.items():
        aggregates = [m for m, r in members.items() if (len(members) >= 3 and
                      abs(r["value"] - sum(o["value"] for k, o in members.items() if k != m)) <= ONE_M)
                      or _is_subtotal(m, members)]
        parts = {m: r for m, r in members.items() if m not in aggregates}
        if drop_parts:
            parts = {m: r for m, r in parts.items() if not _is_part(m, parts)}
        if not parts:   # e.g. every instrument is 0 (notes not yet issued): each "totals" the others
            continue
        value = sum(r["value"] for r in parts.values())
        label = _group_label(g, list(parts))
        seniority, secured = _seniority(" ".join([label] + aggregates + [m for _, m in g]))
        instruments = sorted(({"name": instrument_name(m, rates.get(m)), "member": m, "value": r["value"],
                               "rate": rates.get(m), "maturity": _due(m), "tag": r["concept"], "accn": r["accn"]}
                              for m, r in parts.items()), key=lambda i: -i["value"])
        blocks.append({"name": label, "seniority": seniority, "secured": secured, "value": value,
                       "instruments": instruments,
                       "accn": max(parts.values(), key=lambda r: r.get("filed") or "")["accn"]})

    # a whole group that just totals other groups (e.g. a debt-type summary row) is an aggregate too
    for b in list(blocks):
        others = [o for o in blocks if o is not b]
        if len(others) >= 2 and abs(b["value"] - sum(o["value"] for o in others)) <= ONE_M:
            blocks.remove(b)
    return [b for b in blocks if b["value"] != 0]


def bars(ctx: Context) -> list[dict]:
    rows = ctx.store.debt_instruments
    rates = _rates(rows or [])
    tol = ctx.cfg.debt_split_tolerance
    out = []
    for p in ctx.columns:
        on = ctx.balance_date(p)
        total = inputs.total_funded_debt(ctx, p).value if on else None
        bar = {"label": p.key, "period_end": on, "total": total, "status": "ok", "reason": None, "segments": []}
        out.append(bar)
        if total is None:
            _unsplit(bar, None, "total funded debt not available")
            continue
        if total == 0:
            continue
        if rows is None:
            _unsplit(bar, total, "per-instrument debt not in the input (re-run the pull to fetch the 10-K XBRL)")
            continue
        facts = _balances(rows, on)
        if not facts:
            _unsplit(bar, total, f"no instrument-level debt tags in the 10-K XBRL at {on}")
            continue

        groups: dict[tuple, dict[str, dict]] = {}
        for (g, member), r in facts.items():
            groups.setdefault(g, {})[member] = r
        blocks = _blocks(groups, rates, drop_parts=False)
        if abs(total - sum(b["value"] for b in blocks)) > tol * abs(total):
            # try again treating tranches named inside a larger instrument as part of it; keep only if that adds up
            alt = _blocks(groups, rates, drop_parts=True)
            if abs(total - sum(b["value"] for b in alt)) <= tol * abs(total):
                blocks = alt
        classified = sum(b["value"] for b in blocks)
        bar["classified_sum"] = classified
        gap = total - classified
        if abs(gap) > tol * abs(total):
            _unsplit(bar, total, f"instrument balances add up to {classified:,.0f}, not total funded debt {total:,.0f}")
            continue
        order = {"senior": 0, None: 1, "junior": 2}
        blocks.sort(key=lambda b: (order[b["seniority"]], -b["value"]))
        if gap > ONE_M / 2:
            blocks.append({"name": "Not classified", "seniority": None, "secured": None, "value": gap,
                           "instruments": [], "accn": None})
        bar["segments"] = blocks
    return out
