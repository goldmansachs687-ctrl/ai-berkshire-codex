"""Reconcile every public scenario, view endpoint, reverse solve and method in Node."""

from copy import deepcopy
from decimal import Context, localcontext
import json
import math
from pathlib import Path
import subprocess
from unittest import TestCase

import study_model as model

NODE_DRIVER = r"""
const api=globalThis.StudyModel;
const batch=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const results=batch.map(({company,queries}) => queries.map(({operation,args,expect_error}) => {
  if (!expect_error) return api[operation](company,...args);
  try { api[operation](company,...args); return false; } catch (error) {return error instanceof Error;}
}));
process.stdout.write(JSON.stringify(results));
"""


def check_js(batch):
    process = subprocess.run(["node", "-e", model.browser_engine()+NODE_DRIVER],
                             input=json.dumps(batch), text=True, capture_output=True)
    if process.returncode:
        raise AssertionError(process.stderr)
    return json.loads(process.stdout)


def compare(test, actual, expected, path=""):
    if isinstance(expected, dict):
        test.assertEqual(set(actual), set(expected), path)
        for key, value in expected.items():
            compare(test, actual[key], value, path+"."+key)
    elif isinstance(expected, list):
        test.assertEqual(len(actual), len(expected), path)
        for index, (a,b) in enumerate(zip(actual, expected)):
            compare(test, a, b, f"{path}[{index}]")
    elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
        test.assertTrue(math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-8),
                        f"{path}: browser {actual} != Python {expected}")
    else:
        test.assertEqual(actual, expected, path)


def reference_vectors(test, companies):
    """Build the same Decimal reference cases for Node and the rendered pages."""
    batch = []
    references = []
    with localcontext(Context(prec=42)):
        for company in companies:
            spec = company["valuation"]
            queries, answers = [], []
            def record(operation, args, expected):
                queries.append({"operation": operation, "args": args})
                answers.append(model.public(expected))
            def evaluate(controls, scenario):
                expected = model.calculate(company, *model.inputs(company, controls, scenario))
                record("evaluate", [controls, scenario], expected)
            for scenario in spec["case_controls"]:
                evaluate({}, scenario)
                if scenario in spec.get("expected_cases", {}):
                    test.assertAlmostEqual(answers[-1]["value"], float(spec["expected_cases"][scenario]), places=7)
            for view in spec.get("views", []):
                for end in view["endpoints"]:
                    evaluate(end.get("controls", {}), end.get("scenario","base"))
            for control in spec.get("controls", []):
                default = model.inputs(company)[1].get(control["key"],0)
                value = (model.number(default)+model.number(control["max"]))/2
                evaluate({control["key"]:str(value)}, "base")
            for i, request in enumerate(spec["reverse_cases"]):
                expected = model.reverse_case(company, i)
                if expected["status"] == "solved":
                    test.assertLess(abs(expected["roundtrip_error"]), model.number("1e-16"))
                    test.assertEqual(expected["anchors"]["y5"]["year"], 5)
                record("reverse", [i], expected)
                for view in spec.get("views", []):
                    for end in view["endpoints"]:
                        edits, scenario = end.get("controls", {}), end.get("scenario", "base")
                        result = model.reverse_case(company, i, overrides=edits, scenario=scenario)
                        record("reverse", [i, edits, scenario], result)
                        selected_model, selected_controls = model.inputs(company, edits, scenario)
                        fixed = {**selected_controls, **request.get("controls", {})}
                        fixed.pop(request["key"], None)
                        test.assertEqual(result["fixed_controls"], {k: model.number(v) for k,v in fixed.items()})
                        if result["status"] != "infeasible":
                            probe = result["solved_value"] if result["status"] == "solved" else result["nearest_bound"]
                            forward = model.calculate(company, {**selected_model, **request.get("model", {})},
                                                      {**fixed, request["key"]: probe}, diagnostics=False)
                            test.assertEqual(result["anchors"], forward["anchors"])
                            price = model.number(company["quote"]["value"])
                            if result["status"] == "solved":
                                test.assertLess(abs(forward["value"]-price), model.number("1e-16"))
                            else:
                                test.assertEqual(result["nearest_price"], forward["value"])
                                test.assertEqual(result["boundary_gap"], result["nearest_price"]-price)
                                test.assertEqual(abs(result["boundary_gap"]), min(abs(result[k]-price)
                                                                                 for k in ("low_price","high_price")))
                rate_key = "ke" if company["archetype"] == "roe" else "wacc"
                if request["key"] != rate_key:
                    original_rate = request.get("controls", {}).get(rate_key, spec["reference_controls"][rate_key])
                    alternate = {rate_key: str(model.number(original_rate) + model.number(".005"))}
                    record("reverse", [i, alternate], model.reverse_case(company, i, alternate))
            factors = model.attribution(company)
            test.assertAlmostEqual(float(sum(row["amount"] for row in factors["factors"])), float(factors["spread"]), places=8)
            record("attribution", [], factors)
            record("methods", [], model.method_values(company))
            changes = {"epv":{"maintenance_capex":0}, "sotp":{"unallocated_cost_pv":3},
                       "forward":{"ev_ebit_multiple":16,"ev_fcff_multiple":18},"pe":{"pe_multiple":20}}
            parts = spec["methods"]["sotp"].get("segments", [])
            if parts:
                first = parts[0]
                changes["sotp"]["segment_values"] = {first["id"]: -abs(float(first["enterprise_value"]))-1}
            record("methods", [{}, "base", changes], model.method_values(company, changes=changes))
            batch.append({"company":company,"queries":queries})
            references.append(answers)
    return batch, references


