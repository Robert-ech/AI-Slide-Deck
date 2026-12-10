import copy

from memo_metrics.context import Context
from memo_metrics.engine import compute_metrics
from memo_metrics.metrics.debt_composition import bars
from tests.helpers import load, make_raw, with_xbrl


def by_label(raw):
    return {b["label"]: b for b in bars(Context.build(raw))}


def test_fy2025_two_blocks_senior_first():
    b = by_label(with_xbrl())["FY2025"]
    assert b["status"] == "ok" and b["total"] == 3_892_000_000
    segs = b["segments"]
    assert [(s["seniority"], s["value"]) for s in segs] == [("senior", 3_408_000_000), (None, 484_000_000)]
    assert sum(s["value"] for s in segs) == b["total"]
    assert segs[0]["name"] == "With subsidiary guarantee" and segs[1]["name"] == "Without subsidiary guarantee"
    assert any("6.625%" in i["name"] and "2030" in i["name"] for i in segs[0]["instruments"])


def test_fy2023_from_older_10k():
    b = by_label(with_xbrl())["FY2023"]
    assert [s["value"] for s in b["segments"]] == [3_896_000_000, 492_000_000]


def test_zero_instrument_listed_not_a_block_and_aggregate_never_a_block():   # Review Focus 2
    b = by_label(with_xbrl())["FY2024"]
    names = [i["member"] for s in b["segments"] for i in s["instruments"]]
    assert "SeniorDebtObligationsMember" not in names
    zero = [i for s in b["segments"] for i in s["instruments"] if i["value"] == 0]
    assert zero and len(b["segments"]) == 2


def test_no_instrument_data_gives_one_unsplit_block():   # Review Focus 1
    for b in bars(Context.build(load("BBWI"))):
        assert b["status"] == "unavailable" and "instrument" in b["reason"]
        assert [s["name"] for s in b["segments"]] == ["Not split"] and b["segments"][0]["value"] == b["total"]


def test_unreconciled_falls_back():   # Review Focus 3
    raw = with_xbrl()
    raw["debt_instruments"] = [r for r in raw["debt_instruments"]
                               if r["dims"].get("DebtInstrumentAxis") != "FixedRate6625NotesDueOctober2030Member"]
    b = by_label(raw)["FY2025"]
    assert b["status"] == "unavailable" and [s["name"] for s in b["segments"]] == ["Not split"]


def test_debt_free_company():   # Review Focus 4
    raw = make_raw([{"item": "revenue", "value": 100, "period_start": "2025-02-01", "period_end": "2026-01-31"},
                    {"item": "current_assets", "value": 1, "period_end": "2026-01-31"}])
    raw["debt_instruments"] = []
    for b in bars(Context.build(raw)):
        assert b["total"] == 0 and b["segments"] == []


def test_engine_series_sources_and_check():
    out = compute_metrics(with_xbrl())
    bar = out["series"]["debt_composition"][-1]
    sids = {s["id"] for s in out["sources"]}
    assert all(seg["source"] in sids for seg in bar["segments"])
    assert any(c["name"] == "debt_blocks_match_total" and c["passed"] for c in out["checks"])


def test_group_of_all_zero_instruments_is_skipped_not_a_crash():
    # AppLovin FY2023: four senior notes tagged at 0 before issue; each "equals the sum of the others"
    raw = with_xbrl()
    on = "2026-01-31"
    template = next(r for r in raw["debt_instruments"] if r["instant"] == on)
    for i in range(4):
        row = copy.deepcopy(template)
        row["value"] = 0
        row["dims"] = {"LongtermDebtTypeAxis": "SeniorNotesMember", "DebtInstrumentAxis": f"SeniorNotesDue203{i}Member"}
        raw["debt_instruments"].append(row)
    b = by_label(raw)["FY2025"]
    assert b["status"] == "ok" and sum(s["value"] for s in b["segments"]) == b["total"]


def test_subtotal_member_is_not_counted_twice():
    # Walmart FY2026: "US dollar" debt is the subtotal of "US dollar fixed rate" + "US dollar variable rate"
    from memo_metrics.metrics.debt_composition import _is_subtotal
    m = {"DenominatedUSDollarMember": {"value": 32_782_000_000},
         "DenominatedUSDollarwithFixedRateMember": {"value": 32_032_000_000},
         "DenominatedUSDollarwithVariableRateMember": {"value": 750_000_000},
         "DenominatedEurowithFixedRateMember": {"value": 1_955_000_000}}
    assert [k for k in m if _is_subtotal(k, m)] == ["DenominatedUSDollarMember"]


def test_split_that_falls_back_is_not_a_failed_check():
    raw = with_xbrl()
    raw["debt_instruments"] = [r for r in raw["debt_instruments"]
                               if r["dims"].get("DebtInstrumentAxis") != "FixedRate6625NotesDueOctober2030Member"]
    out = compute_metrics(raw)
    assert not [c for c in out["checks"] if c["name"] == "debt_blocks_match_total" and not c["passed"]]


def test_tranche_inside_larger_note_is_not_counted_twice():
    # Alphabet FY2025: the $0.5B floating-rate notes are one tranche of the $22.5B 2025 USD notes
    from memo_metrics.metrics.debt_composition import _blocks
    def row(v):
        return {"value": v, "concept": "DebtInstrumentCarryingAmount", "accn": "a", "filed": "2026-02-05"}
    groups = {(): {"A2016NotesMember": row(2_000_000_000), "A2020NotesMember": row(9_000_000_000),
                   "A2025USDNotesMember": row(22_500_000_000), "A2025EuroNotesMember": row(15_585_000_000),
                   "A2025USDNotesFloatingRateDueIn2028Member": row(500_000_000)}}
    assert sum(b["value"] for b in _blocks(groups, {}, drop_parts=False)) == 49_585_000_000
    assert sum(b["value"] for b in _blocks(groups, {}, drop_parts=True)) == 49_085_000_000
