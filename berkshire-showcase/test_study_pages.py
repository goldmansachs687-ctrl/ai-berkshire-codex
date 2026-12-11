"""Test the public navigation and independent case calculators."""

from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import subprocess
from unittest import TestCase
from urllib.parse import urlsplit

import build
from study_model import snapshot
from study_pages import load_study, reference_panel, reverse_display


class Links(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.ids = []
        self.links = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        item = dict(attrs)
        if "id" in item:
            self.ids.append(item["id"])
        if tag == "a" and item.get("href"):
            self.links.append(urlsplit(item["href"]))


class StudyPageTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.studies = build.build_studies()
        cls.cio = build.build_cio()
        cls.pages = {Path("index.html"): build.build(), build.CASE_OUTPUT: build.build_case(), **cls.studies,
                     Path("cio/index.html"): cls.cio[Path("cio/index.html")]}

    def test_homepage_introduces_the_system_before_real_cases_and_sandbox(self):
        home = Links(self.pages[Path("index.html")])
        order = [home.ids.index(key) for key in ("home", "cases", "demo")]
        self.assertEqual(order, sorted(order))
        visited = {route.path for route in home.links}
        self.assertTrue({path.as_posix() for path in self.studies}.issubset(visited))

    def test_homepage_links_directly_to_every_valuation_chapter(self):
        home = Links(self.pages[Path("index.html")])
        valuations = {route.path for route in home.links if route.fragment == "valuation-analysis"}
        self.assertEqual(valuations, {path.as_posix() for path in (build.CASE_OUTPUT, *self.studies)})

    def test_all_public_relative_links_and_fragments_resolve(self):
        graphs = {path: Links(page) for path, page in self.pages.items()}
        for path, page in graphs.items():
            for route in page.links:
                if route.scheme or route.netloc:
                    continue
                target = path.parent / route.path if route.path else path
                if route.path.endswith("/"):
                    target /= "index.html"
                target = Path(posixpath.normpath(target.as_posix()))
                self.assertIn(target, graphs)
                if route.fragment:
                    self.assertIn(route.fragment, graphs[target].ids)

    def test_cio_publication_uses_only_explicit_local_assets(self):
        self.assertEqual(set(self.cio), {Path("cio")/n for n in ("index.html", "app.js", "model.js", "style.css")})
        page = self.cio[Path("cio/index.html")]
        for asset in ("app.js", "model.js", "style.css"):
            self.assertIn(f'"./{asset}"', page)
        self.assertIn("connect-src 'none'", page)
        self.assertIn("form-action 'none'", page)

    def test_all_study_calculators_reproduce_the_defaults_and_recompute(self):
        cases = {path.parent.name: load_study(build.SOURCE / path.parent) for path in self.studies}
        script = r"""
const api = require(process.argv[1]);
const output = {};
for (const [slug, data] of Object.entries(JSON.parse(require("node:fs").readFileSync(0, "utf8")))) {
  for (const lab of data.labs) {
    const inputs = Object.fromEntries(lab.inputs.map(row => [row.key, row.value]));
    const edit = {
      segment: { gross_margin: "35" },
      cash_capitalization: { discount: "20" },
      inventory_cash: { scenario_days: inputs.starting_days },
      reverse_fcff: { margin: "22" },
      dso: { scenario_dso: inputs.starting_dso },
    };
    const format = (data) => Object.fromEntries(Object.entries(data).map(([key, value]) => [key, api.format(value)]));
    output[slug + ":" + lab.kind] = [
      format(api.calculate(lab.kind, inputs)),
      format(api.calculate(lab.kind, {...inputs, ...edit[lab.kind]})),
    ];
  }
}
console.log(JSON.stringify(output));
"""
        run = subprocess.run(["node", "-e", script, str(build.SOURCE / "cases" / "study.js")],
                             input=json.dumps(cases), text=True, capture_output=True, check=True)
        values = json.loads(run.stdout)
        self.assertEqual(len(values), 5)
        self.assertEqual(values["xiaomi:segment"][0]["breakeven_margin"], "33.50")
        self.assertEqual(values["xiaomi:segment"][1]["profit"], "359.26")
        self.assertEqual(values["pop-mart:cash_capitalization"][0]["capitalized_cash"], "46,351.60")
        self.assertEqual(values["pop-mart:cash_capitalization"][1]["capitalized_cash"], "23,175.80")
        self.assertEqual(values["pop-mart:inventory_cash"][0]["cash_release"], "1,455.16")
        self.assertEqual(values["pop-mart:inventory_cash"][1]["cash_release"], "0.00")
        self.assertEqual(values["pdd:reverse_fcff"][0]["implied_margin"], "19.58")
        self.assertNotEqual(values["pdd:reverse_fcff"][0]["per_ads"], values["pdd:reverse_fcff"][1]["per_ads"])
        self.assertEqual(values["nvidia:dso"][0]["cash_tied"], "5.09")
        self.assertEqual(values["nvidia:dso"][1]["cash_tied"], "0.00")


class ChapterStructure(HTMLParser):
    """Inspect the report's ordinary entry points, independently of embedded JSON."""
    def __init__(self, page):
        super().__init__()
        self.in_main = False
        self.section_depth = 0
        self.in_nav = False
        self.chapters, self.navigation, self.views, self.methods = [], [], [], []
        self.sliders, self.numbers, self.disclosures = set(), set(), set()
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main":
            self.in_main = True
        if tag == "nav":
            self.in_nav = True
        if tag == "section" and self.in_main:
            if self.section_depth == 0:
                self.chapters.append(attrs.get("id"))
            self.section_depth += 1
        if self.in_nav and tag == "a":
            self.navigation.append(attrs["href"])
        if "data-view" in attrs:
            self.views.append(attrs["data-view"])
        if "data-method" in attrs:
            self.methods.append(attrs["data-method"])
        if "data-slider" in attrs:
            self.sliders.add(attrs["data-slider"])
        if "data-control" in attrs:
            self.numbers.add(attrs["data-control"])
        if tag == "details":
            self.disclosures.add(attrs.get("id"))

    def handle_endtag(self, tag):
        if tag == "section" and self.in_main:
            self.section_depth -= 1
        if tag == "main":
            self.in_main = False
        if tag == "nav":
            self.in_nav = False


class ReportContractTests(TestCase):
    def test_openings_follow_the_dated_quote_and_solved_anchors(self):
        for slug, metric in (("pdd", "margin"), ("xiaomi", "ebit")):
            with self.subTest(slug=slug):
                company = load_study(build.SOURCE / "cases" / slug)
                quote = company["quote"]
                quote["date"] = "2027-01-08T16:00:00" + quote["date"][-6:]
                quote["value"] = float(quote["value"]) + 1
                data = snapshot(company)
                hero, _ = reverse_display(company, data)
                self.assertIn("2027 年 1 月 8 日", hero)
                self.assertIn("January 8, 2027", hero)
                self.assertIn(f'{quote["value"]:.2f}', hero)
                for request, row in zip(company["valuation"]["reverse_cases"], data["reverse"]):
                    if not request.get("anchor_name"):
                        continue
                    for year in ("y1", "y5"):
                        value = row["anchors"][year][metric]
                        if metric == "margin":
                            self.assertIn(f"{100 * value:.2f}".rstrip("0").rstrip(".") + "%", hero)
                        else:
                            self.assertIn(f"{10 * value:,.2f} 亿元人民币", hero)
                            self.assertIn(f"RMB {value:,.2f} billion", hero)
                data["reverse"].reverse()
                company["valuation"]["reverse_cases"].reverse()
                self.assertEqual(reverse_display(company, data)[0], hero)

    def test_cash_comparison_falls_back_when_an_alternative_cannot_recover_the_quote(self):
        company = load_study(build.SOURCE / "cases" / "pdd")
        company["valuation"]["reverse_cases"][1]["high"] = ".03"
        data = snapshot(company)
        self.assertEqual(data["reverse"][1]["status"], "outside")
        hero, _ = reverse_display(company, data)
        del company["quote_readthrough"]
        self.assertEqual(hero, reverse_display(company, data)[0])

    def test_hero_uses_nearest_price_across_all_unsolved_paths(self):
        company = load_study(build.SOURCE / "cases" / "tesla")
        data = snapshot(company)
        hero, _ = reverse_display(company, data)
        price = float(company["quote"]["value"])
        closest = min((v for row in data["reverse"] for v in (row["low_price"], row["high_price"])),
                      key=lambda value: abs(value - price))
        self.assertIn(f"USD {closest:.2f}", hero)
        self.assertIn("operations normalize in year one", hero)
        self.assertIn("Y1 margin 20.0%", hero)
        self.assertIn("Y5 margin 20.0%", hero)
        data["reverse"].reverse()
        company["valuation"]["reverse_cases"].reverse()
        self.assertEqual(reverse_display(company, data)[0], hero)

    def test_maintenance_reverse_compares_cash_flow_at_both_anchors(self):
        company = load_study(build.SOURCE / "cases" / "amazon")
        data = snapshot(company)
        _, cards = reverse_display(company, data)
        row = data["reverse"][0]
        expected = [row["anchors"][year]["fcff"] - data["reference"]["anchors"][year]["fcff"]
                    for year in ("y1", "y5")]
        self.assertIn("Y1 / Y5 change in FCFF from base", cards)
        self.assertIn(" / ".join(f"{value:+,.2f}" for value in expected), cards)

    def test_quote_equal_to_tier_one_meets_threshold(self):
        company = load_study(build.SOURCE / "cases" / "apple")
        data = snapshot(company)
        company["quote"]["value"] = data["cases"]["base"]["value"] * .8
        self.assertIn("Meets the tier-one price condition", reference_panel(company, data))

    def test_all_eleven_offline_pages_share_three_chapters_and_five_methods(self):
        pages = {build.CASE_OUTPUT: build.build_case(), **build.build_studies()}
        required = {"apple", "microsoft", "amazon", "alphabet", "meta", "nvidia", "tesla",
                    "xiaomi", "pop-mart", "pdd", "mastercard"}
        self.assertEqual({path.parent.name for path in pages}, required)
        expected = ["business-model", "valuation-analysis", "margin-of-safety"]
        for path, page in pages.items():
            with self.subTest(company=path.parent.name):
                structure = ChapterStructure(page)
                self.assertEqual(structure.chapters, expected)
                self.assertEqual(structure.navigation, ["#" + key for key in expected])
                self.assertEqual(structure.methods, ["dcf", "epv", "sotp", "forward", "pe"])
                self.assertIn(len(structure.views), (3, 4))
                self.assertIn(len(structure.sliders), (3, 4))
                self.assertEqual(structure.numbers, structure.sliders)
                self.assertTrue({"sources", "pinned-conclusion"} <= structure.disclosures)
                self.assertIn("AI 提供证据与估值范围，买卖与仓位由投资者决定", page)
