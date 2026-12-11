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
# what a block is called when no instrument name says what it is: the filing's own tag
CONCEPT_LABELS = {"UnsecuredDebt": "Unsecured debt", "SecuredDebt": "Secured debt", "SeniorNotes": "Senior notes",
                  "SubordinatedDebt": "Subordinated debt", "ConvertibleNotesPayable": "Convertible notes",
                  "LineOfCredit": "Line of credit", "LongTermLineOfCredit": "Line of credit",
                  "ShortTermBorrowings": "Short-term borrowings"}
# carrying-value adjustments some filers tag beside their notes (Walmart: "deferred loan costs, discounts,
# fair value hedges"); notes are listed at principal, total debt is after these
ADJUSTMENT_RE = re.compile(r"discount|issuancecost|deferredloancost|deferredfinancingcost|fairvaluehedge|unamortized",
                           re.I)
# the 10-K principal maturity schedule (same buckets as metrics/debt.py); an implied carrying adjustment is
# allowed only up to this share of total debt
MATURITY_BUCKETS = ("maturity_y1", "maturity_y2", "maturity_y3", "maturity_y4", "maturity_y5", "maturity_after_y5")
IMPLIED_MAX = 0.20
# parts of total funded debt that filers report on the balance sheet but rarely tag per instrument
UNTAGGED_INPUTS = {"short_term_borrowings": "Short-term borrowings", "operating_lease_liability": "Operating lease liabilities"}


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


def _is_usd(unit) -> bool:
    """USD facts. Pulls made before units were read from the XBRL file kept the filer's unit id ("u_usd", Microsoft)."""
    return bool(re.fullmatch(r"(u_?|unit_?|iso4217_?)?usd", str(unit or ""), re.I))


def _instrument_axis(dims: dict) -> str | None:
    return next((a for a in INSTRUMENT_AXES if a in dims), None)


def _balances(rows: list[dict], on: str) -> dict:
    """(group_key, member) -> chosen fact at date `on`: latest-filed 10-K first, then concept order.
    The group key is the other dimensions; the axis the member sits on is kept in the fact as "_axis"."""
    best = {}
    for r in rows:
        if r.get("instant") != on or r["concept"] not in BALANCE_CONCEPTS or not _is_usd(r.get("unit")) \
                or not str(r.get("form", "")).startswith("10-K"):
            continue
        ax = _instrument_axis(r["dims"])
        if ax is None:
            continue
        group = tuple(sorted((a, m) for a, m in r["dims"].items() if a != ax))
        key = (group, r["dims"][ax])
        rank = (r.get("filed") or "", -BALANCE_CONCEPTS.index(r["concept"]))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, {**r, "_axis": ax})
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


def line_key(group: tuple, member: str) -> str:
    """Stable id for one instrument line at one date: its other dimensions, then its member."""
    return "|".join([f"{a}={m}" for a, m in group] + [member])


def lines(rows: list[dict], on: str) -> list[dict]:
    """The instrument lines the split is built from at `on`, for a reviewer (pipeline debt_review step)."""
    return [{"id": line_key(g, m), "member": m, "axis": r["_axis"], "other_dims": dict(g), "tag": r["concept"],
             "value": r["value"]} for (g, m), r in sorted(_balances(rows, on).items())]


def _rates(rows: list[dict]) -> dict:
    out = {}
    for r in sorted((r for r in rows if r["concept"] == RATE_CONCEPT), key=lambda r: r.get("filed") or ""):
        ax = _instrument_axis(r["dims"])
        if ax:
            out[r["dims"][ax]] = r["value"]
    return out


def _group_label(group: tuple, parts: dict) -> str:
    if group:
        return " · ".join(_words(m) for _, m in group)
    kinds = {_type(m) for m in parts}
    if len(kinds) == 1 and None not in kinds:
        return kinds.pop().capitalize()
    concepts = {CONCEPT_LABELS.get(r["concept"]) for r in parts.values()}
    return concepts.pop() if len(concepts) == 1 and None not in concepts else "Other debt"