def reconcile(test, companies):
    batch, references = reference_vectors(test, companies)
    browser = check_js(batch)
    test.assertEqual(len(browser), len(batch))
    for item, actual, expected in zip(batch,browser,references):
        test.assertEqual(len(actual), len(expected))
        for query, result, ref in zip(item["queries"],actual,expected):
            with test.subTest(symbol=item["company"]["quote"].get("symbol"), query=query):
                compare(test,result,ref)


def example(kind, m, c, reverse):
    scenarios = {key:dict(c) for key in ("conservative","base","upside")}
    probe = next(iter(c))
    scenarios["upside"][probe] = str(model.number(c[probe]) * model.number("1.1"))
    return {"archetype":kind,"quote":{"value":20,"date":"2024-12-31","symbol":kind},
            "valuation":{"model":m,"case_controls":scenarios,"reference_controls":c,"reverse_cases":reverse,
                         "methods":{key:{"unavailable":True} for key in ("epv","sotp","forward","pe")}}}


class StudyModelTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.companies = {path.parent.name: json.loads(path.read_text(encoding="utf-8"))
                         for path in sorted((Path(__file__).parent/"cases").glob("*/case.json"))}

    def test_all_company_studies(self):
        from build import CASE_OUTPUT, STUDY_OUTPUTS
        self.assertEqual(set(self.companies), {path.parent.name for path in (CASE_OUTPUT,*STUDY_OUTPUTS)})
        reconcile(self,self.companies.values())

    def test_registered_reverse_assumptions_survive_edits_and_reselection(self):
        for slug, field, edited, restored in (
            ("pdd", "liquid_credit", ".79", ".80"),
            ("apple", "margin", ".35", ".327"),
            ("mastercard", "margin", ".5", ".585"),
        ):
            company = self.companies[slug]
            queries = []
            results = []
            for row in (0, 1):
                for edits in ({}, {field: edited}, {field: restored}, {}):
                    queries.append({"operation": "reverse", "args": [row, edits, "base"]})
                    results.append(model.public(model.reverse_case(company, row, overrides=edits, scenario="base")))
            browser = check_js([{"company": company, "queries": queries}])[0]
            with self.subTest(company=slug):
                compare(self, browser, results)
                for result in results[5:]:
                    self.assertEqual(result["solved_value"], results[4]["solved_value"])
                    self.assertEqual(result["fixed_controls"], results[4]["fixed_controls"])
                    self.assertEqual(result["anchors"], results[4]["anchors"])
                if slug == "pdd":
                    self.assertNotEqual(results[0]["solved_value"], results[1]["solved_value"])
                    for i in (2, 3):
                        self.assertEqual(results[0]["solved_value"], results[i]["solved_value"])
                        self.assertEqual(results[0]["anchors"], results[i]["anchors"])

    def test_cash_flow_totals_shares_and_solved_or_bounded_quotes(self):
        for slug, company in self.companies.items():
            snapshot = model.snapshot(company)
            quote = float(company["quote"]["value"])
            values = [snapshot["cases"][key]["value"] for key in ("conservative", "base", "upside")]
            self.assertEqual(values, sorted(values), slug)
            for scenario, result in snapshot["cases"].items():
                with self.subTest(slug=slug, scenario=scenario):
                    inputs, _ = model.inputs(company, scenario=scenario)
                    shares = float(inputs.get("equityUnits", inputs.get("shares",1)))
                    fx = float(inputs.get("fx",1))
                    forecast = result["forecast"]
                    self.assertEqual(result["anchors"]["y1"],forecast[0])
                    self.assertEqual(result["anchors"]["y5"],forecast[4])
                    if company["archetype"] == "roe":
                        self.assertAlmostEqual(sum(row["pv"] for row in forecast), result["explicit_pv"], places=7)
                        raw_book = result["adj_bv0"] + result["explicit_pv"] + result["terminal_pv"] + result["bridge"] / shares
                        self.assertAlmostEqual(raw_book * result["dilution_factor"] / fx, result["value"], places=7)
                        continue
                    for row in forecast:
                        self.assertAlmostEqual(row["nopat"]-row["net_reinvestment"],row["fcff"], places=7)
                    self.assertAlmostEqual(sum(row["pv"] for row in forecast)+result["stub_pv"],result["explicit_pv"],places=7)
                    self.assertAlmostEqual(result["explicit_pv"]+result["fade_pv"]+result["terminal_pv"],result["operating_value"],places=7)
                    self.assertAlmostEqual((result["operating_value"]+result["bridge"])/shares/fx,result["value"],places=7)
            for reverse in snapshot["reverse"]:
                with self.subTest(slug=slug, reverse=reverse["key"]):
                    self.assertIn(reverse["status"],("solved","outside"))
                    lower,upper=sorted([reverse["low_price"],reverse["high_price"]])
                    if reverse["status"] == "outside":
                        self.assertFalse(lower <= quote <= upper)
                        key = "low_anchors" if abs(reverse["low_price"]-quote) <= abs(reverse["high_price"]-quote) else "high_anchors"
                        self.assertEqual(reverse["anchors"],reverse[key])
                    else:
                        self.assertLessEqual(lower,quote)
                        self.assertGreaterEqual(upper,quote)
                        self.assertAlmostEqual(reverse["recovered_price"],quote,places=8)
            sotp=snapshot["methods"]["sotp"]
            if not sotp.get("unavailable"):
                total=sum(row["enterprise_value"] for row in sotp["segments"])-sotp["overhead"]
                self.assertAlmostEqual(total+sotp["bridge"],sotp["equity_value"],places=7)
            pe=snapshot["methods"]["pe"]
            if pe.get("value") is not None:
                self.assertAlmostEqual(pe["value"],pe["eps"]*pe["pe_multiple"],places=7)

    def test_input_errors_and_nonpositive_method_denominators(self):
        company = self.companies["mastercard"]
        queries = []
        def reject(operation, args, callback):
            with self.assertRaises(ValueError):
                callback()
            queries.append({"operation":operation,"args":args,"expect_error":True})
        for edit in ({"margin":-1},{"wacc":"NaN"},{"rev_scale":""}):
            reject("evaluate",[edit],lambda: model.inputs(company,edit))
        for edit in ({"epv":{"maintenance_capex":-1}}, {"sotp":{"segment_values":{"missing":100}}},
                     {"pe":{"pe_multiple":0}}, {"forward":{"ev_ebit_multiple":-5}}):
            reject("methods",[{},"base",edit],lambda: model.method_values(company,changes=edit))
        edits={"pe":{"net_income":-1},"forward":{"ebit":0,"fcff":-1},"epv":{"normalized_nopat":-1000000}}
        actual=model.method_values(company,changes=edits)
        self.assertIsNone(actual["forward"]["implied_ev_ebit"])
        self.assertIsNone(actual["forward"]["fcff_value"])
        self.assertIsNone(actual["pe"]["value"])
        self.assertTrue(actual["epv"]["unavailable"])
        queries.append({"operation":"methods","args":[{},"base",edits]})
        results=check_js([{"company":company,"queries":queries}])[0]
        self.assertTrue(all(results[:-1]))
        compare(self,results[-1],model.public(actual))

    def test_sources_cover_legacy_worksheets_and_each_case(self):
        import build
        for company in self.companies.values():
            self.assertIn(company["quote"]["source"],build.sources_of(company))
            self.assertTrue(build.validate_case_references(company))
        ma=self.companies["mastercard"]
        dangling=deepcopy(ma)
        dangling["scenarios"][0]["sources"].append("missing")
        with self.assertRaises(ValueError):
            build.validate_case_references(dangling)
        registered=build.validate_case_references(ma)-{ma["sources"]["visa_guidance"]["url"]}
        with self.assertRaises(ValueError):
            build.valuation_snapshot(build.SOURCE/build.CASE_OUTPUT.parent,registered_urls=registered)

    def test_financial_and_cyclical_models_and_unreachable_quotes(self):
        roe = example("roe", {"bvps":15,"horizon":5,"payoutRatio":.6,"terminalRoe":.15,"fx":.85,
                              "balance_date":"2024-03-31","bookLabel":"BVPS + after-tax CSM"},
                      {"roe":.14,"ke":.1,"bv_haircut":.05,"g":.03},
                      [{"key":"roe","low":.02,"high":.30},{"key":"bv_haircut","low":0,"high":.9}])
        epv = example("epv", {"midRevenue":100,"cycleRevenue":120,"cycleMargin":.3,"tax":.25,"da":3,
                              "normalNwc":1,"horizon":5,"waccBasis":"nominal","reproductionValuePerShare":15,
                              "equityUnits":10,"fx":1},
                      {"mid_margin":.22,"cycle_years":1.5,"maint_capex":2,"wacc":.1},
                      [{"key":"mid_margin","low":.04,"high":.45}])
        outside=deepcopy(epv)
        outside["quote"]["value"]=400
        self.assertEqual(model.reverse_case(outside,0)["status"],"outside")
        insurance = deepcopy(roe)
        insurance["valuation"]["model"].update(lifeInsurer=True, bookBasis="bvps_plus_after_tax_csm", afterTaxCsmPerShare=4)
        insurance_ev = deepcopy(insurance)
        insurance_ev["valuation"]["model"].update(bookBasis="evps", evps=19)
        reconcile(self,[roe,epv,outside,insurance,insurance_ev])
