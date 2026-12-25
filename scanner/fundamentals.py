"""Turn SEC XBRL "company facts" into trailing-twelve-month and annual figures."""
from datetime import date, timedelta

FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A", "10-KT"}

FLOWS = {
    "revenue": [
        "Revenues",
        "RevenuesNetOfInterestExpense",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ],
    "net_income": [
        "NetIncomeLossAvailableToCommonStockholdersDiluted",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        "NetIncomeLoss",
        "ProfitLoss",
    ],
    "operating_income": ["OperatingIncomeLoss"],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "interest_expense": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
    "da": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAmortizationAndOther",
        "OtherDepreciationAndAmortization",
        "Depreciation",
    ],
    "intangible_amortization": ["AmortizationOfIntangibleAssets"],
    "cfo": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PaymentsToAcquireOtherPropertyPlantAndEquipment",
        "PaymentsForCapitalImprovements",
        "PaymentsToAcquireOtherProductiveAssets",
    ],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "disposal_gains": [
        "GainLossOnSaleOfBusiness",
        "GainLossOnDispositionOfAssets",
        "GainLossOnDispositionOfAssets1",
        "GainLossOnDispositionOfBusiness",
    ],
    "net_interest_income": ["InterestIncomeExpenseNet"],
    "noninterest_income": ["NoninterestIncome"],
    "dividends": [
        "PaymentsOfDividendsCommonStock",
        "PaymentsOfOrdinaryDividends",
        "PaymentsOfDividends",
    ],
}

INSTANTS = {
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "preferred": [
        "PreferredStockValue",
        "PreferredStockValueOutstanding",
        "PreferredStockLiquidationPreferenceValue",
        "PreferredStockIncludingAdditionalPaidInCapital",
    ],
    "assets": ["Assets"],
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashAndDueFromBanks",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
    "short_investments": [
        "ShortTermInvestments",
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
    ],
    "debt_noncurrent": [
        "LongTermDebtNoncurrent",
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermNotesAndLoans",
        "ConvertibleDebtNoncurrent",
    ],
    "debt_current": ["DebtCurrent"],
    "debt_current_long": [
        "LongTermDebtCurrent",
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        "NotesPayableCurrent",
        "ConvertibleDebtCurrent",
    ],
    "debt_short": ["ShortTermBorrowings", "CommercialPaper"],
    "debt_total": [
        "LongTermDebt",
        "DebtAndCapitalLeaseObligations",
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
    ],
}

SHARE_TAGS = [
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
]


def _day(text):
    return date.fromisoformat(text)


def _days(entry):
    return (_day(entry["end"]) - _day(entry["start"])).days


class Facts:
    def __init__(self, documents, splits=(), contract_revenue=False):
        """documents: company facts JSON (current registrant first).
        splits: [(iso_date, ratio)] used to restate share counts.
        contract_revenue: prefer revenue from contracts over the "Revenues" element."""
        self.documents = documents
        self.splits = splits
        self.tags = dict(FLOWS)
        if contract_revenue:
            preferred = "RevenueFromContractWithCustomerExcludingAssessedTax"
            self.tags["revenue"] = sorted(FLOWS["revenue"], key=lambda tag: tag != preferred)

    def periods(self, tag, unit="USD"):
        """{(start, end): entry}, keeping the most recently filed value."""
        found = {}
        for document in self.documents:
            node = document.get("facts", {}).get("us-gaap", {}).get(tag, {})
            for entry in node.get("units", {}).get(unit, []):
                if entry.get("form") not in FORMS:
                    continue
                key = (entry.get("start"), entry["end"])
                if key not in found or entry["filed"] > found[key]["filed"]:
                    found[key] = entry
        return found

    def merged(self, name):
        """Periods across a concept's alternative tags; earlier tags win."""
        result = {}
        for tag in self.tags[name]:
            for key, entry in self.periods(tag).items():
                result.setdefault(key, entry)
        return result

    def fiscal_year_ends(self):
        """Year ends reported in 10-Ks; some filers also tag rolling years in 10-Qs."""
        return {
            end
            for tag in FLOWS["net_income"]
            for (start, end), entry in self.periods(tag).items()
            if start and entry["form"].startswith("10-K") and 340 <= _days(entry) <= 390
        }

    def annual(self, name):
        return {
            end: entry["val"]
            for (start, end), entry in self.merged(name).items()
            if start and 340 <= _days(entry) <= 390
        }

    def ttm(self, name):
        """(value, period_end) for the latest twelve months, or (None, None)."""
        candidates = [ttm_of(self.periods(tag)) for tag in self.tags[name]] + [ttm_of(self.merged(name))]
        candidates = [c for c in candidates if c[1]]
        if not candidates:
            return None, None
        latest = max(end for _, end in candidates)
        return next(c for c in candidates if c[1] == latest)

    def instant(self, name, not_before):
        best = None
        for tag in INSTANTS[name]:
            for (start, end), entry in self.periods(tag).items():
                if start is None and end >= not_before and (best is None or end > best["end"]):
                    best = entry
        return best["val"] if best else None

    def instant_at(self, name, end):
        for tag in INSTANTS[name]:
            entry = self.periods(tag).get((None, end))
            if entry:
                return entry["val"]
        return None

    def split_factor(self, filed):
        factor = 1.0
        for split_date, ratio in self.splits:
            if split_date > filed:
                factor *= ratio
        return factor

    def shares_by_end(self):
        """{period_end: split-adjusted diluted shares} using the shortest period."""
        result = {}
        for tag in SHARE_TAGS:
            entries = [e for e in self.periods(tag, "shares").values() if e.get("start") and e["val"] > 0]
            for entry in sorted(entries, key=_days):
                # Some filers (e.g. McDonald's) tag share counts in millions.
                count = entry["val"] * (1_000_000 if entry["val"] < 100_000 else 1)
                result.setdefault(entry["end"], count * self.split_factor(entry["filed"]))
        return result


