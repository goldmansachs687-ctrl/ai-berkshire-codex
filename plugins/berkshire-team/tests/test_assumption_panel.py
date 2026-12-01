from decimal import Decimal
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'))
from assumption_panel import ARCHETYPE_EVALUATORS, load_evaluator, render_assumption_panel
from valuation_archetypes import attribute_spread, evaluate_archetype, reverse_solve, run_archetype_analysis


class AssumptionPanelTests(unittest.TestCase):
    def config(self, price, floor):
        controls = [dict(key=k, min=-1, max=1, step=.5, scale=1) for k in ("a", "b", "c")]
        preset = dict(label="stress", controls={c["key"]: 0 for c in controls}, expectedValue=-5)
        return dict(price=price, floor=floor, controls=controls, presets=[preset])

    def run_js_evaluator(self, archetype, model, controls_list):
        js = load_evaluator(archetype)
        payload = json.dumps(dict(model=model, controlsList=controls_list))
        body = (
            js + "\nconst input = " + payload + ";\n"
            "const out = input.controlsList.map(c => {\n"
            "  try { return {ok: true, res: evaluate(input.model, c)}; }\n"
            "  catch (e) { return {ok: false, err: e.message}; }\n"
            "});\n"
        )
        node = shutil.which("node") or next((p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if Path(p).exists()), None)
        if node:
            proc = subprocess.run([node, "-"], input=body + "process.stdout.write(JSON.stringify(out));", text=True, capture_output=True, check=True)
            return json.loads(proc.stdout)
        if shutil.which("osascript"):
            proc = subprocess.run(["osascript", "-l", "JavaScript", "-e", body + "JSON.stringify(out);"], text=True, capture_output=True, check=True)
            return json.loads(proc.stdout.strip())
        self.skipTest("no JS runtime (node or osascript) available")

    def test_nonpositive_conservative_estimates_keep_raw_amounts(self):
        for floor in ("-4.125", "0", "3"):
            with self.subTest(floor=floor):
                config = self.config("2.50", floor)
                html = render_assumption_panel(config)
                data = json.loads(re.search(r'data-ap="config">(.*?)</script>', html).group(1))
                self.assertEqual(data["floor"], float(floor))
                self.assertEqual(data["price"], 2.5)
                self.assertEqual(data["presets"][0]["expectedValue"], -5)
                self.assertEqual(config["floor"], floor)

    def test_related_endpoints_share_one_view_and_reference_is_secondary(self):
        cfg = self.config(10, 5)
        preset = cfg["presets"][0]
        cfg["presets"] = [
            dict(preset, group="效率", variant="22% 利润率"),
            dict(preset, label="high", group="效率", variant="24% 利润率"),
            dict(preset, label="原参考", reference=True),
        ]
        html = render_assumption_panel(cfg)
        data = json.loads(re.search(r'data-ap="config">(.*?)</script>', html).group(1))
        self.assertEqual(data["presetGroups"], [
            dict(label="效率", reference=False, variants=[
                dict(label="22% 利润率", index=0), dict(label="24% 利润率", index=1)]),
            dict(label="原参考", reference=True, variants=[dict(label="原参考", index=2)]),
        ])
        self.assertNotIn("<select", html)
        self.assertNotIn("presetGroups", cfg)

    def test_legacy_presets_stay_separately_accessible(self):
        cfg = self.config(10, 5)
        cfg["presets"].append(dict(cfg["presets"][0], label="strong"))
        html = render_assumption_panel(cfg)
        data = json.loads(re.search(r'data-ap="config">(.*?)</script>', html).group(1))
        self.assertEqual([g["label"] for g in data["presetGroups"]], ["stress", "strong"])
        self.assertEqual([g["variants"][0]["index"] for g in data["presetGroups"]], [0, 1])

    def test_price_must_be_positive_and_price_and_floor_must_be_finite(self):
        for price, floor in ((0, 10), (-1, 10), (float("inf"), 10),
                             (2.5, float("nan")), (2.5, float("-inf"))):
            with self.subTest(price=price, floor=floor), self.assertRaises(ValueError):
                render_assumption_panel(self.config(price, floor))

    def test_archetype_selection_and_validation(self):
        for name in ARCHETYPE_EVALUATORS:
            cfg = dict(self.config(10, 5), archetype=name)
            html_via_cfg = render_assumption_panel(cfg)
            html_via_arg = render_assumption_panel(self.config(10, 5), evaluator=name)
            self.assertIn("function evaluate(model, controls)", html_via_cfg)
            self.assertEqual(
                re.sub(r'data-ap="config">.*?</script>', '', html_via_cfg),
                re.sub(r'data-ap="config">.*?</script>', '', html_via_arg),
            )
        for bad in ("unknown_archetype", "", 123):
            with self.assertRaises(ValueError):
                load_evaluator(bad)
            with self.assertRaises(ValueError):
                render_assumption_panel(self.config(10, 5), evaluator=bad)

    def test_capex_archetype_matches_dual_engine_model_and_guards(self):
        model = dict(
            rows=[
                dict(ebit=70, net_reinvestment=75, adjustableEbit=True, adjustableCapex=True),
                dict(ebit=85, net_reinvestment=60),
                dict(ebit=101, net_reinvestment=40),
                dict(ebit=119, net_reinvestment=33),
                dict(ebit=130, net_reinvestment=18),
            ],
            tax=0.20,
            g=0.025,
            roic=0.18,
            bridge=23,
            shares=6,
            fx=1.25,
            amountUnit="十亿元人民币",
        )
        cases = [
            (dict(wacc=0.095, core_ebit=70, maint_capex=0, extra_capex=0), 125.49645215700674),
            (dict(wacc=0.095, core_ebit=60, maint_capex=0, extra_capex=0), 124.52232734726549),
            (dict(wacc=0.095, core_ebit=70, maint_capex=20, extra_capex=0), 101.29730300341202),
            (dict(wacc=0.095, core_ebit=60, maint_capex=20, extra_capex=0), 100.32317819367077),
            (dict(wacc=0.095, core_ebit=70, maint_capex=0, extra_capex=15), 123.66996813874190),
        ]
        results = self.run_js_evaluator("capex", model, [c for c, _ in cases])
        for (ctrl, expected), out in zip(cases, results):
            self.assertTrue(out["ok"], out)
            self.assertAlmostEqual(out["res"]["value"], expected, places=9)
            detail = dict(out["res"]["detail"])
            for year in range(1, 6):
                self.assertIn(f"Y{year} 企业自由现金流", detail)
            for label in ("预测期现值合计", "永续期首年现金流（扣增量维护后）", "终值折现", "资本桥净额"):
                self.assertIn(label, detail)
            # Diagnostic rows may grow; preserve the original valuation checks
            # without freezing presentation to its old nine-row layout.
            self.assertIn(out["res"]["warnings"][0], detail.values())
        bad_results = self.run_js_evaluator("capex", model, [
            dict(wacc=0.02, core_ebit=70, maint_capex=0),
            dict(wacc=0.095, core_ebit=70, maint_capex=-5),
        ])
        self.assertTrue(all(not r["ok"] for r in bad_results))

    def test_roe_archetype_matches_residual_income_and_justified_pb(self):
        model = dict(bvps=40.0, horizon=5, equityUnits=1.0, fx=1.0, amountUnit="元人民币 / 股")
        # Constant ROE=12%, ke=10%, g=4%, haircut=20% => adjBV0 = 32, Justified P/B = (0.12 - 0.04)/(0.10 - 0.04) = 4/3 => 42.6666666667
        # Constant ROE=8% < ke=10%, g=3%, haircut=25% => adjBV0 = 30, Justified P/B = (0.08 - 0.03)/(0.10 - 0.03) = 5/7 => 21.4285714286
        cases = [
            (dict(roe=0.12, bv_haircut=0.20, ke=0.10, g=0.04), 32.0 * (0.12 - 0.04) / (0.10 - 0.04)),
            (dict(roe=0.08, bv_haircut=0.25, ke=0.10, g=0.03), 30.0 * (0.08 - 0.03) / (0.10 - 0.03)),
            (dict(roe=0.10, bv_haircut=0.0, ke=0.10, g=0.04), 40.0),
        ]
        results = self.run_js_evaluator("roe", model, [c for c, _ in cases])
        for (ctrl, expected), out in zip(cases, results):
            self.assertTrue(out["ok"], out)
            self.assertAlmostEqual(out["res"]["value"], expected, places=9)
        bad_results = self.run_js_evaluator("roe", model, [
            dict(roe=0.12, bv_haircut=0.1, ke=0.04, g=0.04),
            dict(roe=0.03, bv_haircut=0.1, ke=0.10, g=0.04),
            dict(roe=0.12, bv_haircut=1.0, ke=0.10, g=0.03),
        ])
        self.assertTrue(all(not r["ok"] for r in bad_results))

    def test_roe_preserves_per_share_units_and_converts_total_bridge_once(self):
        controls = dict(roe=.079, ke=.10, g=.03)
        for units, bridge, expected in (
            (1, {}, 28), (10, {}, 28), (10, {"fixedBridge": 20}, 30),
            (10, {"bridgePerShare": 2}, 30),
        ):
            with self.subTest(units=units, bridge=bridge):
                model = dict(bvps=40, shares=units, fx=2, **bridge)
                calculated = evaluate_archetype("roe", model, controls)
                browser = self.run_js_evaluator("roe", model, [controls])[0]
                self.assertTrue(browser["ok"], browser)
                self.assertAlmostEqual(float(calculated["value"]), expected / 2)
                self.assertAlmostEqual(browser["res"]["value"], expected / 2)
                self.assertAlmostEqual(float(calculated["implied_pb_reported"]), expected / 40)
        for field in ("fixedBridge", "bridge"):
            missing_shares = {"bvps": 40, field: 20}
            with self.assertRaisesRegex(ValueError, "requires shares"):
                evaluate_archetype("roe", missing_shares, controls)
            self.assertFalse(self.run_js_evaluator("roe", missing_shares, [controls])[0]["ok"])
        ambiguous = dict(bvps=40, shares=10, fixedBridge=20, bridgePerShare=2)
        with self.assertRaisesRegex(ValueError, "either"):
            evaluate_archetype("roe", ambiguous, controls)
        self.assertFalse(self.run_js_evaluator("roe", ambiguous, [controls])[0]["ok"])

    def test_three_fcff_controls_use_fixed_growth_and_price_cannot_identify_an_unused_control(self):
        model = dict(forecast=[dict(revenue=100, adjustableMargin=True)],
                     g=0, roic=.15, shares=1, tax=.20)
        controls = dict(margin=.20, wacc=.10, liquid_credit=.80)
        value = evaluate_archetype("fcff", model, controls)["value"]
        self.assertAlmostEqual(float(value), 160)
        browser = self.run_js_evaluator("fcff", model, [controls])[0]
        self.assertTrue(browser["ok"], browser)
        self.assertAlmostEqual(browser["res"]["value"], 160)
        with self.assertRaisesRegex(ValueError, "cannot be identified"):
            reverse_solve("fcff", model, controls, target_key="liquid_credit", price=value, low=0, high=1)

    def test_epv_archetype_matches_zero_growth_epv_and_cycle_windfall(self):
        model = dict(
            cycleRevenue=300.0,
            cycleMargin=0.35,
            cycleExtraCapex=5.0,
            midRevenue=240.0,
            tax=0.25,
            da=20.0,
            normalNwc=2.0,
            horizon=5,
            fixedBridge=40.0,
            equityUnits=10.0,
            fx=1.0,
            amountUnit="亿元人民币",
        )
        # When cycle_years = 0 and g = 0, midOwnerEarnings = 240 * 0.15 * 0.75 + 20 - 18 - 2 = 27.0
        # EPV = 27.0 / 0.10 = 270.0; + bridge 40.0 = 310.0; / 10 shares = 31.0
        # When cycle_years = 2, cycleFCFF = 300 * 0.35 * 0.75 + 20 - 18 - 5 - 2 = 73.75 (windfall +46.75/yr for Y1, Y2)
        windfall_pv = 46.75 / 1.10 + 46.75 / (1.10 ** 2)
        cases = [
            (dict(mid_margin=0.15, cycle_years=0, maint_capex=18.0, wacc=0.10), 31.0),
            (dict(mid_margin=0.15, cycle_years=2, maint_capex=18.0, wacc=0.10), 31.0 + windfall_pv / 10.0),
        ]
        results = self.run_js_evaluator("epv", model, [c for c, _ in cases])
        for (ctrl, expected), out in zip(cases, results):
            self.assertTrue(out["ok"], out)
            self.assertAlmostEqual(out["res"]["value"], expected, places=9)
        bad_results = self.run_js_evaluator("epv", model, [
            dict(mid_margin=0.15, cycle_years=6, maint_capex=18.0, wacc=0.10),
            dict(mid_margin=0.15, cycle_years=-1, maint_capex=18.0, wacc=0.10),
            dict(mid_margin=0.15, cycle_years=2, maint_capex=18.0, wacc=0.10, g=0.03),
        ])
        self.assertTrue(all(not r["ok"] for r in bad_results))
        with self.assertRaisesRegex(ValueError, "zero terminal growth"):
            evaluate_archetype("epv", dict(model, g=.03), cases[0][0])

    def test_python_archetype_solver_and_shapley_attribution_match_js(self):
        # 1. ROE reverse solve + Shapley attribution + JS parity
        roe_model = dict(bvps=40.0, horizon=5, equityUnits=1.0, fx=1.0)
        solved_roe = reverse_solve(
            "roe",
            roe_model,
            dict(roe="0.12", bv_haircut="0.15", ke="0.10", g="0.03"),
            target_key="roe",
            price="28.00",
            low="0.03",
            high="0.20",
        )
        self.assertLess(abs(solved_roe["roundtrip_error"]), Decimal("1e-25"))
        js_roe = self.run_js_evaluator("roe", roe_model, [{k: float(v) for k, v in solved_roe["controls"].items()}])[0]
        self.assertAlmostEqual(js_roe["res"]["value"], 28.0, places=9)
        attr_roe = attribute_spread(
            "roe",
            roe_model,
            dict(roe="0.08", bv_haircut="0.25", ke="0.10", g="0.03"),
            dict(roe="0.12", bv_haircut="0.0", ke="0.10", g="0.03"),
        )
        self.assertLess(abs(attr_roe["reconciled_sum"] - attr_roe["spread"]), Decimal("1e-25"))

        # 2. EPV reverse solve + Shapley attribution + JS parity
        epv_model = dict(
            cycleRevenue=300.0, cycleMargin=0.35, cycleExtraCapex=5.0,
            midRevenue=240.0, tax=0.25, da=20.0, normalNwc=2.0,
            horizon=5, fixedBridge=40.0, equityUnits=10.0, fx=1.0,
        )
        solved_epv = reverse_solve(
            "epv",
            epv_model,
            dict(mid_margin="0.15", cycle_years="2", maint_capex="18", wacc="0.10"),
            target_key="mid_margin",
            price="26.50",
            low="0.01",
            high="0.30",
        )
        self.assertLess(abs(solved_epv["roundtrip_error"]), Decimal("1e-25"))
        js_epv = self.run_js_evaluator("epv", epv_model, [{k: float(v) for k, v in solved_epv["controls"].items()}])[0]
        self.assertAlmostEqual(js_epv["res"]["value"], 26.50, places=9)
        spec_out = run_archetype_analysis({
            "archetype": "epv",
            "price": "26.50",
            "model": epv_model,
            "reference_controls": dict(mid_margin="0.15", cycle_years="0", maint_capex="18", wacc="0.10"),
            "reverse_cases": [dict(
                base_controls=dict(mid_margin="0.15", cycle_years="2", maint_capex="18", wacc="0.10"),
                target_key="mid_margin", low="0.01", high="0.30",
            )],
            "views": [dict(
                id="base", label="Mid-cycle",
                endpoints=[dict(mid_margin="0.15", cycle_years="0", maint_capex="18", wacc="0.10")],
            )],
            "attributions": [dict(
                low_controls=dict(mid_margin="0.10", cycle_years="0", maint_capex="21", wacc="0.10"),
                high_controls=dict(mid_margin="0.15", cycle_years="2", maint_capex="18", wacc="0.10"),
            )],
        })
        self.assertEqual(spec_out["reference"]["value"], Decimal("31"))
        self.assertLess(abs(spec_out["attributions"][0]["reconciled_sum"] - spec_out["attributions"][0]["spread"]), Decimal("1e-25"))

    def test_exact_and_reference_presets_allow_values_between_ticks(self):
        config = self.config(10, 5)
        config['controls'][0].update(min=.05, step=.005)
        preset = config['presets'][0]
        preset['controls']['a'] = .1033
        with self.assertRaisesRegex(ValueError, 'between slider steps'):
            render_assumption_panel(config)
        for flag in ('exact', 'reference'):
            config['presets'] = [{**preset, flag: True}]
            html = render_assumption_panel(config)
            payload = json.loads(re.search(r'data-ap="config">(.*?)</script>', html).group(1))
            self.assertEqual(payload['presets'][0]['controls']['a'], .1033)
        config['presets'][0]['controls']['a'] = .0499
        with self.assertRaisesRegex(ValueError, 'outside slider range'):
            render_assumption_panel(config)

    def test_panel_template_supports_extreme_negative_discount_multiple_note_and_fixed_controls(self):
        cfg = self.config(30, 5)
        cfg['presets'][0]['fixedControls'] = {'g': 0.03}
        html = render_assumption_panel(cfg)
        self.assertIn('现价约为该估值的', html)
        self.assertIn('evalControls', html)
        self.assertIn('marginMode', render_assumption_panel(dict(cfg, archetype='fcff')))

    def test_fcff_parallel_shift_and_sanity_details_in_js_evaluator(self):
        fcff_model = dict(
            rows=[
                dict(revenue=100, margin=.20, netReinvestment=10),
                dict(revenue=120, margin=.24, netReinvestment=10),
                dict(revenue=140, margin=.28, netReinvestment=10),
                dict(revenue=160, margin=.30, netReinvestment=10),
                dict(revenue=180, margin=.30, netReinvestment=10),
            ],
            tax=.20, roic=.25, shares=10, margin=.30, marginMode='parallel_shift',
            balance_date='2026-06-30', valuation_as_of='2026-11-24',
        )
        ctrl = dict(margin=.35, wacc=.10, g=.03, liquid_credit=1)
        py_res = evaluate_archetype('fcff', fcff_model, ctrl)
        js_res = self.run_js_evaluator('fcff', fcff_model, [ctrl])[0]
        self.assertTrue(js_res['ok'], js_res)
        self.assertLess(abs(Decimal(str(js_res['res']['value'])) - py_res['value']), Decimal('1e-9'))
        detail = dict(js_res['res']['detail'])
        self.assertIn('增量 ROIC 体检提示', detail)
        self.assertIn('终值占比体检提示', detail)
        self.assertIn('跨期现金空窗提示', detail)


if __name__ == "__main__":
    unittest.main()
