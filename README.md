# S&P 100 Stock Scanner

A dashboard that rates every S&P 100 stock **Overvalued**, **Fairly valued** or **Undervalued**, using financial
statements from SEC EDGAR and market prices from Yahoo Finance.

> **Not investment advice.** Ratings are automated estimates for research and education. They can be badly wrong.

## What you get

- A rating, fair value estimate and confidence level for each stock, with every method shown
- Key ratios, five years of annual figures and a price chart
- Written notes from each company's latest 10-K (business, financials, risks, view on the rating)
- Links to the latest 10-K, 10-Q and 8-K filings

## Method

| View | Weight | How |
| --- | --- | --- |
| Own history | 40% | Median multiple over five fiscal years, applied to the latest twelve months |
| Peers | 30% | Median multiple of similar S&P 100 companies |
| Intrinsic | 30% | Discounted cash flow after stock-based pay; return on equity for banks and Berkshire |

Multiples are P/E, price/free cash flow and EV/EBITDA; P/E and price/book for banks; price/book for Berkshire;
price/FFO (approximate) and EV/EBITDA for American Tower. Price/sales is used when profits cannot be.
A view more than 3x above or below the price is capped, and a view without usable data is dropped.

More than 15% above fair value is **Overvalued**, more than 15% below is **Undervalued**.

One-off and investment gains are removed from earnings. Assumptions (risk-free rate, equity premium, terminal
growth, thresholds) are at the top of [scanner/valuation.py](scanner/valuation.py).

### Limitations

- Peer and history comparisons are relative: they cannot show that a whole market or industry is expensive.
- Cyclical businesses can look cheap at peak earnings.
- XBRL tagging differs between companies, so individual figures can be wrong. Check the filing.
- Banks, insurers, REITs and companies with lending arms are harder to value.
- The notes are AI-written from extracts of each 10-K (business, risk factors and management discussion), not the
  whole filing. They do not refresh automatically; the site flags notes older than the latest 10-K.

## Run it locally

Requires Python 3.10+ and no third-party packages. SEC requires a contact email on automated requests.

On Windows, double-click [Launch Stock Scanner.bat](Launch%20Stock%20Scanner.bat) to open the dashboard locally.

```powershell
$env:SEC_CONTACT_EMAIL = "you@example.com"
python -m scanner.build                 # all stocks, writes docs/data/stocks.json
python -m http.server 8000 -d docs      # open http://localhost:8000
python -m unittest discover -s tests
```

Downloads are cached in `.cache/` for 12 hours (about 500 MB).

`python -m scanner.sections TICKER` extracts 10-K text into `.cache/sections/` for updating `notes/TICKER.json`.

## Automatic updates

[.github/workflows/refresh.yml](.github/workflows/refresh.yml) refreshes the data and deploys to GitHub Pages on
weekdays. It needs a repository secret named `SEC_CONTACT_EMAIL` and Pages set to **GitHub Actions**.
GitHub pauses scheduled workflows after 60 days without repository activity; re-enable it from the Actions tab.
If a data source blocks the run, the last committed data is published and the run shows a warning.

## Project layout

| Path | Contents |
| --- | --- |
| `scanner/` | Data download, financial statement extraction, valuation |
| `notes/` | Per-company 10-K notes |
| `docs/` | Static website and generated data |
| `tests/` | Unit tests |
