"""Blend historical multiples, peer multiples and intrinsic value into a rating."""
from statistics import mean, median

from .prices import price_on

RISK_FREE = 0.045
EQUITY_PREMIUM = 0.05
TERMINAL_GROWTH = 0.03
TAX_RATE = 0.17
BAND = 0.15
MIN_PEERS = 2
# Lending-arm debt funds customer loans, so enterprise-value measures mislead.
CAPTIVE_FINANCE = {"CAT", "DE", "GM"}
FAMILY_WEIGHTS = {"history": 0.4, "peers": 0.3, "intrinsic": 0.3}

LABELS = {
    "pe": "Price / earnings",
    "pfcf": "Price / free cash flow",
    "ev_ebitda": "EV / EBITDA",
    "pb": "Price / book",
    "ps": "Price / sales",
    "p_ffo": "Price / FFO (approx.)",
}
# Multiples above these levels are treated as not meaningful.
CEILING = {"pe": 100, "pfcf": 100, "ev_ebitda": 60, "pb": 30, "ps": 40, "p_ffo": 80}

KIND_MULTIPLES = {
    "operating": ["pe", "pfcf", "ev_ebitda"],
    "financial": ["pe", "pb"],
    "holding": ["pb"],
    "reit": ["p_ffo", "ev_ebitda"],
}


def company_kind(ticker, group):
    if group == "Banks & brokers" or ticker == "AXP":
        return "financial"
    if group == "Holding company":
        return "holding"
    if group == "Real estate":
        return "reit"
    return "operating"


def _sub(a, b):
    return None if a is None or b is None else a - b


def core_earnings(flows):
    """(net income, operating income) with one-off and non-operating gains removed."""
    operating = flows.get("operating_income")
    if operating is None and flows.get("pretax_income") is not None:
        operating = flows["pretax_income"] + (flows.get("interest_expense") or 0)
    net_income = flows.get("net_income")
    gain = flows.get("disposal_gains") or 0
    if operating is not None and gain > 0.1 * abs(operating):
        operating -= gain
        if net_income is not None:
            net_income -= gain * (1 - TAX_RATE)
    if operating is not None and net_income is not None and net_income > operating:
        net_income = operating * (1 - TAX_RATE)
    return net_income, operating


def bases(flows, balance, kind="operating"):
    """Company-level amounts that multiples are applied to, plus net debt."""
    equity = balance.get("equity")
    da = flows.get("da")
    net_income, operating = flows.get("net_income"), flows.get("operating_income")
    if kind == "operating":
        net_income, operating = core_earnings(flows)
    return {
        "pe": net_income,
        "pfcf": _sub(flows.get("cfo"), flows.get("capex")),
        "ev_ebitda": None if operating is None or da is None else operating + da,
        "pb": None if equity is None else equity - (balance.get("preferred") or 0),
        "ps": flows.get("revenue"),
        "p_ffo": None if net_income is None or da is None else net_income + da,
        "net_debt": (balance.get("debt") or 0)
        - (balance.get("cash") or 0)
        - (balance.get("short_investments") or 0),
    }


def multiple(name, market_cap, amounts):
    base = amounts.get(name)
    if not base or base <= 0:
        return None
    value = market_cap + (amounts["net_debt"] if name == "ev_ebitda" else 0)
    return value / base if value > 0 else None


def implied_price(name, reference, amounts, shares):
    base = amounts.get(name)
    if not base or base <= 0:
        return None
    equity_value = reference * base - (amounts["net_debt"] if name == "ev_ebitda" else 0)
    return equity_value / shares if equity_value > 0 else None


def historical_multiples(company):
    """Each multiple for recent fiscal years, priced about two months after year end."""
    result = {}
    for row in company["annual"][-5:]:
        year, month = int(row["end"][:4]), int(row["end"][5:7]) + 2
        if month > 12:
            year, month = year + 1, month - 12
        price = price_on(company["monthly"], f"{year}-{month:02d}-01")
        shares = row.get("shares") or company["shares"]
        if not price:
            continue
        amounts = bases(row, row, company["kind"])
        for name in LABELS:
            value = multiple(name, price * shares, amounts)
            if value and value <= CEILING[name]:
                result.setdefault(name, []).append(value)
    return result


def current_multiples(company):
    amounts = bases(company["ttm"], company["balance"], company["kind"])
    market_cap = company["price"] * company["shares"]
    result = {name: multiple(name, market_cap, amounts) for name in LABELS}
    if company["ticker"] in CAPTIVE_FINANCE:
        result["ev_ebitda"] = None
    if company["kind"] == "financial":
        # Lenders' cash flows and borrowings are their operating business.
        result["pfcf"] = result["ev_ebitda"] = None
    return result


def peer_median(name, company, companies):
    """Median multiple of the narrow peer group, widening to the sector if thin."""
    for field in ("group", "sector"):
        values = [
            other["multiples"][name]
            for other in companies
            if other["cik"] != company["cik"]  # skips itself and sister share classes
            and other[field] == company[field]
            and other["multiples"][name]
            and other["multiples"][name] <= CEILING[name]
        ]
        if len(values) >= MIN_PEERS:
            return median(values), len(values)
    return None, 0


def _cagr(series, years):
    if len(series) <= years:
        return None
    first, last = series[-years - 1], series[-1]
    if not first or not last or first <= 0 or last <= 0:
        return None
    return (last / first) ** (1 / years) - 1


def growth_estimate(company):
    revenue = [row.get("revenue") for row in company["annual"]]
    cash_flow = [_sub(row.get("cfo"), row.get("capex")) for row in company["annual"]]
    rates = [_cagr(revenue, 3), _cagr(revenue, 5), _cagr(cash_flow, 4)]
    rates = [r for r in rates if r is not None]
    return min(max(median(rates), 0.0), 0.25) if rates else TERMINAL_GROWTH


