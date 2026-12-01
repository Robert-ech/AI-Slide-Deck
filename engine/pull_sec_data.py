"""
Pull the raw SEC data the credit memo needs, for one or more tickers, and save it as JSON.

    python pull_sec_data.py BBWI YETI AAPL            # writes data/<TICKER>.json
    SEC_USER_AGENT="Name email" python pull_sec_data.py BBWI

No math happens here. Every reported value for every candidate tag is kept (duplicates,
restatements, year-to-date cash flows included) so the metrics model can choose and calculate.
Tag lists start from Saksham's metrics.py (FY_TAGS) so both pulls select the same figures.
"""
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import requests


def _load_env(path: Path) -> None:
    """Read KEY=value lines from .env next to this script (keys stay out of the code and out of git)."""
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env(Path(__file__).resolve().parent / ".env")
FMP_KEY = os.getenv("FMP_API_KEY", "")
FMP = "https://financialmodelingprep.com/stable"

UA = os.getenv("SEC_USER_AGENT", "Daksh Madhu dmadhu@ucsd.edu")
H = {"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}
FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A"}
SINCE = "2019-01-01"          # period_end cut-off: enough for 4+ fiscal years and 12+ quarters
OUT = Path(__file__).resolve().parent / "data"
MAT = "LongTermDebtMaturitiesRepaymentsOfPrincipal"

# item -> candidate us-gaap tags (first ones are preferred; all are kept)
ITEMS = {
    # income statement (flows)
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
    "gross_profit": ["GrossProfit"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
           "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "interest_expense": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                         "InterestAndDebtExpense", "InterestCostsIncurred",
                         "InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet"],  # last two are NET of interest income
    "income_tax_expense": ["IncomeTaxExpenseBenefit"],
    # for companies with no operating-income line (e.g. Nike reports EBIT): EBIT = pre-tax income + net interest
    "pretax_income": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                      "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "net_interest_nonoperating": ["InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet"],
    # cash flow (flows; 10-Q values are year-to-date)
    "cfo": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "interest_paid": ["InterestPaidNet", "InterestPaid"],
    "taxes_paid": ["IncomeTaxesPaidNet", "IncomeTaxesPaid"],
    "dividends": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "debt_repaid": ["RepaymentsOfLongTermDebt", "RepaymentsOfDebt"],
    "debt_issued": ["ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromIssuanceOfDebt"],
    # balance sheet (snapshots)
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "st_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent",
                       "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"],
    "inventory": ["InventoryNet", "InventoryFinishedGoodsNetOfReserves"],
    "payables": ["AccountsPayableCurrent"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "liabilities_and_equity": ["LiabilitiesAndStockholdersEquity"],
    # debt pieces (never add LongTermDebt to its own current/noncurrent split)
    "ltd_total": ["LongTermDebt"],
    "ltd_noncurrent": ["LongTermDebtNoncurrent"],
    "ltd_current": ["LongTermDebtCurrent"],
    "debt_current": ["DebtCurrent"],
    "short_term_borrowings": ["ShortTermBorrowings", "CommercialPaper"],
    "revolver": ["LineOfCredit", "LongTermLineOfCredit"],
    "debt_face_value": ["DebtInstrumentFaceAmount"],
    "debt_rate_weighted": ["DebtWeightedAverageInterestRate", "LongTermDebtWeightedAverageInterestRate"],
    # leases (open question for Ashley: in debt / fixed charges or not)
    "op_lease_liability": ["OperatingLeaseLiability"],
    "op_lease_liability_current": ["OperatingLeaseLiabilityCurrent"],
    "op_lease_liability_noncurrent": ["OperatingLeaseLiabilityNoncurrent"],
    "op_lease_cost": ["OperatingLeaseCost", "OperatingLeasePayments"],
    "finance_lease_liability": ["FinanceLeaseLiability"],
    # maturities (from the 10-K debt note)
    "maturity_y1": [MAT + "InNextTwelveMonths"],
    "maturity_remainder_fy": [MAT + "RemainderOfFiscalYear"],
    "maturity_y2": [MAT + "InYearTwo"],
    "maturity_y3": [MAT + "InYearThree"],
    "maturity_y4": [MAT + "InYearFour"],
    "maturity_y5": [MAT + "InYearFive"],
    "maturity_after_y5": [MAT + "AfterYearFive"],
    # shares
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
DEI_ITEMS = {"shares_outstanding": ["EntityCommonStockSharesOutstanding"]}


def get(url):
    time.sleep(0.15)  # stay well under SEC's 10 requests/second
    r = requests.get(url, headers=H, timeout=30)
    r.raise_for_status()
    return r


def filing_url(cik, accn):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/"


def pull_debt_instruments(filings: list[dict], n: int = 2) -> tuple[list[dict], list[str]]:
    """Per-instrument debt facts from the XBRL instance files of the last n 10-Ks (each covers two year-ends)."""
    from xbrl_debt import extract_debt_rows
    rows, errors = [], []
    tenks = sorted((f for f in filings if f["form"] in ("10-K", "10-K/A")), key=lambda f: f["filed"])[-n:]
    for f in tenks:
        try:
            names = [i["name"] for i in get(f["index_url"] + "index.json").json()["directory"]["item"]]
            inst = [x for x in names if x.endswith("_htm.xml")] or \
                   [x for x in names if x.endswith(".xml") and "_" not in x
                    and not x.startswith(("FilingSummary", "Financial_Report"))]
            if not inst:
                errors.append(f"{f['accn']}: no XBRL instance file in the filing")
                continue
            rows += extract_debt_rows(get(f["index_url"] + inst[0]).content, f)
        except Exception as e:  # record and carry on; the engine shows "not split" with the reason
            errors.append(f"{f['accn']}: {type(e).__name__}")
    return rows, errors


def rows_for(facts, ns, item, tags, cik):
    out = []
    for tag in tags:
        node = facts.get(ns, {}).get(tag)
        if not node:
            continue
        for unit, rows in node["units"].items():
            for r in rows:
                if r.get("form") not in FORMS or r["end"] < SINCE:
                    continue
                out.append({
                    "item": item, "tag": tag, "taxonomy": ns, "value": r["val"], "unit": unit,
                    "period_start": r.get("start"), "period_end": r["end"],
                    "form": r["form"], "filed": r["filed"], "accn": r["accn"],
                    "filing_fy": r.get("fy"), "filing_fp": r.get("fp"),   # describe the FILING, not the figure
                    "frame": r.get("frame"), "source_url": filing_url(cik, r["accn"]),
                })
    return out


def tag_index(facts):
    """Every us-gaap tag the company files (10-K/10-Q since SINCE): rows and latest period end — for finding fallbacks."""
    out = {}
    for tag, node in facts.get("us-gaap", {}).items():
        rows = [r for rs in node["units"].values() for r in rs if r.get("form") in FORMS and r["end"] >= SINCE]
        if rows:
            out[tag] = {"rows": len(rows), "latest_period_end": max(r["end"] for r in rows)}
    return dict(sorted(out.items()))


def pull_fmp(ticker: str) -> dict | None:
    """Raw FMP responses (no math). Used for the share price, logo and as a labelled backup / cross-check."""
    if not FMP_KEY:
        return None
    out, errors = {}, {}
    calls = {"profile": ("profile", {}), "quote": ("quote", {}),
             "income_statement_annual": ("income-statement", {"period": "annual", "limit": 5}),
             "income_statement_quarter": ("income-statement", {"period": "quarter", "limit": 12})}
    for name, (path, params) in calls.items():
        try:
            r = requests.get(f"{FMP}/{path}", params={"symbol": ticker, "apikey": FMP_KEY, **params}, timeout=30)
            r.raise_for_status()
            out[name] = r.json()
        except requests.HTTPError as e:  # 402 = not on the free plan; record it, keep going (no URL: it holds the key)
            code = e.response.status_code if e.response is not None else "?"
            errors[name] = "not on your FMP plan" if code == 402 else f"HTTP {code}"
        except Exception as e:
            errors[name] = type(e).__name__
    out["errors"] = errors
    return out


def market_block(fmp: dict | None) -> dict | None:
    """Share price for market cap / EV, taken as-is from FMP's quote (else its profile)."""
    if not fmp:
        return None
    prof = fmp.get("profile")
    prof = prof[0] if isinstance(prof, list) and prof else {}
    for name in ("quote", "profile"):
        rows = fmp.get(name)
        row = rows[0] if isinstance(rows, list) and rows else {}
        if row.get("price") is not None:
            return {"price": row["price"], "as_of": date.today().isoformat(), "source": f"FMP {name}",
                    "currency": row.get("currency") or prof.get("currency"), "logo_url": prof.get("image")}
    return None


def coverage(items):
    """Per item: which tag(s) appeared, number of rows, latest period end."""
    cov = {}
    for k in list(ITEMS) + list(DEI_ITEMS):
        rs = [r for r in items if r["item"] == k]
        cov[k] = {"rows": len(rs), "tags": sorted({r["tag"] for r in rs}),
                  "latest_period_end": max((r["period_end"] for r in rs), default=None)}
    return cov


def pull(ticker, cik_map):
    m = cik_map.get(ticker)
    if not m:
        raise SystemExit(f"{ticker}: not in SEC ticker map (non-US filer?)")
    cik = str(m["cik_str"]).zfill(10)
    sub = get(f"https://data.sec.gov/submissions/CIK{cik}.json").json()
    facts = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json").json()["facts"]

    rec = sub["filings"]["recent"]
    filings = [
        {"form": f, "accn": a, "filed": fd, "report_date": rd,
         "doc_url": filing_url(cik, a) + doc, "index_url": filing_url(cik, a)}
        for f, a, fd, rd, doc in zip(rec["form"], rec["accessionNumber"], rec["filingDate"],
                                     rec["reportDate"], rec["primaryDocument"])
        if f in FORMS and rd >= SINCE
    ]

    items = []
    for item, tags in ITEMS.items():
        items += rows_for(facts, "us-gaap", item, tags, cik)
    for item, tags in DEI_ITEMS.items():
        items += rows_for(facts, "dei", item, tags, cik)

    return {
        "company": {
            "ticker": ticker, "cik": cik, "name": sub.get("name"),
            "sic": sub.get("sic"), "sic_description": sub.get("sicDescription"),
            "naics": None,  # SEC gives SIC only; NAICS needs a crosswalk or another source
            "fiscal_year_end": sub.get("fiscalYearEnd"),          # MMDD
            "state_of_incorporation": sub.get("stateOfIncorporation"),
            "exchanges": sub.get("exchanges"),
        },
        "pulled_at": date.today().isoformat(),
        "source": "SEC EDGAR companyfacts + submissions",
        "filings": filings,           # 10-K/10-Q list with links to the documents (MD&A, debt note)
        "line_items": items,          # raw, unchosen: one row per reported value
        "coverage": coverage(items),
        "tag_index": tag_index(facts),
        "debt_instruments": (debt := pull_debt_instruments(filings))[0],   # raw per-instrument debt facts (10-K XBRL)
        "debt_instruments_errors": debt[1],
        "fmp": (fmp := pull_fmp(ticker)),
        "market": market_block(fmp),
    }


def main(tickers):
    OUT.mkdir(exist_ok=True)
    cik_map = {v["ticker"]: v for v in get("https://www.sec.gov/files/company_tickers.json").json().values()}
    for t in tickers:
        d = pull(t.upper(), cik_map)
        path = OUT / f"{t.upper()}.json"
        path.write_text(json.dumps(d, indent=1))
        missing = [k for k, c in d["coverage"].items() if c["rows"] == 0]
        print(f"{t.upper()}: {d['company']['name']} | SIC {d['company']['sic']} {d['company']['sic_description']} | "
              f"FYE {d['company']['fiscal_year_end']} | {len(d['line_items'])} rows, {len(d['filings'])} filings -> {path}")
        print(f"   missing items: {', '.join(missing) or 'none'}")
        print(f"   debt instruments: {len(d['debt_instruments'])} facts from the last two 10-Ks"
              + (f" | errors: {'; '.join(d['debt_instruments_errors'])}" if d["debt_instruments_errors"] else ""))
        mk = d.get("market")
        if d.get("fmp") is None:
            print("   FMP: skipped (no FMP_API_KEY in .env)")
        else:
            price = f"price {mk['price']} ({mk['source']})" if mk else "no price returned"
            errs = d["fmp"].get("errors")
            skipped = ", ".join(f"{k.replace('_', ' ')} ({v})" for k, v in errs.items()) if errs else ""
            print(f"   FMP: {price}" + (f" | skipped: {skipped}" if skipped else ""))


if __name__ == "__main__":
    main(sys.argv[1:] or ["BBWI", "YETI", "AAPL"])
