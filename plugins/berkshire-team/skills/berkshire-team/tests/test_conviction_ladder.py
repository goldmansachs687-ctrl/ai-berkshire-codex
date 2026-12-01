"""Exercise optional research metadata and portfolio decision support offline."""

from decimal import Decimal
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from consensus_gap import evaluate_conviction_tier, render_consensus_gap, validate_consensus_gap
from test_buy_side_extensions import create_run, run_quietly, write_json
from test_freeze_consensus import freeze, provider_result


DISCLAIMER = "实际交易与仓位由投资者决定"


def legacy_snapshot():
    return {
        "symbol": "SYNTH",
        "as_of_date": "2026-12-01",
        "currency": "CNY",
        "consensus_source": None,
        "metrics": [{
            "period": "未来五年",
            "metric_name": "营收 CAGR",
            "unit": "%",
            "basis": "合并营收",
            "consensus": None,
            "our_base": "5.25",
            "implied_by_price": 6,
            "gap_summary": "缺一致预期",
        }],
    }


def reverse_dcf():
    return {
        "quote_as_of": "2026-11-30T16:00:00-05:00",
        "quote_currency": "USD",
        "quote_price": "80.1234567890123456789",
        "discount_rate_pct": "10.5",
        "terminal_growth_pct": "-0.25",
        "excess_cash_discount_pct": 20,
        "stretch_summary": "现价要求维持<稳态利润率> & 足够现金转化",
    }


def conviction_ladder():
    return {
        "tier": "L1",
        "target_range_pct": [2, 4],
        "upgrade_trigger": "待核<应收账期> & 经营现金流",
        "sector_cap_pct": "27.5",
    }


