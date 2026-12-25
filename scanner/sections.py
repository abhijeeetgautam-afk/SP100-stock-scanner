"""Extract 10-K sections used to write the per-company notes.

    python -m scanner.sections [TICKER ...]

Writes .cache/sections/TICKER_1.txt and TICKER_2.txt after `scanner.build` has run.
"""
import json
import re
import sys
from html.parser import HTMLParser

from . import http
from .build import OUTPUT, ROOT

TARGET = ROOT / ".cache" / "sections"
BLOCKS = {"p", "div", "tr", "br", "h1", "h2", "h3", "h4", "li", "table"}
# (title, start heading, end heading, characters kept)
SECTIONS = [
    ("BUSINESS", r"item\s*1\s*[.:\-—–]?\s*business", r"item\s*1a", 6000),
    ("RISK FACTORS", r"item\s*1a\s*[.:\-—–]?\s*risk\s+factors", r"item\s*(1b|1c|2)\b", 10000),
    ("MANAGEMENT DISCUSSION", r"item\s*7\s*[.:\-—–]?\s*management.{0,3}s\s+discussion", r"item\s*(7a|8)\b", 5000),
]


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag == "ix:header":
            self.hidden += 1
        elif tag in BLOCKS:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag == "ix:header":
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def to_text(document):
    parser = _Text()
    parser.feed(document.decode("utf-8", errors="replace"))
    text = "".join(parser.parts).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text))


def section(text, start, end, limit):
    """The longest span between the headings, which skips the table of contents."""
    best = ""
    for match in re.finditer(r"^\s*" + start, text, re.I | re.M):
        stop = re.compile(r"^\s*" + end, re.I | re.M).search(text, match.end())
        chunk = text[match.start(): stop.start() if stop else match.start() + limit]
        if len(chunk) > len(best):
            best = chunk
    return best[:limit]


def annual_report_exhibit(url):
    """Some filers put MD&A in a second document and only reference it from the 10-K."""
    folder, primary = url.rsplit("/", 1)
    items = http.get_json(folder + "/index.json")["directory"]["item"]
    sibling = primary.replace("_d2.htm", ".htm")
    for item in items:
        name = item["name"]
        wanted = re.search(r"ex[-_]?13|exhibit13|_d2\.htm", name, re.I) or name == sibling
        if wanted and name != primary and name.endswith(".htm"):
            return to_text(http.get(f"{folder}/{item['name']}"))
    return None


def figures_after(text, headings, limit):
    """The text following the first matching heading that is followed by real figures.

    Tables of contents and cross-references match the headings but carry few digits.
    """
    for heading in headings:
        for match in re.finditer(r"^\s*(?:" + heading + r")\b.{0,60}$", text, re.I | re.M):
            chunk = text[match.start(): match.start() + limit]
            if len(re.findall(r"\d", chunk[:6000])) > 120:
                return chunk
    return ""


def extract(url):
    text = to_text(http.get(url))
    found = {title: section(text, start, end, limit) for title, start, end, limit in SECTIONS}
    exhibit = annual_report_exhibit(url)
    full = text + "\n" + (exhibit or "")
    found["RESULTS"] = figures_after(full, [
        r"(?:consolidated )?results of operations", r"consolidated (?:operating )?results",
        r"(?:financial|operating|earnings) (?:results|highlights|performance)",
        r"summary of (?:consolidated )?(?:financial )?results", r"executive (?:summary|overview)",
        r"overview", r"(?:segment )?operating performance", r"(?:net sales|net revenues?|revenues?)",
        r"operations review",
    ], 16000)
    found["LIQUIDITY"] = figures_after(full, [
        r"(?:financial condition, )?liquidity(?: and capital (?:resources|management))?",
        r"capital resources", r"cash flows", r"financial condition",
    ], 6000)
    if len(found["RISK FACTORS"]) < 2000:
        for source in (text, exhibit or ""):
            heading = re.search(r"^\s*risk\s+factors\b.{0,30}$", source[len(source) // 20:], re.I | re.M)
            if heading:
                start = len(source) // 20 + heading.start()
                found["RISK FACTORS"] = source[start:start + 10000]
                break
    if len(found["BUSINESS"]) < 1500:
        found["BUSINESS"] = text[len(text) // 30:][:6000]
    return found


def main(only=()):
    data = json.loads(OUTPUT.read_text(encoding="utf-8"))
    TARGET.mkdir(parents=True, exist_ok=True)
    for stock in data["stocks"]:
        ticker = stock["ticker"]
        if only and ticker not in only:
            continue
        report = next((f for f in stock["filings"] if f["form"] == "10-K"), None)
        if not report:
            print(ticker, "no 10-K")
            continue
        found = extract(report["url"])
        header = (
            f"{ticker} {stock['name']} | group: {stock['group']}\n"
            f"10-K filed {report['filed']} for period {report['period']}\n{report['url']}\n"
            f"Model: {stock['rating']} (confidence {stock['confidence']}), price {stock['price']}, "
            f"fair value {stock['fair_value']}\nTTM to {stock['period_end']}: "
            f"{json.dumps(stock['metrics'])}\nAnnual: {json.dumps(stock['annual'])}\n"
            f"Warnings: {stock['warnings']}\n"
        )
        body = header + "".join(f"\n=== {title} ===\n{text}\n" for title, text in found.items())
        middle = body.rfind("\n", 0, len(body) // 2)
        (TARGET / f"{ticker}_1.txt").write_text(body[:middle], encoding="utf-8")
        (TARGET / f"{ticker}_2.txt").write_text(body[middle:], encoding="utf-8")
        print(ticker, {k[:4]: len(v) for k, v in found.items()}, flush=True)


if __name__ == "__main__":
    main(set(sys.argv[1:]))
