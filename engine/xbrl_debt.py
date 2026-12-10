"""Raw per-instrument debt facts from a 10-K's XBRL instance file. No interpretation here (same rule as line_items)."""
import xml.etree.ElementTree as ET

XBRLI = "{http://www.xbrl.org/2003/instance}"
XDI = "{http://xbrl.org/2006/xbrldi}"
DEBT_AXES = {"DebtInstrumentAxis", "LongtermDebtTypeAxis", "ShortTermDebtTypeAxis", "CreditFacilityAxis"}
ALLOWED_AXES = DEBT_AXES | {"LineOfCreditFacilityAxis", "FinancialInstrumentAxis"}


def _local(qname: str) -> str:
    return qname.split(":", 1)[-1]


def extract_debt_rows(xml: bytes, filing: dict) -> list[dict]:
    root = ET.fromstring(xml)
    # unit ids are the filer's own names ("usd", "u_usd", "USD"...); store what the unit measures instead
    units = {}
    for u in root.iter(XBRLI + "unit"):
        measures = [m.text or "" for m in u.findall(XBRLI + "measure")]
        if len(measures) == 1:   # simple unit; a divide (per-share etc.) keeps its id
            units[u.get("id")] = _local(measures[0].strip()).lower()
    ctx = {}
    for c in root.iter(XBRLI + "context"):
        dims = {_local(m.get("dimension")): _local(m.text or "") for m in c.iter(XDI + "explicitMember")}
        if not dims or not set(dims) <= ALLOWED_AXES or not set(dims) & DEBT_AXES:
            continue
        p = c.find(XBRLI + "period")
        inst = p.find(XBRLI + "instant")
        start, end = p.find(XBRLI + "startDate"), p.find(XBRLI + "endDate")
        ctx[c.get("id")] = (dims, inst.text if inst is not None else None,
                            start.text if start is not None else None, end.text if end is not None else None)
    out = []
    for el in root:
        cid = el.get("contextRef")
        if cid not in ctx or el.get("unitRef") is None or not (el.text or "").strip():
            continue
        try:
            value = float(el.text)
        except ValueError:
            continue
        dims, inst, start, end = ctx[cid]
        out.append({"concept": el.tag.split("}")[-1], "value": int(value) if value.is_integer() else value,
                    "unit": units.get(el.get("unitRef"), el.get("unitRef").lower()), "instant": inst, "start": start, "end": end, "dims": dims,
                    "form": filing.get("form"), "accn": filing.get("accn"), "filed": filing.get("filed"),
                    "source_url": filing.get("index_url")})
    return out
