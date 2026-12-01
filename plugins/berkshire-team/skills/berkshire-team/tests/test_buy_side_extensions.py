"""Validate the buy-side extensions with synthetic inputs and temporary research runs."""

from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from consensus_gap import load_consensus_gap, render_consensus_gap
from delivery_gate import check_valuation_methods
from delivery_model import pointer
from recompute_all import main as recompute_main, recompute_run
from valuation_methods import calculate_risk_reward, main as methods_main, numeric_input_paths


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def create_run(root, *, symbol="00000.HK", quote_currency="HKD", fx="0.8", price="25"):
    root.mkdir(exist_ok=True)
    run = {"run_id": root.name, "as_of": "2026-01-02", "symbol": symbol}
    write_json(root / "run.json", run)
    controls = {"wacc": 0.10, "g": 0.02, "liquid_credit": 1.0}
    spec = {
        "archetype": "fcff", "security": symbol, "price": price, "quote_currency": quote_currency,
        "model": {
            "rows": [{"revenue": 100, "margin": 0.2, "netReinvestment": 3}] * 5,
            "tax": 0.2, "roic": 0.25, "g": 0.02, "shares": 10, "fx": fx, "margin": 0.2,
            "marginMode": "parallel_shift", "fixedBridge": 5, "cashExposure": 0,
        },
        "reference_controls": {**controls, "margin": 0.2},
        "case_controls": {
            "bear": {**controls, "margin": 0.12},
            "base": {**controls, "margin": 0.2},
            "bull": {**controls, "margin": 0.32},
        },
    }
    write_json(root / "valuation-spec.json", spec)
    unavailable = {
        "status": "not_applicable", "reason": "Synthetic fixture uses FCFF", "evidence_ids": ["fixture"],
    }
    write_json(root / "valuation-methods-input.json", {
        "schema_version": 2, "run_id": run["run_id"], "as_of": run["as_of"], "currency": "CNY",
        "quote_currency": quote_currency, "fx": fx, "archetype": "fcff", "amount_unit": "millions",
        "methods": {
            "fcff_dcf": {
                "status": "ready", "evidence_ids": ["fixture"],
                "forecast": [{"nopat": "16", "net_reinvestment": "3"}] * 5,
                "wacc": "0.10", "terminal": {
                    "next_year_nopat": "16.32", "growth": "0.02", "incremental_roic": "0.25",
                },
                "non_operating_assets": "5", "non_equity_claims": "0", "shares": "10",
            },
            "owner_earnings_epv": unavailable, "sotp": unavailable, "forward_comps": unavailable,
            "forward_pe": unavailable,
        },
    })


def consensus_fixture():
    return {
        "symbol": "00000.HK", "as_of_date": "2026-01-02", "currency": "CNY",
        "consensus_source": "Synthetic provider snapshot",
        "metrics": [{
            "period": "FY2027", "metric_name": "收入（百万元）",
            "consensus": "11.25", "our_base": 12.5, "implied_by_price": None,
            "gap_summary": "尚无可比的现价隐含值 <img onerror=alert(1)>",
        }],
    }


def run_quietly(root):
    with redirect_stdout(StringIO()):
        result = recompute_run(root)
    return result


