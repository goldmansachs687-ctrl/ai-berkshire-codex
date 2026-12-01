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
  standalone: Object.fromEntries(["epv", "sotp", "forward", "pe"].map(method => {
    const group = method === "pe" ? "forward" : method;
    const assumptionsWithoutValidTerminal = {...assumptions, wacc: assumptions.terminal_growth};
    return [method, api.other(method, core, model.other_methods[group].controls, null, assumptionsWithoutValidTerminal)];
  })),
  guards: [
    failure(() => api.dcf(core, {...assumptions, wacc: "0.02"})),
    failure(() => calculate("sotp", {services_revenue_share: "0.9", service_margin: "0.1"})),
    failure(() => calculate("epv", {maintenance_capex: "30000"})),
  ],
}));
"""


def check_worksheet_interactions(page):
    """Run the advanced worksheet's state-isolation regression in the offline browser suite."""
    from playwright.sync_api import expect

    page.locator('[data-language="en"]').click()
    panel = page.locator("#advanced-valuation")
    if panel.get_attribute("open") is None:
        panel.locator(":scope > summary").click()
    result = panel.locator("#valuation-result .val-base strong").first
    active_tab = page.locator("#method-tabs [aria-pressed=true]")

    def select(method):
        page.locator(f'#method-tabs [data-method="{method}"]').click()

    select("pe")
    pe_value = result.inner_text()
    select("epv")
    epv_value = result.inner_text()
    select("forward")
    multiple = panel.locator("#val-input-forward-ev_ebit_multiple")
    multiple.fill("0")
    expect(multiple).to_have_attribute("aria-invalid", "true")
    expect(active_tab).to_have_attribute("data-method", "forward")
    select("pe")
    expect(result).to_have_text(pe_value)
    panel.get_by_role("button", name="Reset inputs").click()
    select("forward")
    expect(multiple).to_have_value("0")
    panel.get_by_role("button", name="Reset inputs").click()

    select("dcf")
    panel.locator("#val-input-dcf-y10_growth").fill("")
    select("epv")
    expect(result).to_have_text(epv_value)
    select("dcf")
    panel.locator("#val-input-dcf-tax").fill("")
    select("epv")
    expect(panel.locator("#valuation-result")).to_contain_text("Normalized tax rate")
    select("sotp")
    expect(result).to_be_visible()
    select("dcf")
    panel.get_by_role("button", name="Reset inputs").click()
    select("epv")
    expect(result).to_have_text(epv_value)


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

    def test_auxiliary_worksheets_depend_on_operating_inputs_independently_of_dcf_terminal(self):
        for key in ("epv", "sotp", "forward", "pe"):
            self.assertEqual(self.browser["standalone"][key], self.browser[key])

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
