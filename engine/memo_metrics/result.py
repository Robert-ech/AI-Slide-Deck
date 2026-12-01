"""The standard record every metric uses, plus guard helpers. No data is ever invented here:
missing inputs give UNAVAILABLE, bad denominators give NOT_MEANINGFUL."""
from dataclasses import dataclass, field
from enum import IntEnum


class Status(IntEnum):
    OK = 0
    ESTIMATED = 1
    NOT_MEANINGFUL = 2
    UNAVAILABLE = 3
    NOT_APPLICABLE = 4

    def __str__(self) -> str:
        return self.name.lower()


@dataclass
class Metric:
    value: float | None
    unit: str
    status: Status
    formula: str = ""
    inputs: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)   # accession numbers; engine maps them to S1, S2...
    flags: list = field(default_factory=list)
    reason: str | None = None

    def to_dict(self) -> dict:
        return {"value": self.value, "unit": self.unit, "status": str(self.status),
                "formula": self.formula, "inputs": dict(self.inputs), "sources": list(self.sources),
                "flags": list(self.flags), "reason": self.reason}


def _merge(items):
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def worst(*ms: Metric) -> Status:
    return max((m.status for m in ms), default=Status.OK)


def missing(unit: str, formula: str, reason: str) -> Metric:
    return Metric(value=None, unit=unit, status=Status.UNAVAILABLE, formula=formula, reason=reason)


def not_applicable(unit: str, formula: str, reason: str = "not applicable for financial companies") -> Metric:
    return Metric(value=None, unit=unit, status=Status.NOT_APPLICABLE, formula=formula, reason=reason)


def combine(value, parts: dict[str, Metric], *, unit: str, formula: str, extra_flags=()) -> Metric:
    """Build a metric from named input metrics. If any input is unavailable / not applicable,
    the result inherits that status and reason and has no value; otherwise value is used."""
    ms = list(parts.values())
    st = worst(*ms)
    inputs = {k: v.value for k, v in parts.items()}
    sources = _merge(s for m in ms for s in m.sources)
    flags = _merge([f for m in ms for f in m.flags] + list(extra_flags))
    if st >= Status.NOT_MEANINGFUL:
        bad = next(m for m in ms if m.status == st)
        return Metric(None, unit, st, formula, inputs, sources, flags, bad.reason)
    return Metric(value, unit, st, formula, inputs, sources, flags, None)


def ratio(num: Metric, den: Metric, *, unit: str, formula: str, num_name: str, den_name: str) -> Metric:
    parts = {num_name: num, den_name: den}
    if worst(num, den) >= Status.NOT_MEANINGFUL:
        return combine(None, parts, unit=unit, formula=formula)
    r = combine(None, parts, unit=unit, formula=formula)
    if den.value is None or num.value is None:
        r.status, r.reason = Status.UNAVAILABLE, f"{den_name if den.value is None else num_name} missing"
        return r
    if den.value <= 0:
        r.status, r.reason = Status.NOT_MEANINGFUL, f"{den_name} <= 0"
        return r
    r.value = num.value / den.value
    return r
