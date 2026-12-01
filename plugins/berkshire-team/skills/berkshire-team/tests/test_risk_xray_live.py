from decimal import Decimal
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from risk_xray import evaluate_risk
from risk_xray_live import build_live_market, render_live_risk


GROUP = "china_online_consumer"
DECIMAL = Decimal


def inputs(*, portfolio=("30000", "0"), cap="25", cash="970000", foreign_fx="0.128"):
    watchlist = [
        {
            "symbol": "AAA", "company": "示例甲", "sector_group": GROUP,
            "quote": {"price": "52", "currency": "USD"},
            "valuation": {"bear": "42.1234567890123456789012345678", "first_tier": "62.4",
                          "base": "78", "bull": "104"},
        },
        {
            "symbol": "9987.HK", "company": "示例乙", "sector_group": GROUP,
            "quote": {"price": "160", "currency": "HKD"},
            "valuation": {"bear": "120", "first_tier": "168",
                          "base": "210", "bull": "275"},
        },
    ]
    rates = {"HKD": foreign_fx} if foreign_fx is not None else {}
    holdings = {}
    valuations = {}
    for row, amount in zip(watchlist, portfolio):
        symbol, quote = row["symbol"], row["quote"]
        valuations[symbol] = {"currency": quote["currency"], **row["valuation"]}
        if amount == "0":
            continue
        rate = DECIMAL("1") if quote["currency"] == "USD" else DECIMAL(rates[quote["currency"]])
        holdings[symbol] = {
            **quote, "sector_group": GROUP, "fx_rate": rate, "market_value": DECIMAL(amount),
            "quantity": DECIMAL(amount) / (DECIMAL(quote["price"]) * rate),
        }
    summary = {
        "base_currency": "USD", "nav": DECIMAL("1000000"), "cash": DECIMAL(cash),
        "positions": holdings, "single_name_cap_pct": "18", "sector_caps_pct": {GROUP: cap},
    }
    risk = evaluate_risk(summary, valuations)
    return build_live_market(summary, risk, watchlist, fx_rates=rates), summary, valuations


class LiveRiskHTMLTests(unittest.TestCase):
    def test_render_escapes_script_end_and_preserves_large_integers(self):
        market, _, _ = inputs()
        market["nav"] = 9007199254740993
        market["candidates"]["AAA"]["company"] = "</script><img src=x>"
        document = render_live_risk(market)
        self.assertIn("data-risk-live", document)
        self.assertIn('viewBox="0 0 680 304"', document)
        self.assertIn('type="range" min="0" max="18"', document)
        self.assertIn("保守情景单票净值贡献", document)
        self.assertNotIn("</script><img src=x>", document)
        payload = re.search(r'<script data-live-market type="application/json">(.*?)</script>', document).group(1)
        values = json.loads(payload)
        self.assertEqual(values["nav"], "9007199254740993")
        self.assertEqual(values["candidates"]["AAA"]["company"], "</script><img src=x>")
        self.assertIn("中国线上消费与商家投放", values["sector_labels"].values())

    def test_prefers_held_marks_and_synthesizes_candidates_for_holdings(self):
        _, summary, valuations = inputs()
        risk = evaluate_risk(summary, valuations, {"symbol": "AAA", "target_pct": "15"})
        data = build_live_market(summary, risk)
        self.assertEqual(data["selected_symbol"], "AAA")
        self.assertEqual(data["target_pct"], DECIMAL("15"))
        self.assertEqual(data["candidates"]["AAA"]["price"], "52")
        self.assertEqual(data["candidates"]["AAA"]["bear"], DECIMAL(valuations["AAA"]["bear"]))


@unittest.skipUnless(shutil.which("node"), "Node is needed to test the offline browser's BigInt engine")
class LiveRiskMathTests(unittest.TestCase):
    def run_simulator(self, market, symbol, target):
        code = """
const fs = require("node:fs");
const live = require(process.argv[1]);
const {market, symbol, target} = JSON.parse(fs.readFileSync(0, "utf8"));
const outcome = live.calculate(live.prepare(market), symbol, target);
const point = (entry) => entry && [
  live.format(entry.nav), live.format(entry.drawdown, 8),
  live.format(entry.contribution)
];
console.log(JSON.stringify({
  allowed: outcome.allowed,
  issues: outcome.issues,
  sector: live.format(outcome.projected),
  cash: live.format(outcome.cashAfter),
  delta: outcome.drawdownDelta && live.format(outcome.drawdownDelta, 8),
  rows: Object.fromEntries(outcome.values.map(row => [row.key, [point(row.before), point(row.after)]])),
  format: [
    live.format(live.decimal("993870.79")),
    live.format(live.decimal("-6129.21")),
    live.format(live.decimal("0.005")),
    live.format(live.decimal("1.015")),
  ],
}));
"""
        proc = subprocess.run(
            ["node", "-e", code, str(SCRIPTS / "risk_xray_live.js")],
            input=json.dumps({"market": market, "symbol": symbol, "target": target}, default=str),
            text=True, capture_output=True, check=True,
        )
        return json.loads(proc.stdout)

    def test_browser_matches_decimal_python_for_default_preview_and_25_percent_boundary(self):
        market, summary, valuations = inputs(portfolio=("30000", "100000"), cash="870000")
        live = self.run_simulator(market, "AAA", "15")
        expected = evaluate_risk(summary, valuations, {"symbol": "AAA", "target_pct": "15"})["what_if"]
        self.assertEqual(live["allowed"], expected["allowed"])
        self.assertEqual(live["sector"], "25.00")
        self.assertEqual(live["cash"], f"{expected['cash_after']:,.2f}")
        for case in ("bear", "first_tier"):
            for i, period in enumerate(("before", "after")):
                outcome = expected[period][case]
                self.assertEqual(live["rows"][case][i], [
                    f"{outcome['stressed_nav']:,.2f}",
                    f"{outcome['drawdown_pct']:.8f}",
                    f"{outcome['by_symbol']['AAA']['change_amount']:,.2f}".replace("-", "−"),
                ])
        self.assertEqual(live["delta"], f"{expected['change']['bear']['drawdown_pct']:.8f}")
        self.assertEqual(live["format"], ["993,870.79", "−6,129.21", "0.00", "1.02"])
        self.assertEqual(set(live["rows"]), {"bear", "first_tier", "base", "bull"})

    def test_three_caps_and_missing_exchange_rate(self):
        market, _, _ = inputs(portfolio=("30000", "100000"), cash="870000", cap="20")
        self.assertTrue(self.run_simulator(market, "AAA", "10")["allowed"])
        self.assertEqual(self.run_simulator(market, "AAA", "10.0000000000001")["issues"], ["sector_cap"])
        self.assertEqual(self.run_simulator(market, "AAA", "18.01")["issues"], ["single_name_cap", "sector_cap"])
        market["cash"] = "10"
        self.assertEqual(self.run_simulator(market, "AAA", "15")["issues"], ["sector_cap", "insufficient_cash"])
        self.assertIsNone(self.run_simulator(market, "AAA", "15")["rows"]["bear"][1])
        no_fx, _, _ = inputs(foreign_fx=None)
        blocked = self.run_simulator(no_fx, "9987.HK", "10")
        self.assertEqual(blocked["issues"], ["missing_fx"])
        self.assertIsNone(blocked["rows"]["bull"][1])
