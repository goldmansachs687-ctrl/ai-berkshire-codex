import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'))
from assumption_panel import render_assumption_panel
from recompute_all import main as recompute_main, recompute_run
from valuation_ruler import render_valuation_ruler


class RecomputeAllTests(unittest.TestCase):
    def _write_fcff_run(self, root: Path, with_existing_charts: bool):
        spec = {
            "archetype": "fcff",
            "security": "09992.HK",
            "price": "60.0",
            "balance_date": "2026-06-30",
            "valuation_as_of": "2026-11-24",
            "model": {
                "rows": [
                    {"revenue": 100, "margin": 0.26, "netReinvestment": 10},
                    {"revenue": 110, "margin": 0.29, "netReinvestment": 10},
                    {"revenue": 120, "margin": 0.31, "netReinvestment": 10},
                    {"revenue": 130, "margin": 0.32, "netReinvestment": 10},
                    {"revenue": 140, "margin": 0.32, "netReinvestment": 10},
                ],
                "tax": 0.20,
                "roic": 0.20,
                "g": 0.03,
                "shares": 10,
                "fx": 0.85,
                "margin": 0.32,
                "marginMode": "parallel_shift",
                "fadeYears": 2,
                "fixedBridge": 20,
                "cashExposure": 10,
            },
            "reference_controls": {"margin": 0.32, "wacc": 0.095, "g": 0.03, "liquid_credit": 1.0},
            "case_controls": {
                "conservative": {"margin": 0.24, "wacc": 0.10, "g": 0.025, "liquid_credit": 0.8},
                "base": {"margin": 0.32, "wacc": 0.095, "g": 0.03, "liquid_credit": 1.0},
                "bull": {"margin": 0.36, "wacc": 0.09, "g": 0.035, "liquid_credit": 1.0},
            },
            "reverse_cases": [
                {
                    "base_controls": {"margin": 0.32, "wacc": 0.095, "g": 0.03, "liquid_credit": 1.0},
                    "target_key": "margin",
                    "low": "0.10",
                    "high": "0.65",
                }
            ],
        }
        (root / "valuation-spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

        methods_input = {
            "schema_version": 2,
            "run_id": root.name,
            "as_of": "2026-11-24",
            "currency": "CNY",
            "quote_currency": "HKD",
            "fx": "0.85",
            "archetype": "fcff",
            "balance_date": "2026-06-30",
            "valuation_as_of": "2026-11-24",
            "amount_unit": "millions",
            "methods": {
                "fcff_dcf": {
                    "status": "ready",
                    "evidence_ids": ["f1"],
                    "forecast": [{"nopat": "20", "net_reinvestment": "10"}],
                    "wacc": "0.095",
                    "terminal": {"next_year_nopat": "22", "growth": "0.03", "incremental_roic": "0.20"},
                    "non_operating_assets": "30",
                    "non_equity_claims": "0",
                    "shares": "10",
                },
                "owner_earnings_epv": {
                    "status": "ready",
                    "evidence_ids": ["f2"],
                    "normalized_nopat": "25",
                    "depreciation_amortization": "5",
                    "maintenance_capex": "5",
                    "maintenance_lease_cost": "1",
                    "maintenance_nwc_investment": "0",
                    "sbc_adjustment": "0",
                    "wacc": "0.095",
                    "capital_bridge": "30",
                    "shares": "10",
                },
                "sotp": {
                    "status": "ready",
                    "evidence_ids": ["f3"],
                    "expected_segment_ids": ["core", "new_biz"],
                    "segments": [
                        {"id": "core", "enterprise_value": "300", "valuation_basis": "dcf", "evidence_ids": ["f3"]},
                        {"id": "new_biz", "enterprise_value": "-15", "valuation_basis": "dcf", "evidence_ids": ["f3"]},
                    ],
                    "unallocated_cost_pv": "10",
                    "capital_bridge": "30",
                    "shares": "10",
                },
                "forward_pe": {"status": "not_applicable", "reason": "No peer set", "evidence_ids": ["f1"]},
                "forward_comps": {"status": "not_applicable", "reason": "No peer set", "evidence_ids": ["f1"]},
            },
        }
        (root / "valuation-methods-input.json").write_text(json.dumps(methods_input, ensure_ascii=False, indent=2), encoding="utf-8")

        if with_existing_charts:
            # Deliberately seed stale price, stale expectedValue, and pre-2.2.54 stub evaluator JS
            cfg = {
                "id": "personal-valuation",
                "archetype": "fcff",
                "introduction": "测试面板",
                "price": 80.0,
                "floor": 10.0,
                "priceUnit": "港元/股",
                "evidenceNote": "test",
                "modelNote": "test",
                "model": spec["model"],
                "controls": [
                    {"key": "margin", "label": "margin", "note": "", "min": 0.10, "max": 0.65, "step": 0.005, "scale": 100, "digits": 1, "unit": "%"},
                    {"key": "liquid_credit", "label": "cash", "note": "", "min": 0.0, "max": 1.0, "step": 0.1, "scale": 100, "digits": 0, "unit": "%"},
                    {"key": "wacc", "label": "wacc", "note": "", "min": 0.07, "max": 0.12, "step": 0.005, "scale": 100, "digits": 1, "unit": "%"},
                    {"key": "g", "label": "g", "note": "", "min": 0.0, "max": 0.05, "step": 0.005, "scale": 100, "digits": 1, "unit": "%"},
                ],
                "presets": [
                    {"label": "保守", "controls": spec["case_controls"]["conservative"], "expectedValue": 10.0},
                    {"label": "基准", "controls": spec["case_controls"]["base"], "expectedValue": 20.0},
                    {"label": "市场隐含", "controls": spec["reference_controls"], "expectedValue": 80.0, "exact": True},
                ],
            }
            stale_js = "function evaluate(model, controls) { return {value: 999, detail: []}; }"
            panel = render_assumption_panel(cfg, evaluator=stale_js)
            ruler = render_valuation_ruler([("收盘", 80.0), ("保守", 10.0), ("基准", 20.0)], unit="港元/股")
            (root / "charts.html").write_text(
                f"<html><body><p class=\"surface-marks\">old</p>{panel}{ruler}</body></html>",
                encoding="utf-8",
            )

    def test_recompute_all_updates_existing_charts_methods_and_reports_warnings(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "run-fcff"
            root.mkdir()
            self._write_fcff_run(root, with_existing_charts=True)

            buf, err_buf = StringIO(), StringIO()
            with redirect_stdout(buf), redirect_stderr(err_buf):
                rc = recompute_main(["--run", str(root)])
            self.assertEqual(rc, 0, err_buf.getvalue())
            stdout = buf.getvalue()
            self.assertIn("y1_margin", stdout)
            self.assertIn("y5_margin", stdout)
            self.assertIn("触发体检告警", stdout)

            results = json.loads((root / "valuation-results.json").read_text(encoding="utf-8"))
            self.assertIn("implied_anchors", results["reverse_valuation"][0])
            self.assertEqual(set(results["cases"].keys()), {"conservative", "base", "bull"})

            methods = json.loads((root / "valuation-methods.json").read_text(encoding="utf-8"))
            self.assertEqual(methods["methods"]["fcff_dcf"]["values"]["per_share_report_ccy"],
                             methods["methods"]["fcff_dcf"]["values"]["per_share"])
            self.assertIn("new_biz", methods["methods"]["sotp"]["warnings"][0])
            self.assertTrue(any("147 天" in w for w in methods["warnings"]))

            charts = (root / "charts.html").read_text(encoding="utf-8")
            self.assertNotIn("return {value: 999", charts)
            self.assertIn("fadeYears", charts)
            self.assertIn("marginMode", charts)
            self.assertIn("跨期现金空窗提示", charts)
            self.assertIn("收盘 60.00 港元/股", charts)

    def test_recompute_all_synthesizes_charts_when_missing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "run-fresh"
            root.mkdir()
            self._write_fcff_run(root, with_existing_charts=False)
            with redirect_stdout(StringIO()):
                res = recompute_run(root)
            self.assertTrue((root / "charts.html").exists())
            self.assertLessEqual(res["charts"]["max_error"], 1e-6)
            charts = (root / "charts.html").read_text(encoding="utf-8")
            self.assertIn("marginMode", charts)
            self.assertIn("data-valuation-ruler", charts)

    def test_recompute_all_preserves_exact_nonreverse_presets_tier1_ruler_and_list_wacc_grid(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "run-real-shape"
            root.mkdir()
            self._write_fcff_run(root, with_existing_charts=True)
            spec = json.loads((root / "valuation-spec.json").read_text(encoding="utf-8"))
            spec["reverse_cases"].append({
                "base_controls": {"margin": 0.32, "wacc": 0.095, "g": 0.03, "liquid_credit": 1.0},
                "target_key": "rev_scale",
                "low": "0.5",
                "high": "2.0",
            })
            (root / "valuation-spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            # Seed Pop-Mart-style list wacc_growth_sensitivity in valuation-summary.json
            summary_seed = {
                "cases": {"conservative": {"value": "10.0"}, "base": {"value": "20.0"}, "upside": {"value": "30.0"}},
                "wacc_growth_sensitivity": [
                    {"wacc": "0.095", "g": "0.025", "value": "1.0"},
                    {"wacc": "0.105", "g": "0.030", "value": "1.0"},
                ],
            }
            (root / "valuation-summary.json").write_text(json.dumps(summary_seed), encoding="utf-8")
            # Seed Xiaomi/Pop-Mart-style charts.html where ALL presets have exact=True + fixedExtraCapex + 第一档线
            cfg = {
                "id": "personal-valuation",
                "archetype": "fcff",
                "introduction": "实盘风格面板",
                "price": 80.0,
                "floor": 10.0,
                "priceUnit": "港元/股",
                "evidenceNote": "test",
                "modelNote": "test",
                "model": spec["model"],
                "controls": [
                    {"key": "margin", "label": "margin", "note": "", "min": 0.10, "max": 0.65, "step": 0.005, "scale": 100, "digits": 1, "unit": "%"},
                    {"key": "rev_scale", "label": "rev", "note": "", "min": 0.50, "max": 2.00, "step": 0.01, "scale": 100, "digits": 0, "unit": "%"},
                    {"key": "liquid_credit", "label": "cash", "note": "", "min": 0.0, "max": 1.0, "step": 0.1, "scale": 100, "digits": 0, "unit": "%"},
                    {"key": "wacc", "label": "wacc", "note": "", "min": 0.07, "max": 0.12, "step": 0.005, "scale": 100, "digits": 1, "unit": "%"},
                ],
                "presets": [
                    {"label": "保守路径", "controls": {"margin": 0.24, "rev_scale": 1.0, "wacc": 0.10, "liquid_credit": 0.8}, "fixedControls": {"g": 0.025}, "expectedValue": 10.0, "exact": True},
                    {"label": "基准路径", "controls": {"margin": 0.32, "rev_scale": 1.0, "wacc": 0.095, "liquid_credit": 1.0}, "fixedControls": {"g": 0.03}, "expectedValue": 20.0, "exact": True, "reference": True},
                    {"label": "反推利润率", "controls": {"margin": 0.32, "rev_scale": 1.0, "wacc": 0.095, "liquid_credit": 1.0}, "fixedControls": {"g": 0.03}, "expectedValue": 80.0, "exact": True},
                    {"label": "反推营收规模", "controls": {"margin": 0.32, "rev_scale": 1.0, "wacc": 0.095, "liquid_credit": 1.0}, "fixedControls": {"g": 0.03}, "expectedValue": 80.0, "exact": True},
                ],
            }
            panel = render_assumption_panel(cfg, evaluator="function evaluate(model, controls) { return {value: 999, detail: []}; }")
            ruler = render_valuation_ruler([("收盘", 80.0), ("保守值", 10.0), ("基准值", 20.0), ("第一档线", 16.0)], unit="港元/股")
            (root / "charts.html").write_text(f"<html><body>{panel}{ruler}</body></html>", encoding="utf-8")

            with redirect_stdout(StringIO()):
                res = recompute_run(root)
            self.assertLessEqual(res["charts"]["max_error"], 1e-6)
            updated_presets = res["charts"]["panel_config"]["presets"]
            # Non-reverse exact=True presets must NOT be overwritten by reverse_valuation
            self.assertAlmostEqual(updated_presets[0]["controls"]["margin"], 0.24, places=6)
            self.assertAlmostEqual(updated_presets[1]["controls"]["margin"], 0.32, places=6)
            # Both reverse presets solved to match price=60.0 on distinct target keys
            self.assertAlmostEqual(updated_presets[2]["expectedValue"], 60.0, places=6)
            self.assertAlmostEqual(updated_presets[3]["expectedValue"], 60.0, places=6)
            self.assertNotAlmostEqual(updated_presets[2]["controls"]["margin"], 0.32, places=3)
            self.assertNotAlmostEqual(updated_presets[3]["controls"]["rev_scale"], 1.0, places=3)
            # List wacc_growth_sensitivity refreshed beyond seed value "1.0"
            summary = json.loads((root / "valuation-summary.json").read_text(encoding="utf-8"))
            self.assertNotEqual(summary["wacc_growth_sensitivity"][0]["value"], "1.0")
            # Ruler "第一档线" refreshed to 0.8 * base
            charts_html = (root / "charts.html").read_text(encoding="utf-8")
            base_val = res["archetype_summary"]["cases"]["base"]["value"]
            self.assertIn(f"{float(base_val) * 0.8:.2f}", charts_html)


if __name__ == "__main__":
    unittest.main()
