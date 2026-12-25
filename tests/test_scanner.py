import unittest

from scanner import filings, fundamentals, valuation


def span(start, end, val, filed="2026-01-01"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": "10-Q"}


class TrailingTwelveMonths(unittest.TestCase):
    def test_adds_current_year_to_date_and_removes_prior(self):
        periods = {
            (e["start"], e["end"]): e
            for e in (
                span("2025-01-01", "2025-12-31", 100),
                span("2025-01-01", "2025-09-30", 70),
                span("2026-01-01", "2026-09-30", 90),
                span("2026-07-01", "2026-09-30", 35),
            )
        }
        self.assertEqual(fundamentals.ttm_of(periods), (120, "2026-09-30"))

    def test_share_counts_in_millions_are_scaled_and_split_adjusted(self):
        entry = span("2025-01-01", "2025-12-31", 715, filed="2026-02-01")
        document = {"facts": {"us-gaap": {"WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {"shares": [entry]}}}}}
        facts = fundamentals.Facts([document], [("2026-06-01", 2.0)])
        self.assertEqual(facts.shares_by_end(), {"2025-12-31": 1_430_000_000})


class AnnualHistory(unittest.TestCase):
    def test_rolling_years_reported_in_quarterly_filings_are_not_fiscal_years(self):
        fiscal = {**span("2025-01-01", "2025-12-31", 100), "form": "10-K"}
        rolling = span("2025-04-01", "2026-03-31", 110)
        document = {"facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [fiscal, rolling]}}}}}
        self.assertEqual(fundamentals.Facts([document]).fiscal_year_ends(), {"2025-12-31"})


class CoreEarnings(unittest.TestCase):
    def test_missing_capital_spending_is_not_treated_as_zero(self):
        self.assertIsNone(valuation.bases({"cfo": 100, "capex": None}, {})["pfcf"])
    def test_investment_gains_do_not_lift_earnings_above_operations(self):
        net, _ = valuation.core_earnings({"net_income": 200, "operating_income": 100})
        self.assertAlmostEqual(net, 83)

    def test_material_disposal_gain_is_removed(self):
        net, operating = valuation.core_earnings(
            {"net_income": 90, "operating_income": 120, "disposal_gains": 100})
        self.assertEqual(operating, 20)
        self.assertAlmostEqual(net, 7)


class Valuation(unittest.TestCase):
    def test_rating_band(self):
        self.assertEqual(
            [valuation.rating_for(gap) for gap in (-0.16, -0.15, 0.15, 0.16)],
            ["Undervalued", "Fairly valued", "Fairly valued", "Overvalued"],
        )

    def test_ev_multiple_round_trips_through_net_debt(self):
        amounts = {"ev_ebitda": 100, "net_debt": 200}
        ratio = valuation.multiple("ev_ebitda", 800, amounts)
        self.assertEqual(valuation.implied_price("ev_ebitda", ratio, amounts, 10), 80)


class ShareClasses(unittest.TestCase):
    XML = b"""<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:d="http://xbrl.org/2006/xbrldi"
      xmlns:us-gaap="http://fasb.org/us-gaap/2025">
      <context id="a"><entity><segment><d:explicitMember dimension="x">us-gaap:CommonClassAMember</d:explicitMember>
        </segment></entity><period><startDate>2026-01-01</startDate><endDate>2026-09-30</endDate></period></context>
      <context id="all"><entity/><period><startDate>2026-01-01</startDate><endDate>2026-09-30</endDate></period></context>
      <unit id="s"><measure>shares</measure></unit>
      <us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding contextRef="a" unitRef="s">19</us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding>
      <us-gaap:Revenues contextRef="all" unitRef="s">5</us-gaap:Revenues>
    </xbrl>"""

    def test_reads_listed_class_and_keeps_consolidated_facts_separate(self):
        self.assertEqual(filings.parse_class_shares(self.XML), {("2026-01-01", "2026-09-30"): 19.0})
        gaap = filings.parse_instance(self.XML, "10-Q", "2026-10-30")["facts"]["us-gaap"]
        self.assertEqual(list(gaap), ["Revenues"])

    def test_company_specific_capital_spending_elements_are_added_up(self):
        xml = self.XML.replace(b"</xbrl>", b"""<c:PlantA xmlns:c="http://example.com/co" contextRef="all"
            unitRef="s">3</c:PlantA><c:PlantB xmlns:c="http://example.com/co" contextRef="all"
            unitRef="s">4</c:PlantB></xbrl>""")
        gaap = filings.parse_instance(xml, "10-K", "2026-02-01", ("PlantA", "PlantB"))["facts"]["us-gaap"]
        self.assertEqual(gaap["PaymentsToAcquireProductiveAssets"]["units"]["USD"][0]["val"], 7)


if __name__ == "__main__":
    unittest.main()