class OptionalConsensusSchemaTests(unittest.TestCase):
    def test_legacy_normalization_and_html_are_unchanged(self):
        payload = legacy_snapshot()
        expected = legacy_snapshot()
        expected["metrics"][0].update(our_base=Decimal("5.25"), implied_by_price=Decimal("6"))
        self.assertEqual(validate_consensus_gap(payload), expected)
        legacy_html = (
            '<section class="block" data-consensus-gap><h2>预期差对照</h2>'
            '<p>SYNTH · 快照 2026-12-01 · 金额币种 CNY · 一致预期来源 未取得</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th scope="col">财期</th>'
            '<th scope="col">指标</th><th scope="col">卖方一致预期</th><th scope="col">本方基准</th>'
            '<th scope="col">现价隐含</th><th scope="col">分歧与缺口</th></tr></thead>'
            '<tbody><tr><th scope="row">未来五年</th><td>营收 CAGR · % · 合并营收</td>'
            '<td>—</td><td>5.25</td><td>6</td><td>缺一致预期</td></tr></tbody></table></div></section>'
        )
        self.assertEqual(render_consensus_gap(validate_consensus_gap(payload)), legacy_html)
        self.assertEqual(render_consensus_gap(None), "")

    def test_optional_blocks_work_independently(self):
        objects = {"conviction_ladder": conviction_ladder(), "reverse_dcf": reverse_dcf()}
        for key, block in objects.items():
            with self.subTest(key=key):
                data = validate_consensus_gap({**legacy_snapshot(), key: block})
                self.assertEqual(set(data).intersection(objects), {key})
                self.assertIn(f"data-{key.replace('_', '-')}", render_consensus_gap(data))

    def test_snapshot_retains_numeric_precision_and_own_quote_currency(self):
        payload = {**legacy_snapshot(), "reverse_dcf": reverse_dcf(), "conviction_ladder": conviction_ladder()}
        payload["reverse_dcf"]["reproduced_quote"] = "80.1234567890123456789"
        data = validate_consensus_gap(payload)
        reverse = data["reverse_dcf"]
        self.assertEqual(reverse["quote_as_of"], "2026-11-30T16:00:00-05:00")
        self.assertEqual(reverse["quote_price"], Decimal("80.1234567890123456789"))
        self.assertEqual(reverse["reproduced_quote"], reverse["quote_price"])
        self.assertEqual(reverse["terminal_growth_pct"], Decimal("-0.25"))
        self.assertEqual(data["conviction_ladder"]["sector_cap_pct"], Decimal("27.5"))
        html = render_consensus_gap(data)
        self.assertIn("金额币种 CNY", html)
        self.assertIn("80.1234567890123456789 USD", html)

    def test_valid_tiers_keep_fixed_target_ranges(self):
        for tier, target_range in (("L0", [0, 0]), ("L1", [2, 4]), ("L2", [6, 10]), ("L3", [12, 18])):
            with self.subTest(tier=tier):
                data = validate_consensus_gap({
                    **legacy_snapshot(),
                    "conviction_ladder": {**conviction_ladder(), "tier": tier, "target_range_pct": target_range},
                })
                self.assertEqual(data["conviction_ladder"]["target_range_pct"], target_range)

    def test_invalid_conviction_objects_are_rejected(self):
        for field, value in (
            ("tier", "L4"),
            ("target_range_pct", [4, 2]),
            ("target_range_pct", [2, 3]),
            ("target_range_pct", [2]),
            ("target_range_pct", [True, 4]),
            ("target_range_pct", [2, "NaN"]),
            ("sector_cap_pct", "Infinity"),
            ("sector_cap_pct", 24.99),
            ("sector_cap_pct", 30.01),
            ("upgrade_trigger", "   "),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                validate_consensus_gap({
                    **legacy_snapshot(), "conviction_ladder": {**conviction_ladder(), field: value},
                })

    def test_invalid_reverse_dcf_assumptions_are_rejected(self):
        for field, value in (
            ("quote_as_of", "2026-11-30"),
            ("quote_as_of", "2026-11-30T16:00:00"),
            ("quote_as_of", "2026-02-30T16:00:00Z"),
            ("quote_currency", "usd"),
            ("quote_price", 0),
            ("quote_price", "NaN"),
            ("discount_rate_pct", True),
            ("discount_rate_pct", 0),
            ("terminal_growth_pct", "10.5"),
            ("terminal_growth_pct", "Infinity"),
            ("excess_cash_discount_pct", -1),
            ("excess_cash_discount_pct", 101),
            ("reproduced_quote", -1),
            ("stretch_summary", ""),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                validate_consensus_gap({
                    **legacy_snapshot(), "reverse_dcf": {**reverse_dcf(), field: value},
                })

    def test_present_objects_must_supply_required_fields(self):
        for key in ("conviction_ladder", "reverse_dcf"):
            for empty in (None, [], {}):
                with self.subTest(key=key, empty=empty), self.assertRaisesRegex(ValueError, key):
                    validate_consensus_gap({**legacy_snapshot(), key: empty})

    def test_optional_display_escapes_research_text_and_retains_existing_table(self):
        data = validate_consensus_gap({
            **legacy_snapshot(), "reverse_dcf": reverse_dcf(), "conviction_ladder": conviction_ladder(),
        })
        html = render_consensus_gap(data)
        self.assertEqual(html.count("data-consensus-gap"), 1)
        self.assertEqual(html.count("<table>"), 1)
        self.assertIn("<td>—</td><td>5.25</td><td>6</td>", html)
        self.assertIn("&lt;稳态利润率&gt; &amp; 足够现金转化", html)
        self.assertIn("&lt;应收账期&gt; &amp; 经营现金流", html)
        self.assertNotIn("<稳态利润率>", html)
        self.assertNotIn("<应收账期>", html)
        self.assertIn(DISCLAIMER, html)

    def test_recompute_displays_optional_data_without_changing_valuation(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            control = Path(tmp) / "control"
            create_run(run, symbol="SYNTH", quote_currency="USD", fx="7", price=reverse_dcf()["quote_price"])
            payload = legacy_snapshot()
            path = run / "consensus_gap.json"
            chart = run / "charts.html"
            output_paths = [run / "valuation-results.json", run / "valuation-methods.json"]
            write_json(path, payload)
            run_quietly(run)
            copytree(run, control)
            original_outputs = [output.read_bytes() for output in output_paths]

            extended = {**payload, "reverse_dcf": reverse_dcf(), "conviction_ladder": conviction_ladder()}
            fragment = render_consensus_gap(validate_consensus_gap(extended)).encode("utf-8")
            legacy_fragment = render_consensus_gap(validate_consensus_gap(payload)).encode("utf-8")
            write_json(path, extended)
            new_snapshot = path.read_bytes()
            for _ in range(2):
                run_quietly(run)
                run_quietly(control)
                with_optional = chart.read_bytes()
                self.assertEqual(with_optional.count(b"data-consensus-gap"), 1)
                self.assertIn(fragment, with_optional)
                self.assertEqual(
                    with_optional.replace(fragment, legacy_fragment), (control / chart.name).read_bytes(),
                )
                self.assertEqual([output.read_bytes() for output in output_paths], original_outputs)
                self.assertEqual(path.read_bytes(), new_snapshot)

            write_json(path, payload)
            run_quietly(run)
            run_quietly(control)
            self.assertEqual(chart.read_bytes(), (control / chart.name).read_bytes())

    def test_freeze_consensus_preserves_optional_metadata(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            result = provider_result()
            code, status, _ = freeze(path, result)
            self.assertEqual(code, 0, status)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.update(reverse_dcf=reverse_dcf(), conviction_ladder=conviction_ladder())
            write_json(path, payload)
            code, status, _ = freeze(path, result, today="2026-12-01")
            self.assertEqual(code, 0, status)
            updated = json.loads(path.read_text(encoding="utf-8"))
            for key in ("reverse_dcf", "conviction_ladder"):
                self.assertEqual(updated[key], payload[key])
            self.assertEqual(updated["as_of_date"], "2026-12-01")


class ConvictionTierTests(unittest.TestCase):
    def tier(self, **overrides):
        inputs = {
            "current_price": 80,
            "first_tier_price": 80,
            "second_tier_price": 60,
            "reward_risk_ratio": 3,
            "core_facts_verified": True,
        }
        return evaluate_conviction_tier(**{**inputs, **overrides})

    def assert_tier(self, expected_tier, target_range, **overrides):
        result = self.tier(**overrides)
        self.assertEqual(result["tier"], expected_tier)
        self.assertEqual(result["target_range_pct"], target_range)
        self.assertIn(DISCLAIMER, result["disclaimer"])

    def test_l0_if_hard_gate_fails_even_at_exceptional_odds(self):
        for overrides in (
            dict(core_facts_verified=False),
            dict(redline_triggered=True),
            dict(current_price="80.00000000000001"),
        ):
            with self.subTest(overrides=overrides):
                self.assert_tier("L0", [0, 0], reward_risk_ratio=20, confirmed_quarters=2,
                                 cashflow_floor_verified=True, sector_exposure_pct=20, sector_cap_pct=25,
                                 **overrides)

    def test_l0_if_core_evidence_is_unspecified(self):
        result = evaluate_conviction_tier(current_price=60, first_tier_price=80, second_tier_price=60,
                                          reward_risk_ratio=20, cashflow_floor_verified=True,
                                          sector_exposure_pct=20, sector_cap_pct=25)
        self.assertEqual(result["tier"], "L0")

    def test_l0_below_three_to_one_when_no_l3_case_exists(self):
        for ratio in ("1.999999", "2.0", "2.999999", None):
            with self.subTest(ratio=ratio):
                self.assert_tier("L0", [0, 0], reward_risk_ratio=ratio)

    def test_l0_numeric_odds_floor_overrides_other_gates(self):
        self.assert_tier("L0", [0, 0], current_price=60, reward_risk_ratio="1.999999",
                         cashflow_floor_verified=True, sector_exposure_pct=20, sector_cap_pct=25)

    def test_l1_accepts_equal_price_and_three_to_one_odds(self):
        self.assert_tier("L1", [2, 4], current_price=80, reward_risk_ratio=3)

    def test_l2_requires_configured_consecutive_quarters(self):
        self.assert_tier("L2", [6, 10], confirmed_quarters=1)
        self.assert_tier("L1", [2, 4], confirmed_quarters=1, required_confirmed_quarters=2)
        self.assert_tier("L2", [6, 10], confirmed_quarters=2, required_confirmed_quarters=2)

    def test_l3_at_conservative_price_with_undefined_floor_protected_odds(self):
        self.assert_tier("L3", [12, 18], current_price=60, reward_risk_ratio=None,
                         cashflow_floor_verified=True, sector_exposure_pct=25, sector_cap_pct=25)
        self.assert_tier("L0", [0, 0], current_price="60.00000000001", reward_risk_ratio=None,
                         cashflow_floor_verified=True, sector_exposure_pct=25, sector_cap_pct=25)
        self.assert_tier("L0", [0, 0], current_price=60, reward_risk_ratio=None,
                         cashflow_floor_verified=True, sector_exposure_pct="25.00001", sector_cap_pct=25)

    def test_l3_at_five_to_one_with_verified_cash_and_sector_budget(self):
        self.assert_tier("L3", [12, 18], reward_risk_ratio=5, cashflow_floor_verified=True,
                         sector_exposure_pct=30, sector_cap_pct=30)
        self.assert_tier("L1", [2, 4], reward_risk_ratio="4.999999", cashflow_floor_verified=True,
                         sector_exposure_pct=30, sector_cap_pct=30)
        self.assert_tier("L1", [2, 4], reward_risk_ratio=5, cashflow_floor_verified=False,
                         sector_exposure_pct=30, sector_cap_pct=30)

    def test_price_below_second_tier_cannot_override_overweight_or_unknown_sector(self):
        for exposure, cap in (("30.000001", 30), (None, 30), (20, None)):
            with self.subTest(exposure=exposure, cap=cap):
                self.assert_tier("L2", [6, 10], current_price=55, reward_risk_ratio=7,
                                 cashflow_floor_verified=True, confirmed_quarters=2,
                                 sector_exposure_pct=exposure, sector_cap_pct=cap)

    def test_no_mutation_leaks_between_evaluations(self):
        first = self.tier()
        first["target_range_pct"][0] = 999
        self.assert_tier("L1", [2, 4])

    def test_invalid_evaluator_inputs_are_rejected(self):
        for field, value in (
            ("current_price", 0),
            ("current_price", True),
            ("first_tier_price", "Infinity"),
            ("second_tier_price", "NaN"),
            ("reward_risk_ratio", -1),
            ("core_facts_verified", 1),
            ("redline_triggered", "false"),
            ("cashflow_floor_verified", 1),
            ("confirmed_quarters", -1),
            ("required_confirmed_quarters", 3),
            ("sector_exposure_pct", -1),
            ("sector_cap_pct", 31),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                self.tier(**{field: value})


if __name__ == "__main__":
    unittest.main()
