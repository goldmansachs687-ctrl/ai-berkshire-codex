"""Verify Decimal scenario shocks and hypothetical portfolio sizing."""

from copy import deepcopy
from decimal import Decimal, ROUND_DOWN, ROUND_UP, localcontext
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from consensus_gap import evaluate_conviction_tier
from portfolio_ledger import GENESIS_HASH, seal_entry, summarize_portfolio
from risk_xray import (
    evaluate_risk, load_valuation_snapshot, render_risk_html, render_risk_markdown,
)


D = Decimal
BASKET = "china_online_consumer"
OTHER_BASKET = "china_brand_consumer"


def example():
    portfolio = {
        "base_currency": "USD", "nav": D("1000"), "cash": D("850"),
        "single_name_cap_pct": D("18"), "sector_caps_pct": {BASKET: D("25"), OTHER_BASKET: D("20")},
        "sector_exposures_pct": {BASKET: D("15"), OTHER_BASKET: D("0")},
        "symbol_sectors": {"AAA": BASKET, "9987.HK": BASKET, "9985.HK": OTHER_BASKET},
        "positions": {
            "AAA": {
                "symbol": "AAA", "sector_group": BASKET, "currency": "USD", "quantity": D("3"),
                "price": D("10"), "fx_rate": D("1"), "market_value": D("30"), "weight_pct": D("3"),
            },
            "9987.HK": {
                "symbol": "9987.HK", "sector_group": BASKET, "currency": "HKD", "quantity": D("20"),
                "price": D("50"), "fx_rate": D("0.12"), "market_value": D("120"), "weight_pct": D("12"),
            },
        },
    }
    valuations = {
        "AAA": {"currency": "USD", "bear": "5", "base": "10", "bull": "15"},
        "09987.HK": {"currency": "HKD", "bear": "25", "base": "40", "bull": "75"},
    }
    return portfolio, valuations


def paper_entry(rows, symbol, price, target_pct, **overrides):
    return seal_entry({
        "entry_id": str(len(rows)), "timestamp": "2026-12-01T09:30:00+08:00",
        "symbol": symbol, "sector_group": BASKET, "action": "OPEN", "currency": "USD",
        "price": price, "target_pct": target_pct, "conviction_tier": "L1",
        "rationale": "Test fixture", "thesis_ref": "report.md", **overrides,
    }, rows[-1]["entry_hash"] if rows else GENESIS_HASH)


def paper_mandate():
    return {
        "base_currency": "USD", "initial_nav": "1000", "benchmark": "TEST",
        "single_name_cap_pct": "18", "sector_caps_pct": {BASKET: "25"},
    }


