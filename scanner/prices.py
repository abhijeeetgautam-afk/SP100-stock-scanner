"""Monthly price history, splits and beta from Yahoo Finance."""
from datetime import date, datetime, timezone
from urllib.parse import quote

from . import http

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=10y&interval=1mo&events=split"


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()


def history(ticker):
    symbol = ticker if ticker.startswith("^") else ticker.replace(".", "-")
    result = http.get_json(CHART.format(quote(symbol)))["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    monthly = {}
    for timestamp, close in zip(result["timestamp"], closes):
        if close is not None:
            monthly[_iso(timestamp)[:7]] = round(close, 4)
    splits = [
        (_iso(s["date"]), s["numerator"] / s["denominator"])
        for s in result.get("events", {}).get("splits", {}).values()
    ]
    meta = result["meta"]
    return {
        "price": meta["regularMarketPrice"],
        "date": _iso(meta["regularMarketTime"]),
        "monthly": monthly,
        "splits": sorted(splits),
    }


def price_on(monthly, iso_day):
    """Month-end close for the month containing iso_day, if available."""
    return monthly.get(date.fromisoformat(iso_day).strftime("%Y-%m"))


def beta(stock, market, months=60):
    """Beta of monthly returns; None when there is under two years of data."""
    keys = sorted(set(stock) & set(market))[-(months + 1):]
    if len(keys) < 25:
        return None
    x = [market[b] / market[a] - 1 for a, b in zip(keys, keys[1:])]
    y = [stock[b] / stock[a] - 1 for a, b in zip(keys, keys[1:])]
    mean_x, mean_y = sum(x) / len(x), sum(y) / len(y)
    variance = sum((v - mean_x) ** 2 for v in x)
    return sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y)) / variance
