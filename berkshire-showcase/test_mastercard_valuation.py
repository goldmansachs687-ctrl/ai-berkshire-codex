"""Reconcile every public Mastercard method with its browser controls."""

from decimal import Decimal as D
import json
import subprocess
from unittest import TestCase, main

import build

CASE_DIR = build.SOURCE / build.CASE_OUTPUT.parent
ENGINE = CASE_DIR / "valuation-engine.js"
EVALUATE = r"""
const api = require(process.argv[1]);
const model = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const core = model.baseline;
const cases = Object.fromEntries(Object.entries(model.scenarios).map(
  ([key, row]) => [key, api.dcf(core, row.assumptions)]
));
const assumptions = model.scenarios.base.assumptions;
const calculate = (method, changes = {}) => {
  const group = method === "pe" ? "forward" : method;
  return api.other(method, core, {...model.other_methods[group].controls, ...changes}, cases.base, assumptions);
};
const solve = (price, anchor) => api.reverse(core, assumptions, price, anchor, model.reverse.min_growth, model.reverse.max_growth);
const failure = (get) => {
  try { get(); return false; } catch (error) { return error instanceof RangeError; }
};
console.log(JSON.stringify({
  cases,
  matrix: api.matrix(core, assumptions, model.matrix.waccs, model.matrix.terminal_growths),
  reverse: ["y1_growth", "y5_growth"].map(key => solve(model.quote.value, key)),
  out_of_range: solve("99999", "y1_growth"),
  epv: calculate("epv"),
  sotp: calculate("sotp"),
  forward: calculate("forward"),
  pe: calculate("pe"),
  changed: {
    dcf: api.dcf(core, {...assumptions, wacc: "0.10"}),
    epv: calculate("epv", {maintenance_capex: "2000"}),
    sotp: calculate("sotp", {service_multiple: "25"}),
    forward: calculate("forward", {ev_ebit_multiple: "24", ev_fcff_multiple: "31"}),
    pe: calculate("pe", {pe_multiple: "29"}),
  },
  guards: [
    failure(() => api.dcf(core, {...assumptions, wacc: "0.02"})),
    failure(() => calculate("sotp", {services_revenue_share: "0.9", service_margin: "0.1"})),
    failure(() => calculate("epv", {maintenance_capex: "30000"})),
  ],
}));
"""


class MastercardValuationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = build.valuation_snapshot(CASE_DIR)
        result = subprocess.run(
            ["node", "-e", EVALUATE, str(ENGINE)], input=json.dumps(cls.snapshot),
            text=True, capture_output=True, check=True,
        )
        cls.browser = json.loads(result.stdout)

    def assert_close(self, value, expected):
        self.assertLess(abs(D(value) - D(expected)), D("0.00000001"))

    def test_dcf_all_flows_and_equity_bridges_match_python(self):
        for name, ref in self.snapshot["scenarios"].items():
            result = self.browser["cases"][name]
            for key in ("per_share", "pv_fcff", "pv_terminal", "enterprise_value", "equity_value", "net_cash"):
                self.assert_close(result[key], ref[key])
            self.assertEqual(len(result["years"]), 10)
            for actual, expected in zip(result["years"], ref["years"]):
                for key, value in expected.items():
                    self.assert_close(actual[key], value)

        for actual, expected in zip(self.browser["matrix"], self.snapshot["matrix"]["per_share"]):
            for cell, reference in zip(actual, expected):
                self.assert_close(cell, reference)
        for solved in self.browser["reverse"]:
            self.assertEqual(solved["status"], "solved")
            self.assert_close(solved["growth"], self.snapshot["reverse"][solved["key"]])
            self.assert_close(solved["per_share"], self.snapshot["quote"]["value"])
        self.assertEqual(self.browser["out_of_range"]["status"], "out_of_range")

    def test_auxiliary_reconstructions_match_and_reconcile(self):
        refs = self.snapshot["other_methods"]
        for key in ("epv", "sotp"):
            self.assert_close(self.browser[key]["per_share"], refs[key]["per_share"])
        split = self.browser["sotp"]
        self.assertEqual(D(split["network"]["ebit"]) + D(split["services"]["ebit"]), D(split["group_ebit"]))
        for key in ("ev_ebit", "ev_fcff", "pe"):
            target = refs["forward"]
            self.assert_close(self.browser["forward"][key], target[key])
            self.assert_close(self.browser["forward"]["chosen_values_per_share"][key], target["chosen_values_per_share"][key])
            for actual, expected in zip(self.browser["forward"]["implied_values_per_share"][key],
                                        target["implied_values_per_share"][key]):
                self.assert_close(actual, expected)

    def test_editing_all_five_methods_changes_the_result_and_guards_invalid_inputs(self):
        result, changed = self.browser, self.browser["changed"]
        self.assertLess(D(changed["dcf"]["per_share"]), D(result["cases"]["base"]["per_share"]))
        self.assertLess(D(changed["epv"]["per_share"]), D(result["epv"]["per_share"]))
        for key in ("sotp", "pe"):
            self.assertGreater(D(changed[key]["per_share"]), D(result[key]["per_share"]))
        for key in ("ev_ebit", "ev_fcff"):
            self.assertGreater(D(changed["forward"]["chosen_values_per_share"][key]),
                               D(result["forward"]["chosen_values_per_share"][key]))
        self.assertEqual(result["guards"], [True, True, True])


if __name__ == "__main__":
    main()
