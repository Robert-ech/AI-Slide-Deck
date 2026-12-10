"""Fiscal calendar: fiscal years, single quarters, LTM, and the flow/balance values for each.
Derivations use only filed numbers (Q4 = year - 9 months; YTD differences). Nothing is estimated:
a period missing any input is UNAVAILABLE."""
from dataclasses import dataclass
from datetime import date, timedelta

from .config import CASH_FLOW_ITEMS, PROXY_TAGS, Config
from .facts import UNIT_OF, Fact, FactStore
from .result import Metric, Status, missing


def days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def kind(start: str | None, end: str) -> str | None:
    if start is None:
        return None
    d = days(start, end)
    if 350 <= d <= 380:
        return "annual"
    if 80 <= d <= 100:
        return "quarter"
    if 170 <= d <= 200:
        return "ytd6"
    if 260 <= d <= 290:
        return "ytd9"
    return None


START_TOL = 3  # days a reported period start may differ from the fiscal-year start


def _nice(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.day} {x.strftime('%b %Y')}"


def _next_day(d: str) -> str:
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


@dataclass(frozen=True)
class Period:
    key: str            # "FY2025", "Q3 FY26", "LTM"
    label: str          # display label
    start: str | None
    end: str | None     # None only for a quarter whose 10-Q is missing
    kind: str           # "fy" | "q" | "ltm"
    fy_key: str
    q: int | None = None