class RiskScenarioTests(unittest.TestCase):
    def test_all_scenarios_and_contributions(self):
        portfolio, valuations = example()
        result = evaluate_risk(portfolio, valuations)
        expected = {
            "bear": ("925", "-75", "-7.5", "7.5"),
            "base": ("976", "-24", "-2.4", "2.4"),
            "bull": ("1075", "75", "7.5", "0"),
            "first_tier": ("950.8", "-49.2", "-4.92", "4.92"),
        }
        for name, fields in expected.items():
            with self.subTest(name=name):
                case = result["scenarios"][name]
                self.assertEqual(
                    tuple(case[key] for key in ("stressed_nav", "change_amount", "change_pct", "drawdown_pct")),
                    tuple(map(D, fields)),
                )
                self.assertEqual(sum(row["change_amount"] for row in case["by_symbol"].values()), D(fields[1]))
                self.assertEqual(case["by_sector"][BASKET]["change_amount"], D(fields[1]))
        self.assertEqual(result["scenarios"]["bear"]["by_symbol"]["9987.HK"]["change_amount"], D("-60"))
        self.assertEqual(result["disclaimer"], "实际交易与仓位由投资者决定")

    def test_no_shock_preserves_repeating_fractional_position_mark(self):
        portfolio, valuations = example()
        portfolio["positions"]["AAA"]["price"] = D("9")
        portfolio["positions"]["AAA"]["quantity"] = D("3.3333333333333333333333333333333333333333333333")
        valuations["AAA"]["base"] = "9"
        result = evaluate_risk(portfolio, valuations)
        self.assertEqual(result["scenarios"]["base"]["by_symbol"]["AAA"]["change_amount"], D(0))

    def test_repricing_cancels_repeating_per_share_fraction_before_division(self):
        portfolio, valuations = example()
        portfolio["positions"]["AAA"].update(price=D("3"), quantity=D("10"))
        valuations["AAA"]["bear"] = "2"
        result = evaluate_risk(portfolio, valuations)
        self.assertEqual(result["scenarios"]["bear"]["by_symbol"]["AAA"]["change_amount"], D("-10"))

    def test_uses_fixed_decimal_precision(self):
        portfolio, valuations = example()
        valuations["AAA"]["bear"] = "4.12345678901234567890"
        with localcontext() as context:
            context.prec = 6
            low_precision = evaluate_risk(portfolio, valuations)
        with localcontext() as context:
            context.prec = 28
            high_precision = evaluate_risk(portfolio, valuations)
        self.assertEqual(low_precision, high_precision)
        self.assertEqual(high_precision["scenarios"]["bear"]["change_amount"], D("-77.62962963296296296330"))

    def test_empty_portfolio_keeps_cash_in_each_scenario(self):
        result = evaluate_risk({"base_currency": "USD", "nav": 500, "cash": 500, "positions": {}}, {})
        self.assertTrue(all(case["stressed_nav"] == D(500) for case in result["scenarios"].values()))
        self.assertIn("组合暂无持仓", render_risk_html(result))

    def test_fails_on_missing_or_different_currency(self):
        portfolio, valuations = example()
        with self.assertRaisesRegex(ValueError, "missing comparable valuation.*9987.HK"):
            evaluate_risk(portfolio, {"AAA": valuations["AAA"]})
        valuations["09987.HK"]["currency"] = "CNY"
        with self.assertRaisesRegex(ValueError, "must match its quote currency HKD"):
            evaluate_risk(portfolio, valuations)

    def test_inconsistent_nav_is_rejected(self):
        portfolio, valuations = example()
        portfolio["nav"] = D("1001")
        with self.assertRaisesRegex(ValueError, "NAV must reconcile"):
            evaluate_risk(portfolio, valuations)

    def test_ledger_nav_reconciles_after_reverse_order_fractional_fills(self):
        entries = []
        for symbol, price, target in (("Z", "17.12", "5.07"), ("Y", "12.21", "6.77"), ("X", "16.11", "3.71")):
            entries.append(paper_entry(entries, symbol, price, target))
        quotes = {"Z": "18.33", "Y": "17.71", "X": "12.73"}
        values = {s: {"currency": "USD", "bear": "6", "base": "10", "bull": "15"} for s in quotes}
        summary = summarize_portfolio(paper_mandate(), entries, quotes)
        risk = evaluate_risk(summary, values)
        self.assertEqual(risk["nav"], summary["nav"])
        reordered = {**summary, "positions": dict(reversed(tuple(summary["positions"].items())))}
        self.assertEqual(evaluate_risk(reordered, values), risk)

    def test_sizing_blocked_at_sector_limit_still_shows_hypothetical(self):
        portfolio, valuations = example()
        original = deepcopy(portfolio)
        proposal = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": "15"})["what_if"]
        self.assertFalse(proposal["allowed"])
        self.assertEqual(proposal["block_reasons"], ["sector_cap"])
        self.assertEqual(proposal["conviction_inputs"]["sector_exposure_pct"], D("27"))
        self.assertEqual(proposal["cash_after"], D("730"))
        self.assertEqual(proposal["after"]["bear"]["change_amount"], D("-135"))
        self.assertEqual(proposal["change"]["bear"], {"change_amount": D("-60"), "drawdown_pct": D("6")})
        self.assertEqual(proposal["change"]["first_tier"]["change_amount"], D("-24"))
        self.assertEqual(portfolio, original)

    def test_cross_currency_sizing_replays_the_same_other_marks(self):
        mandate = paper_mandate()
        entries = [paper_entry([], "AAA", "10", "3")]
        entries.append(paper_entry(entries, "9987.HK", "10", "15", currency="HKD", fx_rate="0.1"))
        quotes = {"AAA": "10", "9987.HK": {"price": "4", "currency": "HKD"}}
        summary = summarize_portfolio(mandate, entries, quotes, {"HKD": "0.125"})
        valuations = {
            "AAA": {"currency": "USD", "bear": "8", "base": "16", "bull": "25"},
            "9987.HK": {"currency": "HKD", "bear": "3.2", "base": "5.6", "bull": "8"},
        }
        proposed = evaluate_risk(summary, valuations, {"symbol": "AAA", "target_pct": "15"})["what_if"]
        self.assertTrue(proposed["allowed"])
        self.assertEqual(summary["nav"], D("925"))
        self.assertEqual(proposed["replay_marks"], {
            "9987.HK": {"currency": "HKD", "price": D("4"), "fx_rate": D("0.125")},
        })
        no_marks = paper_entry(entries, "AAA", "10", "15", action="ADD")
        with self.assertRaisesRegex(ValueError, "sector cap"):
            summarize_portfolio(mandate, [*entries, no_marks])

        entry = paper_entry(entries, "AAA", "10", "15", action="ADD", marks=proposed["replay_marks"])
        replayed = summarize_portfolio(mandate, [*entries, entry])
        self.assertEqual(replayed["cash"], proposed["cash_after"])
        self.assertEqual(replayed["sector_exposures_pct"][BASKET], proposed["conviction_inputs"]["sector_exposure_pct"])
        result = evaluate_risk(replayed, valuations)
        self.assertEqual(result["scenarios"]["bear"]["stressed_nav"], D("882.25"))
        for key in ("bear", "first_tier"):
            self.assertEqual(result["scenarios"][key], proposed["after"][key])

    def test_exact_cap_vs_over_cap_drives_portfolio_aware_conviction(self):
        portfolio, valuations = example()
        portfolio["sector_caps_pct"][BASKET] = D("20")
        shared = {
            "current_price": 10, "first_tier_price": 11, "second_tier_price": 5,
            "reward_risk_ratio": 5, "core_facts_verified": True, "cashflow_floor_verified": True,
            "confirmed_quarters": 1,
        }
        at_cap = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": 8})["what_if"]
        over_cap = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": "8.0001"})["what_if"]
        self.assertTrue(at_cap["allowed"])
        self.assertEqual(at_cap["conviction_inputs"]["sector_exposure_pct"], D("20"))
        self.assertEqual(evaluate_conviction_tier(**shared, **at_cap["conviction_inputs"])["tier"], "L3")
        self.assertFalse(over_cap["allowed"])
        self.assertEqual(evaluate_conviction_tier(**shared, **over_cap["conviction_inputs"])["tier"], "L2")

    def test_single_name_and_cash_blocks_are_separate(self):
        portfolio, valuations = example()
        proposal = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": 19})["what_if"]
        self.assertEqual(proposal["block_reasons"], ["single_name_cap", "sector_cap"])
        self.assertIsNotNone(proposal["after"])
        proposal = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": 95})["what_if"]
        self.assertIn("insufficient_cash", proposal["block_reasons"])
        self.assertIsNone(proposal["after"])

    def test_new_foreign_position_requires_explicit_rate(self):
        portfolio, valuations = example()
        valuations["9985.HK"] = {"currency": "HKD", "bear": 10, "base": 20, "bull": 30}
        entry = {"symbol": "9985.HK", "sector_group": OTHER_BASKET, "target_pct": 12, "currency": "HKD", "price": 20}
        with self.assertRaisesRegex(ValueError, "fx_rate"):
            evaluate_risk(portfolio, valuations, entry)
        result = evaluate_risk(portfolio, valuations, {**entry, "fx_rate": "0.12"})["what_if"]
        self.assertTrue(result["allowed"])
        self.assertEqual(result["after"]["bear"]["by_symbol"]["9985.HK"]["change_amount"], D("-60"))
        with self.assertRaisesRegex(ValueError, "not assigned"):
            evaluate_risk(portfolio, valuations, {**entry, "sector_group": BASKET, "fx_rate": "0.12"})

    def test_invalid_new_position_sector_field_is_a_value_error(self):
        portfolio, valuations = example()
        proposal = {"symbol": "9985.HK", "sector_group": [], "target_pct": 8, "currency": "HKD", "price": 20}
        with self.assertRaisesRegex(ValueError, "unknown sector_group"):
            evaluate_risk(portfolio, valuations, proposal)

    def test_render_contains_all_tables_and_escapes_sector(self):
        portfolio, valuations = example()
        portfolio["positions"]["AAA"]["sector_group"] = "<script>unsafe</script>|"
        result = evaluate_risk(portfolio, valuations, {"symbol": "9987.HK", "target_pct": 14})
        html = render_risk_html(result)
        md = render_risk_markdown(result)
        self.assertIn("&lt;script&gt;unsafe&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;unsafe&lt;/script&gt;\\|", md)
        for content in (html, md):
            for label in ("保守值", "基准值", "顺利值", "一档线", "风险贡献", "拟议仓位测算", "实际交易与仓位由投资者决定"):
                self.assertIn(label, content)

    def test_html_uses_chinese_sector_labels_and_grouped_currency(self):
        portfolio, valuations = example()
        result = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": 15})
        html = render_risk_html(result)
        self.assertIn('id="risk-xray"', html)
        self.assertIn("中国线上消费与商家投放", html)
        self.assertNotIn(BASKET, html)
        self.assertIn("1,075.00 USD", html)
        self.assertIn("−75.00 USD", html)
        self.assertIn('class="risk-number"', html)

    def test_render_is_independent_of_ambient_rounding(self):
        portfolio, valuations = example()
        result = evaluate_risk(portfolio, valuations, {"symbol": "AAA", "target_pct": "3.005"})
        with localcontext() as context:
            context.rounding = ROUND_DOWN
            down = (render_risk_markdown(result), render_risk_html(result))
        with localcontext() as context:
            context.rounding = ROUND_UP
            up = (render_risk_markdown(result), render_risk_html(result))
        self.assertEqual(down, up)
        self.assertTrue(all("3.00% → 3.00%" in content for content in down))


