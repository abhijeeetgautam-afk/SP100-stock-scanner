"""SEC filing index, plus per-share-class share counts from raw XBRL filings."""
import xml.etree.ElementTree as ET
from datetime import date

from . import http

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{}/{}/{}"
XBRLI = "{http://www.xbrl.org/2003/instance}"
MEMBER = "{http://xbrl.org/2006/xbrldi}explicitMember"
# Visa reports class A "as converted"; Berkshire reports class A equivalents.
CLASS_MEMBERS = ("EquivalentClassAMember", "CommonClassAMember")
UNITS_PER_REPORTED_SHARE = {"BRK.B": 1500}
SHARE_TAGS = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
)


def filing_index(ciks):
    """Annual, quarterly and current reports for a company, newest first."""
    filings = []
    for cik in ciks:
        recent = http.get_json(SUBMISSIONS.format(cik))["filings"]["recent"]
        for form, filed, period, accession, document in zip(
            recent["form"], recent["filingDate"], recent["reportDate"],
            recent["accessionNumber"], recent["primaryDocument"],
        ):
            if form in ("10-K", "10-Q", "8-K"):
                url = ARCHIVE.format(cik, accession.replace("-", ""), document)
                filings.append({"form": form, "filed": filed, "period": period, "url": url})
    return sorted(filings, key=lambda f: f["filed"], reverse=True)


def key_filings(filings):
    """What the dashboard links to: latest 10-K, 10-Q and recent 8-Ks."""
    picked = []
    for form, limit in (("10-K", 1), ("10-Q", 1), ("8-K", 4)):
        picked += [f for f in filings if f["form"] == form][:limit]
    return sorted(picked, key=lambda f: f["filed"], reverse=True)


def instance_url(filing):
    return filing["url"].rsplit(".", 1)[0] + "_htm.xml"


def parse_instance(xml, form, filed, custom_capex=()):
    """Consolidated us-gaap facts of one filing, shaped like the company facts API.

    custom_capex: company-specific element names that add up to capital spending.
    """
    root = ET.fromstring(xml)
    contexts = {}
    for context in root.iter(XBRLI + "context"):
        if context.find(f".//{MEMBER}") is not None:
            continue  # segment or share-class detail
        period = context.find(XBRLI + "period")
        start = period.findtext(XBRLI + "startDate")
        end = period.findtext(XBRLI + "endDate") or period.findtext(XBRLI + "instant")
        contexts[context.get("id")] = (start, end)
    units = {
        unit.get("id"): "/".join(m.text.split(":")[-1] for m in unit.iter(XBRLI + "measure"))
        for unit in root.iter(XBRLI + "unit")
    }
    facts, capex = {}, {}
    for element in root:
        namespace, _, tag = element.tag[1:].partition("}")
        context = contexts.get(element.get("contextRef"))
        unit = units.get(element.get("unitRef"))
        if not context or not unit or not element.text:
            continue
        if tag in custom_capex:
            capex[context] = capex.get(context, 0) + float(element.text)
        if "us-gaap" not in namespace:
            continue
        entry = {"end": context[1], "val": float(element.text), "form": form, "filed": filed}
        if context[0]:
            entry["start"] = context[0]
        facts.setdefault(tag, {"units": {}})["units"].setdefault(unit, []).append(entry)
    if capex:
        facts["PaymentsToAcquireProductiveAssets"] = {"units": {"USD": [
            {"start": start, "end": end, "val": value, "form": form, "filed": filed}
            for (start, end), value in capex.items()
        ]}}
    return {"facts": {"us-gaap": facts}}


def missing_reports(filings, period_end):
    """Recent 10-Q/10-K filings for periods the company facts API has not picked up."""
    cutoff = date.fromordinal(date.fromisoformat(period_end).toordinal() + 20).isoformat()
    newer = [f for f in filings if f["form"] in ("10-K", "10-Q") and f["period"] > cutoff]
    latest = [next((f for f in newer if f["form"] == form), None) for form in ("10-Q", "10-K")]
    return [f for f in latest if f]


def report_facts(filing, custom_capex=()):
    xml = http.get(instance_url(filing), ttl=30 * 24 * 3600)
    return parse_instance(xml, filing["form"], filing["filed"], custom_capex)


def parse_class_shares(xml):
    """{(start, end): shares} for the listed share class in one XBRL instance."""
    root = ET.fromstring(xml)
    contexts = {}
    for context in root.iter(XBRLI + "context"):
        members = [m.text.split(":")[-1] for m in context.iter(MEMBER)]
        start = context.findtext(f"{XBRLI}period/{XBRLI}startDate")
        end = context.findtext(f"{XBRLI}period/{XBRLI}endDate")
        if start and len(members) == 1 and members[0] in CLASS_MEMBERS:
            contexts[context.get("id")] = (CLASS_MEMBERS.index(members[0]), start, end)
    best = {}
    for element in root:
        tag = element.tag.split("}")[-1]
        context = contexts.get(element.get("contextRef"))
        if tag in SHARE_TAGS and context and element.text:
            member_rank, start, end = context
            rank = (SHARE_TAGS.index(tag), member_rank)
            if (start, end) not in best or rank < best[(start, end)][0]:
                best[(start, end)] = (rank, float(element.text))
    return {key: value for key, (_, value) in best.items()}


def class_shares(ticker, filings, splits):
    """{period_end: split-adjusted listed-share count} from recent filings."""
    reports = [f for f in filings if f["form"] in ("10-K", "10-Q")]
    selected = reports[:1] + [f for f in reports if f["form"] == "10-K"][:5]
    found = {}
    for filing in selected:
        periods = parse_class_shares(http.get(instance_url(filing), ttl=30 * 24 * 3600))
        factor = 1.0
        for split_date, ratio in splits:
            if split_date > filing["filed"]:
                factor *= ratio
        # Shortest period first, so each period end takes its latest quarter.
        for (start, end), value in sorted(
            periods.items(), key=lambda item: date.fromisoformat(item[0][1]) - date.fromisoformat(item[0][0])
        ):
            found.setdefault(end, value * factor * UNITS_PER_REPORTED_SHARE.get(ticker, 1))
    return found