class RiskRewardTests(unittest.TestCase):
    def test_normal_ratio_rounds_and_retains_signed_base_upside(self):
        result = calculate_risk_reward("100", "70", "91", "149")
        self.assertEqual(result["status"], "normal")
        self.assertAlmostEqual(result["upside_to_bull_pct"], 0.49)
        self.assertAlmostEqual(result["upside_to_base_pct"], -0.09)
        self.assertAlmostEqual(result["downside_to_bear_pct"], 0.30)
        self.assertEqual(result["reward_risk_ratio"], 1.63)

    def test_price_below_conservative_value(self):
        result = calculate_risk_reward(60, 70, 90, 100)
        self.assertEqual(result["status"], "floor_protected")
        self.assertIsNone(result["reward_risk_ratio"])
        self.assertAlmostEqual(result["downside_to_bear_pct"], (60 - 70) / 60)

    def test_price_equals_conservative_value(self):
        result = calculate_risk_reward(70, 70, 90, 100)
        self.assertEqual(result["status"], "floor_protected")
        self.assertIsNone(result["reward_risk_ratio"])
        self.assertEqual(result["downside_to_bear_pct"], 0)

    def test_price_above_optimistic_value(self):
        result = calculate_risk_reward(110, 70, 90, 100)
        self.assertEqual(result["status"], "no_upside")
        self.assertEqual(result["reward_risk_ratio"], 0.0)
        self.assertAlmostEqual(result["upside_to_bull_pct"], (100 - 110) / 110)

    def test_price_equals_optimistic_value(self):
        result = calculate_risk_reward(100, 70, 90, 100)
        self.assertEqual(result["status"], "no_upside")
        self.assertEqual(result["reward_risk_ratio"], 0.0)
        self.assertEqual(result["upside_to_bull_pct"], 0)

    def test_conservative_rule_takes_precedence_when_all_values_equal_the_price(self):
        result = calculate_risk_reward(100, 100, 100, 100)
        self.assertEqual(result["status"], "floor_protected")
        self.assertIsNone(result["reward_risk_ratio"])
        for key in ("upside_to_bull_pct", "upside_to_base_pct", "downside_to_bear_pct"):
            self.assertEqual(result[key], 0)

    def test_negative_conservative_value_does_not_change_price_denominator(self):
        result = calculate_risk_reward(100, -20, 90, 200)
        self.assertEqual(result["status"], "normal")
        self.assertAlmostEqual(result["downside_to_bear_pct"], 1.2)
        self.assertEqual(result["reward_risk_ratio"], 0.83)

    def test_no_ratio_with_missing_nonfinite_or_unordered_inputs(self):
        for prices in (
            (0, 70, 90, 100), (-1, 70, 90, 100), (100, None, 90, 100),
            (100, 70, 90, "Infinity"), (100, 120, 110, 90),
        ):
            with self.subTest(prices=prices):
                self.assertIsNone(calculate_risk_reward(*prices))