class ValuationSnapshotTests(unittest.TestCase):
    def _write(self, root, name, obj):
        (root / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def test_inline_description_and_nonfinite_rejected(self):
        spec = {"currency": "USD", "bear": 5, "base": 10, "bull": 20, "first_tier": "7.75"}
        self.assertEqual(load_valuation_snapshot(spec)["first_tier"], D("7.75"))
        for bad in ("Infinity", "NaN", 4.99, True, -1, 30):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load_valuation_snapshot({**spec, "bear": bad})

    def test_methods_per_share_quote_wins_over_report_value(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self._write(root, "run.json", {"symbol": "09987.HK"})
            cases = {
                name: {"per_share_quote_ccy": price, "per_share": "1121.00", "per_share_currency": "CNY"}
                for name, price in zip(("bear", "base", "bull"), ("32", "49.12345678901234567", "63"))
            }
            self._write(root, "valuation-methods.json", {
                "currency": "CNY", "quote_currency": "HKD",
                "methods": {"fcff_dcf": {"status": "computed", "values": {"cases": cases}}},
            })
            self._write(root, "model-output.json", {"quote_currency": "HKD", "cases": {"bear": 5, "base": 10, "bull": 20}})
            result = load_valuation_snapshot({"run_dir": "."}, valuation_root=root, symbol="9987.HK")
            self.assertEqual(result["currency"], "HKD")
            self.assertEqual(result["base"], D("49.12345678901234567"))
            self.assertEqual(result["first_tier"], D("39.2987654312098765360"))
            self.assertTrue(result["source"].endswith("valuation-methods.json"))
            with self.assertRaisesRegex(ValueError, "run symbol"):
                load_valuation_snapshot({"run_dir": "."}, valuation_root=root, symbol="AAA")

    def test_frozen_legacy_reads_case_value_before_duplicated_current_price(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self._write(root, "valuation-methods.json", {
                "currency": "CNY", "quote_currency": "HKD",
                "methods": {"fcff_dcf": {"status": "computed", "values": {"per_share_quote_ccy": "42"}}},
            })
            cases = {
                name: {"price": "48", "value": price}
                for name, price in zip(("conservative", "base", "upside"), ("31", "42", "54"))
            }
            self._write(root, "valuation-results.json", {"cases": cases})
            result = load_valuation_snapshot({"run_dir": ".", "currency": "HKD"}, valuation_root=root)
            self.assertEqual(tuple(result[name] for name in ("bear", "base", "bull")), tuple(map(D, ("31", "42", "54"))))
            self.assertEqual(result["first_tier"], D("33.6"))
            self.assertTrue(result["source"].endswith("valuation-results.json"))

    def test_legacy_model_manifest_and_explicit_currency(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self._write(root, "valuation-manifest.json", {"outputs": ["declared.json"]})
            self._write(root, "declared.json", {"dcf_scenarios": {"bear": {"per_share": 5}, "base": {"per_share": 10}, "bull": {"per_share": 20}}})
            with self.assertRaisesRegex(ValueError, "valuation currency"):
                load_valuation_snapshot({"run_dir": "."}, valuation_root=root)
            spec = {"run_dir": ".", "currency": "USD", "first_tier": "7.5"}
            self.assertEqual(load_valuation_snapshot(spec, valuation_root=root)["first_tier"], D("7.5"))

    def test_mismatched_case_ccy_cannot_fall_back_to_current_quote(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self._write(root, "valuation-results.json", {
                "quote_currency": "HKD",
                "cases": {
                    name: {"per_share_cny": price, "price": 40}
                    for name, price in zip(("bear", "base", "bull"), (5, 10, 20))
                },
            })
            with self.assertRaisesRegex(ValueError, "no per-share value in HKD"):
                load_valuation_snapshot({"run_dir": "."}, valuation_root=root)

    def test_malformed_identity_and_manifest_raise_value_error(self):
        for filename in ("run.json", "valuation-manifest.json"):
            with self.subTest(filename=filename), TemporaryDirectory() as directory:
                root = Path(directory)
                self._write(root, filename, [1])
                with self.assertRaisesRegex(ValueError, "must be an object"):
                    load_valuation_snapshot({"run_dir": "."}, valuation_root=root, symbol="AAA")


if __name__ == "__main__":
    unittest.main()