class Calendar:
    def __init__(self, store: FactStore, cfg: Config = Config()):
        self.store, self.cfg = store, cfg
        self.fiscal_years = self._fiscal_years()
        self._fy_by_key = {p.key: p for p in self.fiscal_years}
        self.quarters = self._quarters()
        self.ltm = self._ltm()

    # ------------------------------------------------------------------ periods
    def _fiscal_years(self) -> list[Period]:
        ends: dict[str, str] = {}
        for s, e in self.store.periods("revenue"):
            if kind(s, e) == "annual":
                f = self.store.get("revenue", s, e)
                if e not in ends or f.filed > self.store.get("revenue", ends[e], e).filed:
                    ends[e] = s
        # Label anchor: the company's own fiscal-year number on its latest 10-K. Older years count back
        # by elapsed years (robust to 53-week years and to inconsistent filing_fy on old filings).
        tenk = [f for f in self.store.facts("revenue") if f.form.startswith("10-K") and f.start
                and kind(f.start, f.end) == "annual" and f.filing_fy is not None]
        out = []
        if not ends:
            return out
        last_end = max(ends)
        own = [f for f in tenk if f.end == last_end]
        anchor = min(own, key=lambda f: f.filed).filing_fy if own else int(last_end[:4])
        for e in sorted(ends):
            n = anchor - round(days(e, last_end) / 365.25)
            out.append(Period(f"FY{n}", f"FY{n} (ended {_nice(e)})", ends[e], e, "fy", f"FY{n}"))
        return out

    def _interim_ends(self, fy_start: str, fy_end: str | None) -> set[str]:
        ends = set()
        for s, e in self.store.periods("revenue"):
            if e <= fy_start or (fy_end and e >= fy_end):
                continue
            k = kind(s, e)
            if (k == "quarter" and days(fy_start, s) >= -START_TOL) or (k in ("ytd6", "ytd9") and abs(days(fy_start, s)) <= START_TOL):
                ends.add(e)
        return ends

    def _quarters(self) -> list[Period]:
        out = []
        years = [(p.key, p.start, p.end) for p in self.fiscal_years]
        if self.fiscal_years:  # the fiscal year in progress after the last 10-K
            last = self.fiscal_years[-1]
            n = int(last.key[2:]) + 1
            years.append((f"FY{n}", _next_day(last.end), None))
        for fy_key, fy_start, fy_end in years:
            yy = fy_key[-2:]
            by_q: dict[int, str] = {}
            for e in self._interim_ends(fy_start, fy_end):
                by_q[min(3, max(1, round(days(fy_start, e) / 91.3)))] = e
            if fy_end:
                by_q[4] = fy_end
            if not by_q:
                continue
            last_q = max(by_q)
            prev_end = None
            for i in range(1, last_q + 1):
                e = by_q.get(i)
                start = fy_start if i == 1 else (_next_day(prev_end) if prev_end else None)
                out.append(Period(f"Q{i} FY{yy}", f"Q{i} FY{yy}", start, e, "q", fy_key, i))
                prev_end = e
        return out

    def _ltm(self) -> Period:
        dates = [e for s, e in self.store.periods("current_assets")] or [p.end for p in self.quarters if p.end]
        if not dates:  # e.g. a bank with no revenue or current-assets tags: every flow is unavailable
            return Period("LTM", "LTM (no reported periods)", None, None, "ltm", "")
        end = max(dates)
        fy = next((p for p in self.fiscal_years if p.end == end), None)
        if fy:
            return Period("LTM", f"LTM to {_nice(end)}", fy.start, end, "ltm", fy.key)
        qp = next((p for p in self.quarters if p.end == end), None)
        return Period("LTM", f"LTM to {_nice(end)}", None, end, "ltm", qp.fy_key if qp else "")

    # ------------------------------------------------------------------ lookups
    def fy(self, key: str) -> Period | None:
        return self._fy_by_key.get(key)

    def _fy_start(self, fy_key: str) -> str | None:
        p = self._fy_by_key.get(fy_key)
        if p:
            return p.start
        q1 = next((q for q in self.quarters if q.fy_key == fy_key and q.q == 1), None)
        return q1.start if q1 else None

    def prior_year(self, period: Period) -> Period | None:
        if period.kind == "fy":
            i = self.fiscal_years.index(period)
            return self.fiscal_years[i - 1] if i > 0 else None
        if period.kind == "q":
            prev_fy = f"FY{int(period.fy_key[2:]) - 1}"
            return next((q for q in self.quarters if q.fy_key == prev_fy and q.q == period.q), None)
        return None

    @staticmethod
    def _proxy(facts) -> tuple[Status, list[str]]:
        flags = list(dict.fromkeys(PROXY_TAGS[f.tag] for f in facts if f.tag in PROXY_TAGS))
        return (Status.ESTIMATED if flags else Status.OK), flags

    def _m(self, f: Fact, unit="usd") -> Metric:
        st, flags = self._proxy([f])
        return Metric(f.value, unit, st, f"reported ({f.tag})", {}, [f.accn], flags, None)

    def _find(self, item: str, start: str | None, end: str | None, want: str) -> Fact | None:
        if end is None:
            return None
        if start is not None:
            f = self.store.get(item, start, end)
            if f and kind(start, end) == want:
                return f
        for s, e in self.store.periods(item):
            if e == end and kind(s, e) == want and (start is None or want != "ytd" or s == start):
                return self.store.get(item, s, e)
        return None

    def _cum(self, item: str, fy_key: str, n: int, tag: str | None = None) -> Fact | None:
        """Cumulative value from fiscal-year start to the end of quarter n (n=4 is the annual)."""
        fy_start = self._fy_start(fy_key)
        qp = next((q for q in self.quarters if q.fy_key == fy_key and q.q == n), None)
        if qp is None or qp.end is None or fy_start is None:
            return None
        for st, e in self.store.periods(item):
            if e == qp.end and st and abs(days(fy_start, st)) <= START_TOL:
                f = self.store.get(item, st, e, tag)
                if f:
                    return f
        return None

    def _q_in_tag(self, item: str, p: Period, tag: str) -> list[Fact] | None:
        """Facts (all in one tag) that build quarter p, or None. Never mixes tags (spec 4.1)."""
        if p.end is None:
            return None
        if item not in CASH_FLOW_ITEMS:
            for s, e in self.store.periods(item):
                if e == p.end and kind(s, e) == "quarter":
                    f = self.store.get(item, s, e, tag)
                    if f:
                        return [f]
        if p.q == 1:
            c = self._cum(item, p.fy_key, 1, tag)
            return [c] if c else None
        if item not in CASH_FLOW_ITEMS and p.q == 4:
            annual = self._cum(item, p.fy_key, 4, tag)
            qs = [q for q in self.quarters if q.fy_key == p.fy_key and q.q in (1, 2, 3)]
            parts = [self._q_in_tag(item, q, tag) for q in qs]
            if annual is None or len(parts) < 3 or any(x is None for x in parts):
                return None
            return [annual] + [f for x in parts for f in x]
        cur, prev = self._cum(item, p.fy_key, p.q, tag), self._cum(item, p.fy_key, p.q - 1, tag)
        return [cur, prev] if cur and prev else None

    def _q_value(self, item: str, p: Period, facts: list[Fact]) -> float:
        if len(facts) == 1:
            return facts[0].value
        if item not in CASH_FLOW_ITEMS and p.q == 4 and len(facts) >= 4:
            annual, rest = facts[0], facts[1:]
            # rest may hold YTD pairs for Q2/Q3; recompute each quarter within the same tag
            qs = [q for q in self.quarters if q.fy_key == p.fy_key and q.q in (1, 2, 3)]
            vals = [self._q_value(item, q, self._q_in_tag(item, q, annual.tag)) for q in qs]
            return annual.value - sum(vals)
        return facts[0].value - facts[1].value

    # ------------------------------------------------------------------ values
    def balance(self, item: str, on: str | None) -> Metric:
        unit = "shares" if UNIT_OF.get(item) == "shares" else ("fraction" if UNIT_OF.get(item) == "pure" else "usd")
        f = self.store.get(item, None, on) if on else None
        if f is None:
            return missing(unit, "reported", f"{item} not reported at {on or 'unknown date'}")
        return self._m(f, unit)

    def flow(self, item: str, period: Period) -> Metric:
        if period.kind == "fy":
            f = self._find(item, period.start, period.end, "annual")
            return self._m(f) if f else missing("usd", "reported", f"{item} not reported for {period.key}")
        if period.kind == "q":
            return self._quarter(item, period)
        return self._ltm_flow(item, period)

    def _quarter(self, item: str, p: Period) -> Metric:
        why = f"{item} not available for {p.key}"
        if p.end is None:
            return missing("usd", "", f"{why} (no 10-Q for {p.key})")
        if item not in CASH_FLOW_ITEMS:
            f = self._find(item, None, p.end, "quarter")
            if f:
                return self._m(f)
        if p.q == 1:
            c = self._cum(item, p.fy_key, 1)
            return self._m(c) if c else missing("usd", "", why)
        for tag in self.store.ranked_tags(item):  # one tag must cover every input
            facts = self._q_in_tag(item, p, tag)
            if facts:
                st, flags = self._proxy(facts)
                formula = "annual - (Q1+Q2+Q3)" if item not in CASH_FLOW_ITEMS and p.q == 4 else \
                    f"YTD Q{p.q} - YTD Q{p.q - 1}"
                flags.append("q4_derived" if p.q == 4 else "from_ytd")
                return Metric(self._q_value(item, p, facts), "usd", st, f"{formula} ({tag})", {},
                              list(dict.fromkeys(f.accn for f in facts)), flags)
        return missing("usd", "derived quarter", f"{why} (no single tag covers all inputs)")

    def _ltm_flow(self, item: str, p: Period) -> Metric:
        if p.end is None:
            return missing("usd", "sum of last 4 quarters", f"{item}: no reported periods")
        fy = next((f for f in self.fiscal_years if f.end == p.end), None)
        if fy:  # latest filing is a 10-K: LTM is that fiscal year
            return self.flow(item, fy)
        idx = next((i for i, q in enumerate(self.quarters) if q.end == p.end), None)
        if idx is None or idx < 3:
            return missing("usd", "sum of last 4 quarters", f"{item}: fewer than 4 quarters before {p.end}")
        last4 = self.quarters[idx - 3: idx + 1]
        parts = [self._quarter(item, q) for q in last4]
        if any(x.value is None for x in parts):
            bad = next(x for x in parts if x.value is None)
            return missing("usd", "sum of last 4 quarters", bad.reason)
        v = sum(x.value for x in parts)
        m = Metric(v, "usd", max(x.status for x in parts), "sum of last 4 quarters", {},
                   list(dict.fromkeys(s for x in parts for s in x.sources)),
                   list(dict.fromkeys(f for x in parts for f in x.flags if f not in ("from_ytd", "q4_derived"))))
        # cross-check: last FY + current YTD - prior-year same YTD
        cur_q = self.quarters[idx]
        prior = self.prior_year(cur_q)
        last_fy = self.fiscal_years[-1] if self.fiscal_years else None
        c1 = self._cum(item, cur_q.fy_key, cur_q.q)
        c0 = self._cum(item, prior.fy_key, prior.q) if prior else None
        a = self._find(item, last_fy.start, last_fy.end, "annual") if last_fy else None
        if c1 and c0 and a:
            check = a.value + c1.value - c0.value
            if abs(check - v) > self.cfg.ltm_tolerance * max(abs(v), 1):
                m.flags.append("review")
                m.reason = f"LTM cross-check mismatch: quarters {v} vs FY+YTD-PYTD {check}"
        return m
