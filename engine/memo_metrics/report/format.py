"""Display formatting only. Never calculates; never shows None."""
from decimal import ROUND_HALF_UP, Decimal


def _r(x: float, places: int) -> Decimal:
    """Round half-up on the decimal text (avoids 14.045 -> 14.04 binary-float surprises)."""
    return Decimal(repr(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)

STATUS_TEXT = {"unavailable": "not disclosed", "not_meaningful": "n.m.", "not_applicable": "n/a"}


def _money(v: float, prefix: str) -> str:
    sign, a = ("-" if v < 0 else ""), abs(v)
    if a >= 1e9:
        return f"{sign}{prefix}{_r(a / 1e9, 2):,}bn"
    if a >= 1e6:
        return f"{sign}{prefix}{_r(a / 1e6, 0):,}m"
    return f"{sign}{prefix}{_r(a, 0):,}"


def fmt_value(value: float | None, unit: str) -> str:
    if value is None:
        return "not disclosed"
    if unit == "usd":
        return _money(value, "$")
    if unit == "shares":
        return _money(value, "")
    if unit == "x":
        return f"{_r(value, 1)}x"
    if unit == "fraction":
        return f"{_r(value * 100, 1)}%"
    if unit == "bp":
        return f"{value:+.0f}bp"
    if unit == "days":
        return f"{value:.0f} days"
    return f"{value:,.2f}"


def fmt(m: dict) -> str:
    st = m.get("status", "ok")
    if st in STATUS_TEXT or m.get("value") is None:
        return STATUS_TEXT.get(st, "not disclosed")
    return fmt_value(m["value"], m.get("unit", ""))


def status_class(status: str) -> str:
    return {"ok": "ok", "estimated": "est"}.get(status, "na")


def title_for(m: dict) -> str:
    parts = []
    if m.get("formula"):
        parts.append(f"Formula: {m['formula']}")
    if m.get("inputs"):
        parts.append("Inputs: " + ", ".join(f"{k}={'n/a' if v is None else v}" for k, v in m["inputs"].items()))
    if m.get("flags"):
        parts.append("Flags: " + ", ".join(m["flags"]))
    if m.get("reason"):
        parts.append(f"Reason: {m['reason']}")
    return " | ".join(parts)
