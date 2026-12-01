"""Verify the public case without credentials, even in a standalone export."""

from copy import deepcopy
from datetime import datetime
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re
import subprocess
import unittest

from engines.risk_xray import evaluate_risk


HERE = Path(__file__).resolve().parent
FIXTURE_PATH = HERE / "fixture.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
MARKET = FIXTURE["market"]
HERO = FIXTURE["hero_symbol"]
MODEL = FIXTURE["model"]
D = Decimal
ONE = D(1)
CENT = D("0.01")
SIX_PLACES = D("0.000001")
SCENARIOS = ("bear", "first_tier", "base", "bull")


def revenue_at(year, growth):
    return D(MODEL["revenue_usdm"]) * (ONE + growth) ** year


def fcff_value(growth, cash_conversion):
    """Independently reproduce the capped terminal FCFF in the demo."""
    with localcontext() as context:
        context.prec = 48
        years = MODEL["years"]
        wacc = D(MODEL["wacc"])
        g = D(MODEL["terminal_growth"])
        roic = D(MODEL["terminal_incremental_roic"])
        margin = D(MODEL["nopat_margin"])
        annual_pv = sum(
            revenue_at(year, growth) * margin * cash_conversion / (ONE + wacc) ** year
            for year in range(1, years + 1)
        )
        terminal_nopat = revenue_at(years, growth) * margin * (ONE + g)
        terminal_fcf = terminal_nopat * min(cash_conversion, ONE - g / roic)
        terminal_pv = terminal_fcf / (wacc - g) / (ONE + wacc) ** years
        credited_cash = D(MODEL["net_cash_usdm"]) * D(MODEL["net_cash_credit"])
        return (annual_pv + terminal_pv + credited_cash) / D(MODEL["shares_m"])


def proposal_market(target):
    adjusted = deepcopy(MARKET)
    position = adjusted["positions"][HERO]
    target_value = D(MARKET["nav"]) * target / 100
    adjusted["cash"] = str(D(adjusted["cash"]) + D(position["market_value"]) - target_value)
    position["market_value"] = str(target_value)
    position["quantity"] = str(target_value / D(position["price"]))
    return adjusted


def stress_nav(market, scenario):
    return sum(
        D(holding["quantity"]) * D(holding["fx_rate"]) * D(market["candidates"][symbol][scenario])
        for symbol, holding in market["positions"].items()
    ) + D(market["cash"])