def ttm_of(periods):
    """Latest annual value plus current year-to-date minus prior year-to-date."""
    spans = [e for (start, _), e in periods.items() if start]
    annuals = [e for e in spans if 340 <= _days(e) <= 390]
    if not annuals:
        return None, None
    annual = max(annuals, key=lambda e: e["end"])
    year_end = _day(annual["end"])
    current = [
        e for e in spans
        if e["end"] > annual["end"] and abs((_day(e["start"]) - year_end).days - 1) <= 10
    ]
    if current:
        ytd = max(current, key=lambda e: e["end"])
        target = _day(ytd["end"]) - timedelta(days=365)
        prior = [
            e for e in spans
            if abs((_day(e["end"]) - target).days) <= 15 and abs(_days(e) - _days(ytd)) <= 15
        ]
        if prior:
            return annual["val"] + ytd["val"] - prior[0]["val"], ytd["end"]
    return annual["val"], annual["end"]


def _sum_present(*values):
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def total_debt(get):
    noncurrent = get("debt_noncurrent")
    if noncurrent is None:
        return _sum_present(get("debt_total"), get("debt_short"))
    current = get("debt_current")
    if current is None:
        current = _sum_present(get("debt_current_long"), get("debt_short"))
    return noncurrent + (current or 0)


def extract(facts, years=6):
    """Summarise a company: TTM flows, latest balance sheet, annual history."""
    _, period_end = facts.ttm("net_income")
    if not period_end:
        raise ValueError("no net income in SEC data")
    stale_before = (_day(period_end) - timedelta(days=200)).isoformat()

    ttm = {}
    for name in FLOWS:
        value, end = facts.ttm(name)
        ttm[name] = value if end and end >= stale_before else None

    balance = {name: facts.instant(name, stale_before) for name in INSTANTS}
    # Some filers give the debt or preferred stock breakdown only once a year.
    annual_only = (_day(period_end) - timedelta(days=400)).isoformat()
    for name in ("debt_noncurrent", "debt_total", "preferred"):
        if balance[name] is None:
            balance[name] = facts.instant(name, annual_only)
    balance["debt"] = total_debt(balance.get)

    shares = facts.shares_by_end()
    recent = [end for end in shares if end >= stale_before]

    flows = {name: facts.annual(name) for name in FLOWS}
    annual = []
    for end in sorted(set(flows["net_income"]) & facts.fiscal_year_ends())[-years:]:
        row = {"end": end, **{name: values.get(end) for name, values in flows.items()}}
        for name in ("equity", "preferred", "cash", "short_investments"):
            row[name] = facts.instant_at(name, end)
        row["debt"] = total_debt(lambda name: facts.instant_at(name, end))
        row["shares"] = shares.get(end)
        annual.append(row)

    for row in annual + [ttm]:
        if row["revenue"] is None and row["net_interest_income"] is not None:
            row["revenue"] = row["net_interest_income"] + (row["noninterest_income"] or 0)

    # "Depreciation" alone excludes amortisation of acquired intangibles.
    combined_ends = {
        end for tag in FLOWS["da"][:-1] for start, end in facts.periods(tag) if start
    }
    for end, row in [(row["end"], row) for row in annual] + [(period_end, ttm)]:
        if end not in combined_ends and row["da"] is not None:
            row["da"] += row["intangible_amortization"] or 0

    return {
        "period_end": period_end,
        "ttm": ttm,
        "balance": balance,
        "shares": shares[max(recent)] if recent else None,
        "annual": annual,
    }
