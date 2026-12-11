"""Second opinion on the debt split: a cheap LLM reads the instrument lines the engine split debt from and names
any that count the same debt twice (subtotals, a total tagged beside its parts, a tranche inside a larger note).

    python debt_review.py raw.json metrics.json [context.json] --out debt_review.json

The model only names lines. It never supplies a number: the engine drops the named lines and keeps the result
only if the split then adds up to total funded debt (engine/memo_metrics/metrics/debt_composition.py).
Uses LLM_API_KEY / LLM_BASE_URL / LLM_MODEL like reputation.py. With no key it writes {"skipped": ...} and exits 0.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "engine"))
from memo_metrics.metrics.debt_composition import lines  # noqa: E402

ISSUES = ("subtotal", "duplicate", "part_of_another", "not_debt")
SYSTEM = "You check debt tables pulled from SEC XBRL for double counting. Reply with JSON only."
NOTE_CHARS = 3000


def payload(raw: dict, metrics: dict, context: dict | None) -> tuple[dict, dict]:
    """What the model sees (short line ids) and the map back to the engine's line ids."""
    tfd = (metrics.get("metrics") or {}).get("total_funded_debt") or {}
    years, ids = {}, {}
    for bar in (metrics.get("series") or {}).get("debt_composition") or []:
        on, total = bar.get("period_end"), bar.get("total")
        if not on or not total:
            continue
        rows = [ln for ln in lines(raw.get("debt_instruments") or [], on) if ln["value"]]
        if not rows:
            continue
        short = {}
        for i, ln in enumerate(rows, 1):
            short[f"L{i}"] = ln["id"]
        ids[on] = short
        years[on] = {
            "total_funded_debt": total,
            "parts_of_total": (tfd.get(bar["label"]) or {}).get("inputs"),
            "engine_result": bar.get("status"),
            "lines": [{"id": k, "member": ln["member"], "axis": ln["axis"], "other_dims": ln["other_dims"],
                       "tag": ln["tag"], "usd": ln["value"]} for k, ln in zip(short, rows)],
        }
    note = next((e["text"] for e in (context or {}).get("filing_text") or []
                 if e.get("topic") == "debt_note" and e.get("form") == "10-K"), "")
    return {"years": years, "debt_note_excerpt": note[:NOTE_CHARS]}, ids


def prompt(data: dict) -> str:
    return f"""Each year below lists the debt lines a company tagged in its 10-K XBRL, and its total funded debt
(long-term debt plus short-term borrowings; parts_of_total shows the split). Adding every line should not count
any debt twice. Name the lines that do, so they can be left out:
- subtotal: equals the sum of other lines listed (e.g. "US dollar" beside "US dollar fixed" and "US dollar variable")
- duplicate: the same debt reported a second way (e.g. one "unsecured debt" total beside the same debt by currency)
- part_of_another: one tranche already inside a larger line (e.g. a floating-rate note inside "2025 USD notes")
- not_debt: not a borrowing (e.g. a facility limit, a letter of credit)
Only name a line you are confident about; leave the year's list empty otherwise. Never invent lines or numbers.
Lines may legitimately fall short of the total (commercial paper or leases are often untagged, and notes are listed
at principal before discounts), so a shortfall alone is no reason to name anything.

{json.dumps(data, separators=(",", ":"))}

Reply with JSON only:
{{"years": {{"<year-end date>": {{"exclude": [{{"id": "L1", "issue": "{'|'.join(ISSUES)}",
"reason": "under 20 words"}}]}}}}}}"""


def ask(text: str) -> dict:
    from openai import OpenAI
    client = OpenAI(api_key=os.environ["LLM_API_KEY"], base_url=os.getenv("LLM_BASE_URL") or None)
    resp = client.chat.completions.create(
        model=os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"),
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
        response_format={"type": "json_object"}, temperature=0, max_tokens=2000, reasoning_effort="low")
    return json.loads(resp.choices[0].message.content)


def to_review(answer: dict, ids: dict) -> dict:
    """Keep only well-formed flags on lines that exist; map short ids back to engine line ids."""
    years = {}
    for on, short in ids.items():
        got = ((answer.get("years") or {}).get(on) or {}).get("exclude") or []
        exclude, why = [], {}
        for item in got if isinstance(got, list) else []:
            if not isinstance(item, dict) or item.get("id") not in short or item.get("issue") not in ISSUES:
                continue
            line = short[item["id"]]
            exclude.append(line)
            why[line] = {"issue": item["issue"], "reason": str(item.get("reason") or "")[:160]}
        years[on] = {"exclude": exclude, "why": why}
    return years


def main(argv: list[str]) -> int:
    if "--out" not in argv:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(argv[argv.index("--out") + 1])
    args = [a for i, a in enumerate(argv) if a != "--out" and (i == 0 or argv[i - 1] != "--out")]
    raw, metrics = (json.loads(Path(a).read_text()) for a in args[:2])
    context = json.loads(Path(args[2]).read_text()) if len(args) > 2 and Path(args[2]).is_file() else None
    data, ids = payload(raw, metrics, context)
    model = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
    if not ids:
        result = {"skipped": "no instrument lines to review"}
    elif not os.getenv("LLM_API_KEY"):
        result = {"skipped": "no LLM_API_KEY set"}
    else:
        try:
            result = {"model": model, "years": to_review(ask(prompt(data)), ids)}
        except Exception as e:  # noqa: BLE001 - optional check: record and carry on with the rule-based split
            result = {"skipped": f"model call failed: {type(e).__name__}"}
    out.write_text(json.dumps(result, indent=1))
    flagged = sum(len(y["exclude"]) for y in (result.get("years") or {}).values())
    print(result.get("skipped") or f"{flagged} line(s) flagged across {len(ids)} year(s) by {model}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