class PublicFixtureTest(unittest.TestCase):
    def test_only_fictional_named_securities_and_source_cards(self):
        self.assertTrue(FIXTURE["synthetic"])
        self.assertEqual(FIXTURE["schema_version"], 1)
        self.assertEqual(len(MARKET["candidates"]), 3)
        for symbol, company in MARKET["candidates"].items():
            self.assertRegex(symbol, r"^DEMO-[A-Z]{2}$")
            self.assertTrue(company["company"] and company["company_en"])
        text = FIXTURE_PATH.read_text(encoding="utf-8")
        self.assertNotRegex(text, re.compile(r"https?://|file:/|/Users/|公司研报|(?:\bPDD\b|\bNVDA\b|\bCOST\b)"))
        sources = FIXTURE["sources"]
        self.assertEqual(len(FIXTURE["roles"]), 4)
        self.assertEqual(len(FIXTURE["debate"]), 2)
        self.assertEqual(len(FIXTURE["report"]), 3)
        for item in [*FIXTURE["roles"], *FIXTURE["debate"], FIXTURE["earnings"]]:
            source = sources[item["source_id"]]
            self.assertEqual(set(source["title"]), {"zh", "en"})
            self.assertEqual(set(source["note"]), {"zh", "en"})

    def test_reverse_dcf_prices_back_to_quote_and_revenue_anchors(self):
        y1, y5, cagr = FIXTURE["reverse_dcf"]["rows"]
        growth = D(cagr["implied"]) / 100
        self.assertEqual(fcff_value(growth, D("0.90")).quantize(CENT), D(MARKET["candidates"][HERO]["price"]))
        self.assertEqual(D(cagr["consensus"]) / 100, sorted(D(value) for value in MODEL["consensus_growth_inputs"])[1])
        self.assertEqual(D(cagr["our_base"]) / 100, D(MODEL["scenarios"]["base"]["revenue_growth"]))
        for column in ("implied", "consensus", "our_base"):
            for year, anchor in ((1, y1), (5, y5)):
                with self.subTest(column=column, year=year):
                    self.assertAlmostEqual(revenue_at(year, D(cagr[column]) / 100), D(anchor[column]), places=5)

    def test_earnings_reestimate_crosses_price_threshold_without_invalidation(self):
        earnings = FIXTURE["earnings"]
        self.assertLess(datetime.fromisoformat(earnings["freeze_as_of"]), datetime.fromisoformat(earnings["release_as_of"]))
        candidate = MARKET["candidates"][HERO]
        for scenario, params in MODEL["scenarios"].items():
            expected = fcff_value(D(params["revenue_growth"]), D(params["cash_conversion"]))
            self.assertEqual(expected.quantize(SIX_PLACES), D(candidate[scenario]))
        prior_value = fcff_value(D("0.14"), D("0.90"))
        metric = earnings["metrics"][1]
        self.assertEqual(D(metric["baseline"]), D("5.28") / D(6) * 100)
        self.assertEqual(D(metric["actual"]), D("5.88") / D(7) * 100)
        self.assertEqual(earnings["parameter"]["before"], metric["forecast"])
        self.assertEqual(earnings["parameter"]["after"], metric["actual"])
        revised_value = fcff_value(D("0.14"), D(metric["actual"]) / 100)
        revised = earnings["updated_valuation"]
        self.assertEqual(revised_value.quantize(SIX_PLACES), D(revised["base"]))
        for value, first_tier in ((prior_value, candidate["first_tier"]), (revised_value, revised["first_tier"])):
            self.assertEqual((value * D("0.80")).quantize(SIX_PLACES), D(first_tier))
        self.assertLess(D(revised["first_tier"]), D(candidate["price"]))
        self.assertLess(D(candidate["price"]), D(candidate["first_tier"]))
        self.assertGreater(D(metric["actual"]), D(MODEL["cash_conversion_floor_pct"]))
        self.assertEqual(MODEL["quarters_to_invalidate"], 2)
        for scenario in ("bear", "bull"):
            self.assertEqual(candidate[scenario], revised[scenario])

    def test_exposure_reconciles_and_target_exercises_both_outcomes(self):
        nav = D(MARKET["nav"])
        self.assertEqual(D(MARKET["cash"]) + sum(D(p["market_value"]) for p in MARKET["positions"].values()), nav)
        self.assertEqual(stress_nav(MARKET, "bear").quantize(CENT), D("964254.45"))
        for target, combined in ((D(10), D(22)), (D(15), D(27))):
            with self.subTest(target=target):
                adjusted = proposal_market(target)
                self.assertEqual(sum(D(p["market_value"]) for p in adjusted["positions"].values()) * 100 / nav, combined)
                self.assertEqual(combined <= D(MARKET["sector_caps_pct"]["network_services"]), target == D(10))
                self.assertLess(target, D(MARKET["single_name_cap_pct"]))
                self.assertGreater(D(adjusted["cash"]), D(0))
                self.assertLess(stress_nav(adjusted, "bear"), stress_nav(MARKET, "bear"))

    def test_browser_and_python_engines_agree_in_every_scenario(self):
        browser_probe = """
const { prepare, calculate, format } = require(process.argv[1]);
const market = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const book = prepare(market);
const hero = market.selected_symbol;
console.log(JSON.stringify([3, 10, 13, 15, 18, 19].map(target => {
    const result = calculate(book, hero, target);
    return {
        target, issues: result.issues, before: {}, after: {},
        ...Object.fromEntries(['before', 'after'].map(state => [
            state, Object.fromEntries(result.values.map(row => [row.key, format(row[state].nav, 2, false, false)])),
        ])),
    };
})));
"""
        risk_js = HERE / "engines/risk_xray_live.js"
        result = subprocess.run(["node", "-e", browser_probe, str(risk_js)], input=json.dumps(MARKET),
                                text=True, capture_output=True, check=True)
        before = evaluate_risk(MARKET, MARKET["candidates"])["scenarios"]
        for trial in json.loads(result.stdout):
            target = D(trial["target"])
            with self.subTest(target=target):
                proposal = evaluate_risk(MARKET, MARKET["candidates"], {"symbol": HERO, "target_pct": target})["what_if"]
                self.assertEqual(trial["issues"], proposal["block_reasons"])
                adjusted = proposal_market(target)
                after = evaluate_risk(adjusted, MARKET["candidates"])["scenarios"]
                for scenario in SCENARIOS:
                    for state, expected, summary in (("before", before, MARKET), ("after", after, adjusted)):
                        value = D(trial[state][scenario])
                        self.assertEqual(value, expected[scenario]["stressed_nav"].quantize(CENT))
                        self.assertEqual(value, stress_nav(summary, scenario).quantize(CENT))


if __name__ == "__main__":
    unittest.main()
