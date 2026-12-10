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


def test_unit_read_from_measure_not_id():
    # Microsoft names its USD unit "U_USD"; the row must still say usd
    xml = b"""<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:us-gaap="http://fasb.org/us-gaap/2025">
      <xbrli:context id="c1"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier><xbrli:segment>
        <xbrldi:explicitMember dimension="us-gaap:DebtInstrumentAxis">msft:IssuanceOfLongTermDebtOneMember</xbrldi:explicitMember>
      </xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period></xbrli:context>
      <xbrli:unit id="U_USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
      <us-gaap:DebtInstrumentCarryingAmount contextRef="c1" unitRef="U_USD" decimals="-6">520000000</us-gaap:DebtInstrumentCarryingAmount>
    </xbrl>"""
    r = extract_debt_rows(xml, FILING)
    assert len(r) == 1 and r[0]["unit"] == "usd" and r[0]["value"] == 520_000_000


def test_engine_accepts_unit_ids_from_older_pulls():
    from memo_metrics.metrics.debt_composition import _is_usd
    assert all(_is_usd(u) for u in ("usd", "u_usd", "USD", "iso4217_usd")) and not _is_usd("eur") and not _is_usd("u_pure")
