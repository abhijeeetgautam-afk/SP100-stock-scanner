"""S&P 100 constituents, peer groups and SEC identifiers."""
import html
import json
import re
from pathlib import Path

from . import http

SNAPSHOT = Path(__file__).with_name("universe.json")
WIKIPEDIA = "https://en.wikipedia.org/wiki/S%26P_100"

# Peer groups are narrower than GICS sectors so multiples compare like with like.
PEER_GROUPS = {
    "Semiconductors": "AMAT AMD AVGO INTC LRCX MU NVDA QCOM TXN SNDK",
    "Software": "ADBE CRM INTU MSFT NOW ORCL PANW PLTR",
    "Tech hardware & services": "AAPL ACN ANET CSCO DELL IBM",
    "Internet & media": "AMZN BKNG CMCSA DIS GOOG GOOGL META NFLX UBER",
    "Telecom": "T TMUS VZ",
    "Banks & brokers": "BAC BNY C COF GS JPM MS SCHW USB WFC",
    "Payments & asset managers": "AXP BLK MA V",
    "Pharma & biotech": "ABBV AMGN BMY GILD JNJ LLY MRK PFE",
    "Health care equipment & services": "ABT CVS DHR ISRG MDT TMO UNH",
    "Consumer staples": "COST KO MDLZ MO PEP PG PM WMT",
    "Consumer discretionary": "GM HD LOW MCD SBUX TSLA",
    "Aerospace & defense": "BA GD GE LMT RTX",
    "Industrials": "CAT DE EMR GEV MMM",
    "Transport": "FDX UNP UPS",
    "Energy": "COP CVX XOM",
    "Utilities": "DUK NEE SO",
    "Materials": "LIN",
    "Real estate": "AMT",
    "Holding company": "BRK.B",
}

# Companies that moved to a new SEC registrant; history lives under the old CIK.
PREDECESSOR_CIKS = {"XOM": [34088], "BLK": [1364742]}

# Share classes of one company share a single set of filing notes.
NOTES_ALIASES = {"GOOG": "GOOGL"}

# Capital spending these companies report only under their own XBRL elements.
CUSTOM_CAPEX = {
    "COP": ("PaymentToAcquireProductiveAssetsAndInvestments",),
    "NEE": ("CapitalExpendituresIndependentPowerInvestmentsAndNuclearFuelPurchases",),  # a total
}

# The "Revenues" element holds only part of total sales for these companies.
CONTRACT_REVENUE = {"BLK", "EMR"}


def peer_group(ticker):
    for name, members in PEER_GROUPS.items():
        if ticker in members.split():
            return name
    return None


def parse_constituents(page):
    table = page[page.index('id="constituents"'):]
    table = table[: table.index("</table>")]
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)[1:]:
        cells = [
            html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
            for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)
        ]
        rows.append({"ticker": cells[0], "name": cells[1], "sector": cells[2]})
    return rows


def constituents():
    try:
        rows = parse_constituents(http.get(WIKIPEDIA).decode("utf-8"))
        if not 95 <= len(rows) <= 110:
            raise ValueError(f"unexpected constituent count {len(rows)}")
        SNAPSHOT.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    except Exception as error:  # fall back to the committed snapshot
        print(f"warning: using saved constituent list ({error})")
        rows = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for row in rows:
        row["group"] = peer_group(row["ticker"]) or row["sector"]
    return rows


def cik_map():
    data = http.get_json("https://www.sec.gov/files/company_tickers.json")
    return {item["ticker"]: item["cik_str"] for item in data.values()}
