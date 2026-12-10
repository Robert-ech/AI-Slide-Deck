"""Raw SEC rows -> exactly one value per (item, period). Never computes or fills values."""
from dataclasses import dataclass

from .config import TAGS

UNIT_OF = {"shares_outstanding": "shares", "diluted_shares": "shares", "debt_rate_weighted": "pure"}


@dataclass(frozen=True)
class Fact:
    item: str
    tag: str
    value: float
    unit: str
    start: str | None
    end: str
    form: str
    filed: str
    accn: str
    url: str
    filing_fy: int | None
    filing_fp: str | None


class FactStore:
    def __init__(self, raw: dict, tags: dict[str, list[str]] = TAGS):
        self.company = raw.get("company", {})
        self.market = raw.get("market")
        self.fmp = raw.get("fmp")
        self.filings = raw.get("filings", [])
        self.debt_instruments = raw.get("debt_instruments")   # None = not pulled; [] = pulled, nothing tagged
        # optional second opinion on the debt split (pipeline debt_review step): {period_end: {"exclude": [...], ...}}
        self.debt_review = (raw.get("debt_review") or {}).get("years") or {}
        self._rank = {item: {t: i for i, t in enumerate(ts)} for item, ts in tags.items()}
        # (item, start, end) -> list of Facts in the right unit with a known tag
        self._rows: dict[tuple, list[Fact]] = {}
        for r in raw.get("line_items", []):
            item = r["item"]
            if item not in self._rank or r["tag"] not in self._rank[item]:
                continue
            if r.get("unit") != UNIT_OF.get(item, "USD"):
                continue
            f = Fact(item, r["tag"], r["value"], r["unit"], r.get("period_start"), r["period_end"],
                     r.get("form", ""), r.get("filed", ""), r.get("accn", ""), r.get("source_url", ""),
                     r.get("filing_fy"), r.get("filing_fp"))
            self._rows.setdefault((item, f.start, f.end), []).append(f)
        # Fiscal-year-end balances come from 10-Ks only: drop 10-Q copies (prior-year-end comparative columns)
        # of balance items at any date a 10-K reports a balance sheet.
        fy_ends = {e for (_, st, e), fs in self._rows.items() if st is None and any(f.form.startswith("10-K") for f in fs)}
        for key in list(self._rows):
            if key[1] is None and key[2] in fy_ends:
                kept = [f for f in self._rows[key] if not f.form.startswith("10-Q")]
                if kept:
                    self._rows[key] = kept
                else:
                    del self._rows[key]
        self.restatements = self._find_restatements()

    def _best(self, facts: list[Fact]) -> Fact:
        rank = self._rank[facts[0].item]
        best_tag = min(rank[f.tag] for f in facts)
        same_tag = [f for f in facts if rank[f.tag] == best_tag]
        # A 10-K's figure wins over a later 10-Q repeating it (e.g. the prior year-end balance sheet column);
        # 10-Q rows are used only for periods no 10-K reports. Latest filed wins within the chosen form.
        tenk = [f for f in same_tag if f.form.startswith("10-K")]
        return max(tenk or same_tag, key=lambda f: f.filed)

    def get(self, item: str, start: str | None, end: str, tag: str | None = None) -> Fact | None:
        facts = self._rows.get((item, start, end))
        if facts and tag is not None:
            facts = [f for f in facts if f.tag == tag]
        return self._best(facts) if facts else None

    def ranked_tags(self, item: str) -> list[str]:
        return sorted(self._rank.get(item, {}), key=lambda t: self._rank[item][t])

    def periods(self, item: str) -> list[tuple[str | None, str]]:
        return sorted({(s, e) for (i, s, e) in self._rows if i == item}, key=lambda p: (p[1], p[0] or ""))

    def facts(self, item: str) -> list[Fact]:
        """All raw facts for an item (all tags, all filings) — used for labels, not values."""
        return [f for (i, _, _), fs in self._rows.items() if i == item for f in fs]

    def ever_reported(self, item: str) -> bool:
        return any(i == item for (i, _, _) in self._rows)

    def _find_restatements(self) -> list[dict]:
        out = []
        for (item, s, e), facts in self._rows.items():
            chosen = self._best(facts)
            same = sorted((f for f in facts if f.tag == chosen.tag), key=lambda f: f.filed)
            if len({f.value for f in same}) > 1:
                out.append({"item": item, "tag": chosen.tag, "period_start": s, "period_end": e,
                            "original": same[0].value, "restated": chosen.value, "filed": chosen.filed})
        return sorted(out, key=lambda r: (r["item"], r["period_end"]))
