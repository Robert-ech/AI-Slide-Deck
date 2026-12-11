from pathlib import Path

from xbrl_debt import extract_debt_rows

FX = Path(__file__).parent / "fixtures" / "xbrl"
FILING = {"form": "10-K", "accn": "A1", "filed": "2026-03-17", "index_url": "https://x/"}


def rows(name="BBWI_2026-01-31.xml"):
    return extract_debt_rows((FX / name).read_bytes(), FILING)


def test_instrument_balance_extracted():
    r = [x for x in rows() if x["concept"] == "LongTermDebt" and x["instant"] == "2026-01-31"
         and x["dims"].get("DebtInstrumentAxis") == "FixedRate6625NotesDueOctober2030Member"]
    assert len(r) == 1 and r[0]["value"] == 839000000
    assert r[0]["dims"]["FinancialInstrumentAxis"] == "WithSubsidiaryGuaranteeMember"
    assert r[0]["accn"] == "A1" and r[0]["form"] == "10-K" and r[0]["unit"] == "usd"


def test_other_dimensions_and_text_ignored():   # Review Focus 5
    rs = rows()
    assert rs and not any("SubsequentEventTypeAxis" in x["dims"] or "VariableRateAxis" in x["dims"] for x in rs)
    assert not any("TextBlock" in x["concept"] for x in rs)


def test_rate_fact_kept():
    assert any(x["concept"] == "DebtInstrumentInterestRateStatedPercentage" and x["value"] == 0.0525 for x in rows())
