"""Build docs/data/stocks.json:  python -m scanner.build [TICKER ...]"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import filings, fundamentals, prices, universe, valuation
from .http import get_json

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "docs" / "data" / "stocks.json"
NOTES = ROOT / "notes"
COMPANY_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
MAX_FAILURES = 8


def load_company(row, cik, market):
    ticker = row["ticker"]
    ciks = [cik] + universe.PREDECESSOR_CIKS.get(ticker, [])
    quote = prices.history(ticker)
    documents = [get_json(COMPANY_FACTS.format(c)) for c in ciks]
    index = filings.filing_index(ciks)

    def summarise():
        return fundamentals.extract(fundamentals.Facts(
            documents, quote["splits"], ticker in universe.CONTRACT_REVENUE))

    summary = summarise()
    missing = filings.missing_reports(index, summary["period_end"])
    custom_capex = universe.CUSTOM_CAPEX.get(ticker, ())
    if custom_capex:
        missing = [next(f for f in index if f["form"] == form) for form in ("10-Q", "10-K")]
    if missing:
        documents += [filings.report_facts(f, custom_capex) for f in missing]
        summary = summarise()

    if ticker in ("BRK.B", "V"):
        by_end = filings.class_shares(ticker, index, quote["splits"])
        summary["shares"] = by_end[max(by_end)]
        for year in summary["annual"]:
            year["shares"] = by_end.get(year["end"])
    if not summary["shares"]:
        raise ValueError("no recent share count")

    company = {**row, **summary, "cik": cik, "price": quote["price"], "price_date": quote["date"],
               "monthly": quote["monthly"], "filings": index,
               "kind": valuation.company_kind(ticker, row["group"]),
               "beta": prices.beta(quote["monthly"], market)}
    company["multiples"] = valuation.current_multiples(company)
    return company


def _ratio(a, b):
    return a / b if a is not None and b else None


def metrics(company):
    ttm, balance, annual = company["ttm"], company["balance"], company["annual"]
    market_cap = company["price"] * company["shares"]
    equity = balance.get("equity")
    free_cash = None if ttm["cfo"] is None or ttm["capex"] is None else ttm["cfo"] - ttm["capex"]
    old = annual[-4] if len(annual) >= 4 else None
    growth = None
    if old and old.get("revenue") and (annual[-1].get("revenue") or 0) > 0:
        growth = (annual[-1]["revenue"] / old["revenue"]) ** (1 / 3) - 1
    return {
        **company["multiples"],
        "revenue": ttm["revenue"],
        "net_income": ttm["net_income"],
        "free_cash_flow": None if company["kind"] == "financial" else free_cash,
        "operating_margin": _ratio(ttm["operating_income"], ttm["revenue"]),
        "net_margin": _ratio(ttm["net_income"], ttm["revenue"]),
        "return_on_equity": _ratio(ttm["net_income"], equity) if equity and equity > 0 else None,
        "revenue_growth_3y": growth,
        "debt_to_equity": _ratio(balance.get("debt"), equity)
        if equity and equity > 0 and company["ticker"] not in valuation.CAPTIVE_FINANCE else None,
        "dividend_yield": _ratio(ttm["dividends"], market_cap),
        "beta": company["beta"],
    }


def warnings_for(company):
    """(warnings, whether any of them makes the valuation unreliable)."""
    found, unreliable = [], False
    ttm, annual = company["ttm"], company["annual"]
    if len(annual) < 4:
        found.append("Less than four years of annual data; history-based checks are limited.")
    reported = ttm["net_income"] or 0
    core = valuation.core_earnings(ttm)[0] if company["kind"] == "operating" else reported
    if reported <= 0:
        found.append("Loss over the last twelve months.")
    elif core is not None and core < 0.8 * reported:
        found.append("Reported profit includes large one-off or non-operating gains; "
                     "P/E here uses operating earnings instead.")
        unreliable = True
    last = annual[-1].get("net_income") if annual else None
    if last and last > 0 and reported > 2 * last:
        found.append("Earnings have more than doubled since the last fiscal year; "
                     "they may be cyclical or one-off.")
        unreliable = True
    if company["ticker"] in valuation.CAPTIVE_FINANCE:
        found.append("Has a large in-house lending arm, which distorts debt and cash-flow measures.")
        unreliable = True
    if (company["balance"].get("equity") or 0) < 0:
        found.append("Shareholders' equity is negative.")
    return found, unreliable


def load_notes(ticker, index):
    path = NOTES / f"{universe.NOTES_ALIASES.get(ticker, ticker)}.json"
    if not path.exists():
        return None
    notes = json.loads(path.read_text(encoding="utf-8"))
    latest = next((f["filed"] for f in index if f["form"] == "10-K"), None)
    notes["outdated"] = bool(latest and latest > notes.get("filed", ""))
    return notes


def record(company, companies):
    result = valuation.value_company(company, companies)
    warnings, unreliable = warnings_for(company)
    if unreliable:
        result["confidence"] = "Low"
    since = (date.today() - timedelta(days=5 * 366)).strftime("%Y-%m")
    keep = ("end", "revenue", "net_income", "cfo", "capex", "equity", "debt")
    return {
        **{k: company[k] for k in ("ticker", "name", "sector", "group", "kind", "cik", "price",
                                   "price_date", "period_end")},
        "market_cap": company["price"] * company["shares"],
        **result,
        "metrics": metrics(company),
        "warnings": warnings,
        "annual": [{k: row.get(k) for k in keep} for row in company["annual"][-5:]],
        "prices": [[m, p] for m, p in sorted(company["monthly"].items()) if m >= since],
        "filings": filings.key_filings(company["filings"]),
        "notes": load_notes(company["ticker"], company["filings"]),
        "stale": False,
    }


def _rounded(value):
    if isinstance(value, float):
        return float(f"{value:.6g}")
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    return value


def main(only=()):
    rows = universe.constituents()
    ciks = universe.cik_map()
    market = prices.history("^GSPC")["monthly"]
    previous = {}
    if OUTPUT.exists():
        previous = {s["ticker"]: s for s in json.loads(OUTPUT.read_text(encoding="utf-8"))["stocks"]}

    companies, failures = [], {}
    for row in rows:
        ticker = row["ticker"]
        if only and ticker not in only:
            continue
        try:
            cik = ciks[ticker.replace(".", "-")]
            companies.append(load_company(row, cik, market))
        except Exception as error:  # one bad company must not stop the refresh
            failures[ticker] = f"{type(error).__name__}: {error}"
        print(ticker, failures.get(ticker, "ok"), flush=True)

    stocks = [record(company, companies) for company in companies]
    for ticker in failures:
        if ticker in previous:
            stocks.append({**previous[ticker], "stale": True})
    if len(failures) > MAX_FAILURES:
        raise SystemExit(f"{len(failures)} companies failed; keeping existing data: {failures}")

    stocks.sort(key=lambda s: s["ticker"])
    payload = {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "failures": failures, "stocks": stocks}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(_rounded(payload), separators=(",", ":")), encoding="utf-8")
    print(f"wrote {len(stocks)} stocks; {len(failures)} failed")


if __name__ == "__main__":
    main(set(sys.argv[1:]))
