"""All definitions and thresholds in one place. Ashley's answers change values here only."""
from dataclasses import dataclass, asdict, field

MAT = "LongTermDebtMaturitiesRepaymentsOfPrincipal"

# item -> candidate us-gaap tags (first ones are preferred; all are kept)
_US_GAAP = {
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
                         "InterestAndDebtExpense", "InterestCostsIncurred"],
    # Net-interest tags are NOT interest expense: their sign is income minus expense (Nike: +161m = net income).
    "income_tax_expense": ["IncomeTaxExpenseBenefit"],
    # For companies with no operating-income line (Nike reports EBIT): EBIT = pre-tax income - net interest income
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
_DEI = {"shares_outstanding": ["EntityCommonStockSharesOutstanding"]}

# item -> ranked candidate tags (first is preferred). Same lists as pull_sec_data.py.
TAGS: dict[str, list[str]] = {**_US_GAAP, **_DEI}

# tags accepted only as stand-ins: using one marks the value ESTIMATED with this flag
PROXY_TAGS = {
    "InventoryFinishedGoodsNetOfReserves": "inventory_finished_goods_only",
    "InterestCostsIncurred": "interest_includes_capitalized_interest",
    "Depreciation": "depreciation_excludes_amortization",
}

# flow items reported year-to-date in 10-Qs (cash flow statement)
CASH_FLOW_ITEMS = {"cfo", "capex", "interest_paid", "taxes_paid", "dividends", "buybacks",
                   "debt_repaid", "debt_issued"}


@dataclass(frozen=True)
class Config:
    headline_period: str = "FY"     # Ashley: memo metrics come from 10-Ks; 10-Qs only for context + a revenue box
    fy_columns: int = 3
    show_ltm: bool = False          # True brings back an LTM column (built from 10-Qs)
    quarterly_working_capital: bool = False
    trend_years: int = 4
    leases_in_debt: bool = False                    # open question 1 for Ashley
    leases_in_fixed_charges: bool = False           # open question 1
    net_debt_deducts_st_investments: bool = False   # open question 5
    maintenance_capex_proxy: str = "capex"          # open question 2
    fccr_deduct_taxes: bool = False                 # open question 3
    fccr_deduct_distributions: bool = False         # open question 3
    fccr_reference: float = 1.20
    leverage_max: float | None = None               # open question 4
    balance_basis: str = "end"
    maturity_tolerance: float = 0.05
    debt_split_tolerance: float = 0.005   # debt blocks vs total funded debt (like-for-like carrying amounts)
    ltm_tolerance: float = 0.005
    quarter_sum_tolerance: float = 0.0005   # reported quarters are rounded to $1m; BBWI FY2022 is off by $1m
    margin_limits: tuple[float, float] = (-1.0, 1.0)
    leverage_review: float = 20.0
    days_review: float = 1000.0
    yoy_review: float = 0.5

    def to_dict(self) -> dict:
        return asdict(self)
