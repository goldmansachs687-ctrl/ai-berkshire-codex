"""Independent quote snapshots, price rules, and offline watchlist export."""

from contextlib import redirect_stderr
from decimal import Decimal, ROUND_UP, localcontext
from html.parser import HTMLParser
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from portfolio_ledger import DISCLAIMER, encode_entry, seal_entry
from watchlist_screener import main, render_terminal, scan_watchlist


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class OfflineMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.asset_urls = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "src" or (key == "href" and not value.startswith("#")):
                self.asset_urls.append(value)
            if key == "id":
                self.ids.add(value)


class WatchlistScreenerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.research = self.root / "research"
        self.research.mkdir()
        self.mandate = {
            "base_currency": "USD", "initial_nav": "1000000", "benchmark": "Test",
            "single_name_cap_pct": "18", "sector_caps_pct": {"consumer_frequency": "25", "ai_infrastructure": "20"},
            "symbol_sectors": {"AAA": "consumer_frequency", "0700.HK": "consumer_frequency",
                               "BBB": "ai_infrastructure"},
        }
        self.quotes = {
            "AAA": {"price": "75.5", "currency": "USD", "as_of": "2026-11-20T16:00:00-05:00",
                    "archetype": "fcff", "style": "quality_compounder", "source": "Frozen board", "conviction_tier": "L1"},
            "00700.HK": {"price": "20", "currency": "HKD", "as_of": "2026-11-20"},
            "BBB": {"price": "130", "currency": "USD", "as_of": "2026-11-23"},
        }
        for folder, symbol, currency, values in (
            ("alpha", "AAA", "USD", (50, 100, 150)), ("hk", "0700.HK", "HKD", (20, 40, 60)),
            ("beta", "BBB", "USD", (40, 80, 130)),
        ):
            self.make_run(folder, symbol, currency, values)

    def make_run(self, directory, symbol, currency, values):
        folder = self.research / directory
        folder.mkdir()
        write_json(folder / "run.json", {"symbol": symbol, "company": symbol})
        write_json(folder / "valuation-methods.json", {
            "symbol": symbol, "quote_currency": currency,
            "scenarios": {name: {"per_share_quote_ccy": value, "per_share": 999}
                          for name, value in zip(("bear", "base", "bull"), values)},
        })
        return folder

    def scan(self, quotes=None, **kwargs):
        return scan_watchlist(self.research, self.mandate, (), self.quotes if quotes is None else quotes, **kwargs)

    def test_frozen_quote_metrics_preferences_and_sector_ranks(self):
        data = self.scan()
        a, b, hk = data["watchlist"]
        self.assertEqual([row["symbol"] for row in (a, b, hk)], ["AAA", "BBB", "0700.HK"])
        self.assertEqual(a["valuation"]["base"], Decimal("100"))
        self.assertEqual(a["valuation"]["source"], "alpha/valuation-methods.json")
        self.assertEqual(a["base_discount_pct"], Decimal("24.5"))
        self.assertEqual(a["first_tier_distance_pct"], Decimal("-5.625"))
        self.assertEqual(a["second_tier_distance_pct"], Decimal("51.0"))
        self.assertEqual(a["reward_risk_ratio"], Decimal("2.92"))
        self.assertEqual(a["price_tier"], "first")
        self.assertEqual(a["frozen_conviction_tier"], "L1")
        self.assertEqual(a["style_profile"]["suggested_profiles"],
                         ("berkshire_core", "quality_compounder", "garp_expectation"))
        self.assertEqual(hk["style_profile"]["style"], "berkshire_core")
        self.assertEqual(hk["price_tier"], "second")
        self.assertIsNone(hk["reward_risk_ratio"])
        self.assertEqual(b["odds_status"], "no_upside")
        self.assertEqual(b["reward_risk_ratio"], Decimal("0"))
        self.assertEqual(data["sectors"][0]["best_finite_odds_symbol"], "AAA")
        self.assertEqual(data["sectors"][0]["base_discount_order"], ["0700.HK", "AAA"])
        self.assertIsNone(data["sectors"][1]["best_finite_odds_symbol"])

    def test_ambiguous_run_needs_explicit_pinned_directory(self):
        self.make_run("other", "AAA", "USD", (70, 110, 180))
        with self.assertRaisesRegex(ValueError, "expected one research run"):
            self.scan()
        chosen = self.scan({"AAA": {**self.quotes["AAA"], "run_dir": "other"}})
        self.assertEqual(chosen["watchlist"][0]["valuation"]["base"], Decimal("110"))

    def test_input_validation_rejects_currency_symbol_and_date_conflicts(self):
        for change, expected in (
            ({"as_of": "2026-11-20T16:00:00"}, "as_of"), ({"as_of": "2026-02-30"}, "as_of"),
            ({"currency": "HKD"}, "currency"), ({"run_dir": "hk"}, "symbol"),
            ({"run_dir": "../outside"}, "inside research root"), ({"style": "invented"}, "style profile"),
            ({"price": "Infinity"}, "finite decimal"),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, expected):
                self.scan({"AAA": {**self.quotes["AAA"], **change}})
        with self.assertRaisesRegex(ValueError, "duplicate quote symbol"):
            self.scan({"00700.HK": self.quotes["00700.HK"], "0700.HK": self.quotes["00700.HK"]})

    def test_optional_consensus_retains_decimal_fields_and_validates_identity(self):
        file = self.research / "alpha" / "consensus_gap.json"
        comparison = {"symbol": "AAA", "as_of_date": "2026-11-10", "currency": "USD", "consensus_source": "Demo",
                      "metrics": [{"period": "FY2027", "metric_name": "Revenue", "consensus": "2.1",
                                   "our_base": "2.3", "implied_by_price": "2.22", "gap_summary": "不同假设"}]}
        write_json(file, comparison)
        data = self.scan()
        self.assertEqual(data["watchlist"][0]["consensus_gap"]["metrics"][0]["consensus"], Decimal("2.1"))
        html = render_terminal(data)
        self.assertIn("一致预期快照", html)
        self.assertIn("data-consensus-gap", html)
        self.assertIn("FY2027 · Revenue 2.22", html)
        write_json(file, {**comparison, "symbol": "BBB"})
        with self.assertRaisesRegex(ValueError, "consensus_gap symbol"):
            self.scan()

    def test_portfolio_exposure_and_risk_use_own_marks(self):
        row = seal_entry({"entry_id": "001", "symbol": "0700.HK", "currency": "HKD", "price": "20",
                          "timestamp": "2026-11-20T16:00:00+08:00", "sector_group": "consumer_frequency",
                          "action": "OPEN", "target_pct": "3", "conviction_tier": "L1", "fx_rate": "0.128",
                          "thesis_ref": "research/report.md", "rationale": "仅测试"})
        result = scan_watchlist(self.research, self.mandate, [row], self.quotes, fx_rates={"HKD": "0.128"},
                                portfolio_quotes={"00700.HK": {"price": "40", "currency": "HKD"}},
                                what_if={"symbol": "0700.HK", "target_pct": "15"}, sandbox=True)
        self.assertEqual(result["portfolio"]["nav"], Decimal("1030000"))
        self.assertEqual(result["risk"]["scenarios"]["bear"]["stressed_nav"], Decimal("1000000"))
        self.assertEqual(result["risk"]["what_if"]["target_pct"], Decimal("15"))
        self.assertTrue(result["risk"]["what_if"]["allowed"])
        self.assertEqual(result["watchlist"][0]["sector_exposure_pct"],
                         result["watchlist"][-1]["portfolio_weight_pct"])
        self.assertIn("沙盒演练", render_terminal(result))

    def test_rulers_details_and_badges_use_frozen_inputs(self):
        rate = self.scan({"AAA": {**self.quotes["AAA"], "price": "1234.5678", "decision_details": {
            "recent_signal": "检验调拨 <10%",
            "redline": "核对现金流",
            "reverse_dcf": "反推收入增幅",
            "source": "冻结自选股对比",
        }}})
        html = render_terminal(rate)
        self.assertIn('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">', html)
        self.assertIn("1,234.57 USD", html)
        self.assertIn("<title>当前股价 1,234.5678 USD</title>", html)
        self.assertIn('<circle class="ruler-cursor" cx="226.000"', html)
        for label in ("保守值 50 USD", "一档线 80.00 USD", "基准值 100 USD", "顺利值 150 USD"):
            self.assertIn(f"<title>{label}</title>", html)
        self.assertIn("badge tier-l1", html)
        self.assertIn("badge discount-negative", html)
        self.assertIn("badge odds-neutral", html)
        self.assertIn("无上行空间", html)
        self.assertIn('data-watchlist-row', html)
        self.assertIn('aria-controls="decision-1"', html)
        self.assertIn('<details class="decision-drawer">', html)
        for entry in ("检验调拨 &lt;10%", "核对现金流", "反推收入增幅", "出处 冻结自选股对比"):
            self.assertIn(entry, html)

    def test_sector_card_uses_named_budget_and_accessible_usage(self):
        row = seal_entry({"entry_id": "001", "symbol": "AAA", "currency": "USD", "price": "75.5",
                          "timestamp": "2026-11-20T16:00:00-05:00", "sector_group": "consumer_frequency",
                          "action": "OPEN", "target_pct": "3", "conviction_tier": "L1",
                          "thesis_ref": "research/report.md", "rationale": "仅测试"})
        result = scan_watchlist(self.research, self.mandate, [row], self.quotes, sandbox=True)
        html = render_terminal(result)
        self.assertIn("<h3>居民消费频次</h3>", html)
        self.assertNotIn(">consumer_frequency<", html)
        self.assertIn('role="meter"', html)
        self.assertIn('aria-valuenow="12.00" aria-valuemax="100" aria-valuetext="3.00% / 25.00%"', html)
        self.assertIn("当前有限赔率最优", html)

    def test_render_escape_local_controls_and_fixed_decimal_rounding(self):
        data = self.scan({"AAA": {**self.quotes["AAA"], "label": '<img src="https://bad.test">'}})
        html = render_terminal(data)
        self.assertNotIn('<img src=', html)
        self.assertIn("&lt;img", html)
        markup = OfflineMarkup()
        markup.feed(html)
        self.assertEqual(markup.asset_urls, [])
        self.assertTrue({"watchlist", "baskets", "risk-xray", "sort-by", "sector-filter"} <= markup.ids)
        self.assertIn(DISCLAIMER, html)
        with localcontext() as context:
            context.prec = 6
            context.rounding = ROUND_UP
            self.assertEqual(render_terminal(self.scan({"AAA": {**self.quotes["AAA"], "label": '<img src="https://bad.test">'}})), html)

    def test_cli_frozen_quote_default_and_read_only_inputs(self):
        sandbox = self.root / "sandbox"
        sandbox.mkdir()
        write_json(sandbox / "mandate.json", self.mandate)
        write_json(sandbox / "frozen-quotes.json", self.quotes)
        (sandbox / "ledger.jsonl").write_bytes(b"")
        research_files = {path: path.read_bytes() for path in self.research.rglob("*.json")}
        command = [sys.executable, "-B", str(SCRIPTS / "watchlist_screener.py"), "--research-root", str(self.research),
                   "--portfolio-dir", str(sandbox), "--output-dir"]
        result = subprocess.run([*command, str(sandbox)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        artifact = json.loads((sandbox / "watchlist-screener.json").read_text(encoding="utf-8"))
        self.assertTrue(artifact["sandbox"])
        self.assertEqual(artifact["watchlist"][0]["reward_risk_ratio"], "2.92")
        self.assertIn("沙盒演练", (sandbox / "buy-side-terminal.html").read_text(encoding="utf-8"))
        failed = subprocess.run([*command, str(self.research / "inputs")], capture_output=True, text=True, check=False)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("cannot write inside research-root", failed.stderr)
        self.assertEqual((sandbox / "ledger.jsonl").read_bytes(), b"")
        self.assertEqual({path: path.read_bytes() for path in self.research.rglob("*.json")}, research_files)

    def test_cli_restores_existing_export_pair_on_second_replace_failure(self):
        sandbox = self.root / "sandbox"
        sandbox.mkdir()
        write_json(sandbox / "mandate.json", self.mandate)
        write_json(sandbox / "frozen-quotes.json", self.quotes)
        (sandbox / "ledger.jsonl").write_bytes(b"")
        data, terminal = sandbox / "watchlist-screener.json", sandbox / "buy-side-terminal.html"
        data.write_text("old data", encoding="utf-8")
        terminal.write_text("old terminal", encoding="utf-8")
        original_replace = Path.replace

        def reject_terminal(source, target):
            if target.resolve() == terminal.resolve():
                raise OSError("simulated terminal replace failure")
            return original_replace(source, target)

        error = StringIO()
        with patch.object(Path, "replace", reject_terminal), redirect_stderr(error):
            self.assertEqual(main([
                "--research-root", str(self.research), "--portfolio-dir", str(sandbox),
                "--output-dir", str(sandbox),
            ]), 1)
        self.assertIn("simulated terminal replace failure", error.getvalue())
        self.assertEqual(data.read_text(encoding="utf-8"), "old data")
        self.assertEqual(terminal.read_text(encoding="utf-8"), "old terminal")


if __name__ == "__main__":
    unittest.main()