class BuySideRecomputeTests(unittest.TestCase):
    def test_legacy_manifest_recomputes_arithmetic_without_running_old_program(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fact = {
                "metric": "fixture_price", "unit": "per share", "currency": "USD",
                "period": "2026-01-02", "basis": "closing price",
            }
            reference = {"file": "valuation-inputs.json", "pointer": "/price"}
            assert_output = {"file": "valuation-results.json", "pointer": "/scenario_value"}
            write_json(root / "run.json", {"as_of": "2026-01-02", "symbol": "SYNTH"})
            write_json(root / "valuation-inputs.json", {"price": "15"})
            path = root / assert_output["file"]
            write_json(path, {"scenario_value": "30"})
            write_json(root / "evidence.json", {
                "required_claims": ["fixture_price"],
                "claims": [{
                    **fact, "id": "fixture_price", "kind": "fact", "reported_value": "15",
                    "observations": [{
                        **fact, "value": "15", "source": "fixture-quote.json", "locator": "/price",
                        "accessed_at": "2026-01-02", "origin_group": "fixture",
                    }],
                }],
            })
            write_json(root / "fixture-quote.json", {"price": "15"})
            (root / "archived-model.py").write_text('raise RuntimeError("must stay unexecuted")\n', encoding="utf-8")
            write_json(root / "valuation-manifest.json", {
                "models": ["archived-model.py"], "inputs": [reference["file"]], "outputs": [assert_output["file"]],
                "reproduce": "python3 archived-model.py",
                "key_inputs": [{**reference, "claim_id": "fixture_price"}],
                "checks": [{
                    "name": "double price", "variables": {"price": reference}, "expression": "price * 2",
                    "expected": assert_output,
                }],
            })

            before = {p.name: p.read_bytes() for p in root.iterdir()}
            result = run_quietly(root)
            self.assertEqual(result["legacy_checks"][0]["recomputed"], "30")
            self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)
            write_json(path, {"scenario_value": "31"})
            with self.assertRaisesRegex(ValueError, "recomputation mismatch"):
                run_quietly(root)

    def test_hkd_and_usd_use_full_precision_per_share_quote_values(self):
        risks = []
        report_values = []
        with TemporaryDirectory() as tmp:
            for currency, symbol, fx, price in (
                ("HKD", "00000.HK", "0.8", "25"), ("USD", "SYNTH", "8", "2.5"),
            ):
                with self.subTest(currency=currency):
                    root = Path(tmp) / currency
                    create_run(root, symbol=symbol, quote_currency=currency, fx=fx, price=price)
                    run_quietly(root)
                    results = read_json(root / "valuation-results.json")
                    methods = read_json(root / "valuation-methods.json")
                    risk = methods["risk_reward"]
                    p = Decimal(price)
                    bear, base, bull = (Decimal(results["cases"][key]["value"]) for key in ("bear", "base", "bull"))
                    self.assertEqual(methods["quote_currency"], currency)
                    values = methods["methods"]["fcff_dcf"]["values"]
                    report = Decimal(values["per_share_report_ccy"])
                    report_values.append(report)
                    self.assertAlmostEqual(
                        float(Decimal(values["per_share_quote_ccy"])), float(report / Decimal(fx)),
                    )
                    self.assertEqual(risk["status"], "normal")
                    self.assertAlmostEqual(risk["upside_to_bull_pct"], float((bull - p) / p))
                    self.assertAlmostEqual(risk["upside_to_base_pct"], float((base - p) / p))
                    self.assertAlmostEqual(risk["downside_to_bear_pct"], float((p - bear) / p))
                    self.assertEqual(risk["reward_risk_ratio"], float(round((bull - p) / (p - bear), 2)))
                    risks.append(risk)
                    self.assertNotIn("data-consensus-gap", (root / "charts.html").read_text(encoding="utf-8"))
        self.assertEqual(report_values[0], report_values[1])
        for field in ("upside_to_bull_pct", "upside_to_base_pct", "downside_to_bear_pct", "reward_risk_ratio"):
            self.assertAlmostEqual(risks[0][field], risks[1][field])

    def test_odds_refresh_on_quote_update_without_changing_scenario_values(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            run_quietly(root)
            path = root / "valuation-results.json"
            before = read_json(path)
            self.assertEqual(read_json(root / "valuation-methods.json")["risk_reward"]["status"], "normal")
            spec_path = root / "valuation-spec.json"
            spec = read_json(spec_path)
            spec["price"] = "40"
            write_json(spec_path, spec)
            run_quietly(root)
            after = read_json(path)
            self.assertEqual(read_json(root / "valuation-methods.json")["risk_reward"]["status"], "no_upside")
            for name in ("bear", "base", "bull"):
                self.assertEqual(after["cases"][name]["value"], before["cases"][name]["value"])

    def test_methods_only_run_keeps_existing_output_without_odds(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            (root / "valuation-spec.json").unlink()
            run_quietly(root)
            path = root / "valuation-methods.json"
            output = read_json(path)
            self.assertIn("fcff_dcf", output["methods"])
            self.assertNotIn("risk_reward", output)
            self.assertFalse((root / "charts.html").exists())
            recomputed = path.read_bytes()
            with redirect_stdout(StringIO()):
                self.assertEqual(methods_main(["--run", str(root)]), 0)
            self.assertEqual(path.read_bytes(), recomputed)

    def test_direct_methods_cli_agrees_with_recompute_when_scenarios_exist(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            with redirect_stdout(StringIO()):
                self.assertEqual(methods_main(["--run", str(root)]), 0)
            path = root / "valuation-methods.json"
            self.assertEqual(read_json(path)["risk_reward"]["status"], "normal")
            direct = path.read_bytes()
            run_quietly(root)
            self.assertEqual(path.read_bytes(), direct)

    def test_delivery_gate_recomputes_odds_when_present(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            input_path = root / "valuation-methods-input.json"
            output_path = root / "valuation-methods.json"
            payload = read_json(input_path)
            entry = payload["methods"]["fcff_dcf"]
            claims = [{"id": "fixture", "kind": "fact"}]
            links = {}
            for index, path in enumerate(sorted(numeric_input_paths("fcff_dcf", entry))):
                evidence_id = f"assumption-{index}"
                ref = {"file": input_path.name, "pointer": "/methods/fcff_dcf" + path}
                claims.append({
                    "id": evidence_id, "kind": "assumption", "rationale": "Synthetic calculation input",
                    "reported_value": str(pointer(root, ref, documents={input_path.name: payload})),
                })
                links[path] = evidence_id
            entry["input_claims"] = links
            entry["evidence_ids"].extend(links.values())
            write_json(input_path, payload)
            (root / "report.md").write_text("[计算底稿](valuation-methods.json)\n", encoding="utf-8")
            state = read_json(root / "run.json")
            ledger = {"claims": claims, "required_claims": ["fixture"]}

            run_quietly(root)
            checked = check_valuation_methods(root, state, ledger, {"fixture"})
            self.assertEqual(checked["fcff_dcf"]["status"], "computed")
            output = read_json(output_path)
            output["risk_reward"]["reward_risk_ratio"] = 99.0
            write_json(output_path, output)
            with self.assertRaisesRegex(ValueError, "saved valuation methods differ from recomputation"):
                check_valuation_methods(root, state, ledger, {"fixture"})

    def test_methods_only_legacy_chart_keeps_its_original_content(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            (root / "valuation-spec.json").unlink()
            path = root / "consensus_gap.json"
            chart_path = root / "charts.html"
            original = "<!doctype html>\n<html><body><h1>旧财务走势</h1></body></html>\n"
            chart_path.write_text(original, encoding="utf-8")
            write_json(path, consensus_fixture())
            run_quietly(root)
            chart = chart_path.read_text(encoding="utf-8")
            self.assertIn("<h1>旧财务走势</h1>", chart)
            self.assertEqual(chart.count("data-consensus-gap"), 1)

            path.unlink()
            run_quietly(root)
            self.assertEqual(chart_path.read_text(encoding="utf-8"), original)

    def test_consensus_chart_renders_replaces_and_removes_the_optional_section(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            path = root / "consensus_gap.json"
            chart_path = root / "charts.html"
            payload = consensus_fixture()
            write_json(path, payload)
            source_bytes = path.read_bytes()
            run_quietly(root)
            chart = chart_path.read_text(encoding="utf-8")
            self.assertEqual(chart.count("data-consensus-gap"), 1)
            for fragment in ("FY2027", "11.25", "12.5", "Synthetic provider snapshot", "&lt;img"):
                self.assertIn(fragment, chart)
            self.assertNotIn("<img onerror=alert(1)>", chart)
            self.assertEqual(path.read_bytes(), source_bytes)

            payload["metrics"][0]["gap_summary"] = "已补充新的研究备注"
            write_json(path, payload)
            run_quietly(root)
            chart = chart_path.read_text(encoding="utf-8")
            self.assertEqual(chart.count("data-consensus-gap"), 1)
            self.assertIn("已补充新的研究备注", chart)
            self.assertNotIn("尚无可比的现价隐含值", chart)

            path.unlink()
            run_quietly(root)
            chart = chart_path.read_text(encoding="utf-8")
            self.assertNotIn("data-consensus-gap", chart)
            self.assertIn("data-valuation-ruler", chart)

    def test_invalid_consensus_input_fails_before_writing_outputs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_run(root)
            run_quietly(root)
            outputs = ("valuation-results.json", "valuation-methods.json", "charts.html")
            before = [(root / name).read_bytes() for name in outputs]
            missing_summary = consensus_fixture()
            del missing_summary["metrics"][0]["gap_summary"]
            wrong_symbol = {**consensus_fixture(), "symbol": "OTHER"}
            for payload, field in ((missing_summary, "gap_summary"), (wrong_symbol, "symbol")):
                with self.subTest(field=field):
                    write_json(root / "consensus_gap.json", payload)
                    stderr = StringIO()
                    with redirect_stdout(StringIO()), redirect_stderr(stderr):
                        self.assertEqual(recompute_main(["--run", str(root)]), 1)
                    self.assertIn("consensus_gap.json", stderr.getvalue())
                    self.assertIn(field, stderr.getvalue())
                    self.assertEqual([(root / name).read_bytes() for name in outputs], before)


class ConsensusSchemaTests(unittest.TestCase):
    def test_missing_file_is_optional(self):
        with TemporaryDirectory() as tmp:
            self.assertIsNone(load_consensus_gap(Path(tmp)))

    def test_missing_consensus_and_known_zero_remain_distinct(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = consensus_fixture()
            payload["consensus_source"] = None
            payload["metrics"][0].update(consensus=None, our_base=0, gap_summary="无可比的一致预期或隐含值")
            write_json(root / "consensus_gap.json", payload)
            chart = render_consensus_gap(load_consensus_gap(root))
            self.assertIn("一致预期来源 未取得", chart)
            self.assertIn("<td>—</td><td>0</td><td>—</td>", chart)

    def test_invalid_dates_and_non_numeric_metric_values_are_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "consensus_gap.json"
            for field, value in (("as_of_date", "2026-02-30"), ("consensus", True), ("our_base", "NaN")):
                with self.subTest(field=field):
                    payload = consensus_fixture()
                    (payload if field == "as_of_date" else payload["metrics"][0])[field] = value
                    write_json(path, payload)
                    with self.assertRaisesRegex(ValueError, field):
                        load_consensus_gap(root)


if __name__ == "__main__":
    unittest.main()