def cost_of_equity(beta):
    return min(max(RISK_FREE + (1.0 if beta is None else beta) * EQUITY_PREMIUM, 0.08), 0.12)


def discounted_cash_flow(base, growth, rate):
    """Ten years of cash flow (growth fades after year five) plus terminal value."""
    value, cash = 0.0, base
    for year in range(1, 11):
        fade = max(year - 5, 0) / 5
        cash *= 1 + growth + (TERMINAL_GROWTH - growth) * fade
        value += cash / (1 + rate) ** year
    terminal = cash * (1 + TERMINAL_GROWTH) / (rate - TERMINAL_GROWTH)
    return value + terminal / (1 + rate) ** 10


def intrinsic(company):
    """(method row, assumptions) from a DCF, or return on equity for financials."""
    rate = cost_of_equity(company["beta"])
    shares = company["shares"]
    if company["kind"] in ("financial", "holding"):
        rows = [row for row in company["annual"][-3:] if row.get("equity") and row.get("net_income")]
        current = bases(company["ttm"], company["balance"])
        if not rows or not current["pb"] or current["pb"] <= 0 or not current["pe"]:
            return None
        history = mean(row["net_income"] / (row["equity"] - (row.get("preferred") or 0)) for row in rows)
        roe = (current["pe"] / current["pb"] + history) / 2
        if roe <= TERMINAL_GROWTH:
            return None
        fair_pb = (roe - TERMINAL_GROWTH) / (rate - TERMINAL_GROWTH)
        return {
            "family": "intrinsic",
            "name": "Justified price / book (return on equity)",
            "current": company["multiples"]["pb"],
            "reference": fair_pb,
            "implied": fair_pb * current["pb"] / shares,
        }, {"return_on_equity": roe, "cost_of_equity": rate}
    if company["kind"] == "reit":
        return None

    def owner_cash(flows):
        if flows.get("cfo") is None or flows.get("capex") is None:
            return None
        return flows["cfo"] - flows["capex"] - (flows.get("sbc") or 0)

    latest = owner_cash(company["ttm"])
    past = [owner_cash(row) for row in company["annual"][-3:]]
    past = [v for v in past if v is not None]
    if latest is None or not past:
        return None
    base = 0.6 * latest + 0.4 * mean(past)
    if base <= 0:
        return None
    growth = growth_estimate(company)
    surplus_cash = max(-bases(company["ttm"], company["balance"])["net_debt"], 0)
    if company["ticker"] in CAPTIVE_FINANCE:
        surplus_cash = 0
    value = discounted_cash_flow(base, growth, rate) + surplus_cash
    return {
        "family": "intrinsic",
        "name": "Discounted cash flow (after stock-based pay)",
        "current": None,
        "reference": None,
        "implied": value / shares,
    }, {"starting_cash_flow": base, "growth": growth, "cost_of_equity": rate}


def rating_for(gap):
    if gap > BAND:
        return "Overvalued"
    if gap < -BAND:
        return "Undervalued"
    return "Fairly valued"


def value_company(company, companies):
    """Return rating, fair value and the evidence behind them."""
    amounts = bases(company["ttm"], company["balance"], company["kind"])
    history = historical_multiples(company)
    names = KIND_MULTIPLES[company["kind"]]
    if company["ticker"] in CAPTIVE_FINANCE:
        names = [n for n in names if n != "ev_ebitda"]
    usable = [n for n in names if 0 < (company["multiples"][n] or 0) <= CEILING[n]]
    if not set(usable) - {"ev_ebitda", "pb"} and company["kind"] == "operating":
        names = names + ["ps"]  # loss-makers: fall back to sales

    methods = []
    for name in names:
        past = history.get(name, [])
        if len(past) >= 3:
            reference = median(past)
            implied = implied_price(name, reference, amounts, company["shares"])
            if implied:
                methods.append({"family": "history", "name": f"{LABELS[name]} vs own 5-year median",
                                "current": company["multiples"][name], "reference": reference,
                                "implied": implied})
        if company["kind"] != "holding":
            reference, count = peer_median(name, company, companies)
            implied = reference and implied_price(name, reference, amounts, company["shares"])
            if implied:
                methods.append({"family": "peers", "name": f"{LABELS[name]} vs {count} peers",
                                "current": company["multiples"][name], "reference": reference,
                                "implied": implied})
    assumptions = None
    result = intrinsic(company)
    if result:
        methods.append(result[0])
        assumptions = result[1]

    price = company["price"]
    families = {}
    for family in FAMILY_WEIGHTS:
        values = [m["implied"] for m in methods if m["family"] == family]
        if values:
            # Limit the pull of any one family to between a third and triple the price.
            families[family] = min(max(median(values), price / 3), price * 3)
    if not families:
        return {"rating": "Not rated", "confidence": "Low", "fair_value": None, "gap": None,
                "families": {}, "methods": methods, "assumptions": assumptions}

    weight = sum(FAMILY_WEIGHTS[f] for f in families)
    fair = sum(families[f] * FAMILY_WEIGHTS[f] for f in families) / weight
    gap = price / fair - 1
    rating = rating_for(gap)
    agree = sum(rating_for(price / v - 1) == rating for v in families.values())
    spread = max(families.values()) / min(families.values())
    if len(families) == 3 and agree == 3:
        confidence = "High"
    elif len(families) >= 2 and agree >= 2 and spread < 2:
        confidence = "Medium"
    else:
        confidence = "Low"
    return {"rating": rating, "confidence": confidence, "fair_value": fair, "gap": gap,
            "families": families, "methods": methods, "assumptions": assumptions}