def _usd(v: float) -> str:
    return f"${v / 1e9:,.2f}B" if abs(v) >= 1e9 else f"${v / 1e6:,.0f}M"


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
        # a $0 facility stays listed but does not name the block (Walmart FY2024: $0 line of credit beside $40B notes)
        label = _group_label(g, {m: r for m, r in parts.items() if r["value"]} or parts)
        seniority, secured = _seniority(" ".join([label] + aggregates + [m for _, m in g]))
        instruments = sorted(({"name": instrument_name(m, rates.get(m)), "member": m, "line": line_key(g, m), "value": r["value"],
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


def _untagged(tf_inputs: dict, facts: dict) -> list[dict]:
    """Blocks for parts of total funded debt that no instrument tag covers (e.g. commercial paper in short-term
    borrowings). Skipped when the filing already tags short-term debt per instrument."""
    tagged_short = any(r["_axis"] == "ShortTermDebtTypeAxis" or "commercialpaper" in m.lower() for (_, m), r in facts.items())
    return [{"name": name, "seniority": None, "secured": None, "value": tf_inputs[k], "instruments": [], "accn": None,
             "kind": "untagged"}
            for k, name in UNTAGGED_INPUTS.items()
            if (tf_inputs.get(k) or 0) > 0 and not (k == "short_term_borrowings" and tagged_short)]


def _adjustments(rows: list[dict], on: str) -> list[dict]:
    """Tagged carrying-value adjustments at `on` (latest 10-K), largest first."""
    best = {}
    for r in rows:
        if r.get("instant") == on and _is_usd(r.get("unit")) and str(r.get("form", "")).startswith("10-K") \
                and ADJUSTMENT_RE.search(r["concept"]) and r.get("value"):
            if r["concept"] not in best or (r.get("filed") or "") > (best[r["concept"]].get("filed") or ""):
                best[r["concept"]] = r
    return sorted(best.values(), key=lambda r: -abs(r["value"]))


def _views(facts: dict) -> list[tuple[frozenset, int]]:
    """Ways to read the facts. A group whose members sit on two axes (Walmart: by currency on DebtInstrumentAxis
    and one "unsecured debt" line on LongtermDebtTypeAxis) reports the same debt twice: keep one axis.
    Returns (excluded (group, axis) pairs, members left), all axes first, then the most detailed single views."""
    axes: dict[tuple, dict[str, int]] = {}
    for (g, _), r in facts.items():
        if r["value"]:
            axes.setdefault(g, {}).setdefault(r["_axis"], 0)
            axes[g][r["_axis"]] += 1
    n = sum(1 for r in facts.values() if r["value"])
    out = [(frozenset(), n)]
    for g, by_axis in axes.items():
        if len(by_axis) > 1:
            for keep in by_axis:
                drop = frozenset((g, a) for a in by_axis if a != keep)
                out.append((drop, n - sum(by_axis[a] for a in by_axis if a != keep)))
    return sorted(out, key=lambda v: (len(v[0]) > 0, -v[1]))


def _best_split(facts: dict, rates: dict, total: float, tol: float, untagged: list[dict],
                adjustments: list[dict]) -> tuple[list[dict], list[str]]:
    """The plain split if it adds up; otherwise the first, least-changed reading that does. Each change is tried
    only to make the split add up and kept only if it then does; `how` says which were used.
    Order: plain; + untagged balance-sheet lines; + a tagged carrying adjustment; tranche rule; one axis per group."""
    def adds_up(blocks):
        return abs(total - sum(b["value"] for b in blocks)) <= tol * abs(total)

    first = None
    for drop, _ in _views(facts):
        groups: dict[tuple, dict[str, dict]] = {}
        for (g, member), r in facts.items():
            if (g, r["_axis"]) not in drop:
                groups.setdefault(g, {})[member] = r
        for drop_parts in (False, True):
            base = _blocks(groups, rates, drop_parts)
            if first is None:
                first = base
            how = (["one reading per group (the same debt was tagged two ways)"] if drop else []) + \
                  (["a tranche reported inside a larger note counted once"] if drop_parts else [])
            for extra in ([], untagged) if untagged else ([],):
                for adj in [None] + adjustments[:2]:
                    for sign in ((-1, 1) if adj else (0,)):
                        trial = base + extra
                        if adj:
                            trial = trial + [{"name": ("Less: " if sign < 0 else "Plus: ") + "discounts, issuance costs & hedges",
                                              "seniority": None, "secured": None, "value": sign * abs(adj["value"]),
                                              "instruments": [], "accn": adj.get("accn"), "kind": "adjustment"}]
                        if adds_up(trial):
                            return trial, how + ([f"{', '.join(b['name'].lower() for b in extra)} added from the balance sheet"]
                                                 if extra else []) + (["carrying-value adjustment tagged in the 10-K applied"]
                                                                      if adj else [])
    return first or [], []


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

        tf = inputs.total_funded_debt(ctx, p)
        untagged, adjustments = _untagged(tf.inputs, facts), _adjustments(rows, on)
        blocks, how = _best_split(facts, rates, total, tol, untagged, adjustments)
        review = ctx.store.debt_review.get(on) or {}
        flagged = {line_key(g, m) for g, m in facts} & set(review.get("exclude") or [])
        if flagged:
            # a model read the same lines and named some as double counts; drop them only if the split then adds up
            applied = False
            if abs(total - sum(b["value"] for b in blocks)) > tol * abs(total):
                kept = {k: r for k, r in facts.items() if line_key(*k) not in flagged}
                alt, alt_how = _best_split(kept, rates, total, tol, untagged, adjustments)
                if alt and abs(total - sum(b["value"] for b in alt)) <= tol * abs(total):
                    blocks, how, applied = alt, alt_how + ["lines the model check named as double counts removed"], True
            used = {i.get("line") for b in blocks for i in b["instruments"]}
            adds = abs(total - sum(b["value"] for b in blocks)) <= tol * abs(total)
            bar["review"] = {"flagged": [{"line": k, **(review.get("why") or {}).get(k, {})} for k in sorted(flagged)],
                             "applied": applied,
                             "agrees": adds and not (flagged & used),
                             "note": "removed: the split then matches total debt" if applied else
                                     "agrees with the split: these lines are already left out" if adds and not (flagged & used) else
                                     "not applied: the split already matches total debt" if adds else
                                     "not applied: removing them does not make the split match total debt"}
        classified = sum(b["value"] for b in blocks)
        bar["classified_sum"] = classified
        gap = total - classified
        if abs(gap) > tol * abs(total):
            # Notes are tagged at principal, total debt is the carrying amount. When the filer does not tag the
            # difference (Microsoft: discounts, issuance costs and the premium from its 2017 debt exchange), but the
            # instrument principal equals the 10-K maturity schedule, the difference can only be those carrying
            # adjustments: show it as an implied "Less:" line instead of leaving the year unsplit.
            schedule = [ctx.cal.balance(b, on).value for b in MATURITY_BUCKETS]
            principal = sum(v for v in schedule if v is not None) if any(v is not None for v in schedule) else None
            # carrying below principal only: debt above principal is usually untagged borrowings (commercial paper),
            # not a premium, so a positive gap stays unsplit
            if (principal and gap < 0 and abs(classified - principal) <= tol * principal and -gap <= IMPLIED_MAX * abs(total)
                    and not any(b.get("kind") == "adjustment" for b in blocks)):
                blocks = blocks + [{"name": "Less: discounts, premiums & issuance costs (implied)",
                                    "seniority": None, "secured": None, "value": gap, "instruments": [], "accn": None,
                                    "kind": "adjustment"}]
                how = how + [f"instrument principal {_usd(classified)} equals the 10-K maturity schedule, so the "
                             f"{_usd(abs(gap))} difference to total debt is carrying-value adjustments (implied, not tagged)"]
                bar["principal"] = classified
                bar["classified_sum"] = classified + gap
                gap = 0.0
        if abs(gap) > tol * abs(total):
            _unsplit(bar, total, f"instrument balances add up to {_usd(classified)}, not total funded debt {_usd(total)}")
            continue
        if how:
            bar["adjusted"] = how
        order = {"senior": 0, None: 1, "junior": 2}
        blocks.sort(key=lambda b: (b.get("kind") is not None, b.get("kind") == "adjustment", order[b["seniority"]], -b["value"]))
        if gap > ONE_M / 2:
            blocks.append({"name": "Not classified", "seniority": None, "secured": None, "value": gap,
                           "instruments": [], "accn": None})
        bar["segments"] = blocks
    return out
