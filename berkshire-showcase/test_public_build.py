"""Check the public artifact boundary and the two offline UI variants."""

from copy import deepcopy
from decimal import Decimal
from unittest import TestCase, main
from unittest.mock import patch

import build


class PublicBuildTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = build.build()

    def test_build_has_both_calculators_and_is_repeatable(self):
        self.assertEqual(self.page, build.build())
        self.assertEqual(self.page.count('<script data-live-market type="application/json">'), 2)
        self.assertIn("仓位实时试算", self.page)
        self.assertIn("Live sizing simulator", self.page)
        self.assertIn('id="case-fixture"', self.page)
        self.assertEqual(self.page.count('data-risk-target="10"'), 1)
        self.assertEqual(self.page.count('data-risk-target="15"'), 1)

    def test_audit_rejects_resource_requests_broken_links_and_workspace_paths(self):
        for extra in (
            '<img src="https://example.org/asset.png">',
            '<script>fetch("https://example.org/data");</script>',
            '<a href="#typo">Dead link</a>',
            '<a href="https://example.org/private">External destination</a>',
            '<p>01 公司研报/model-portfolio/ledger.jsonl</p>',
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                build.audit_public(self.page.replace("</body>", extra + "</body>"))

    def test_public_fixture_rejects_real_symbol(self):
        fixture = deepcopy(build.public_fixture())
        fixture["market"]["candidates"]["PRIVATE"] = {}
        with patch.object(build.json, "loads", return_value=fixture), self.assertRaises(ValueError):
            build.public_fixture()

    def test_embedded_json_escapes_script_end_tags(self):
        self.assertNotIn("<", build.browser_json({"text": "</script><script>alert(1)</script>"}))

    def test_homepage_links_to_public_mastercard_case(self):
        self.assertIn('href="cases/mastercard/index.html"', self.page)

    def test_case_uses_the_published_replay_and_remains_offline(self):
        page = build.build_case()
        self.assertEqual(page, build.build_case())
        self.assertEqual(page.count('src="data:image/png;base64,'), 1)
        self.assertIn('href="../../index.html"', page)
        self.assertIn('id="case-scenario-tabs"', page)
        self.assertIn('id="audit-timeline"', page)
        self.assertNotIn("DEMO-FW", page)

    def test_case_preserves_both_original_one_at_a_time_results(self):
        root = build.SOURCE / build.CASE_OUTPUT.parent
        fixture = build.json.loads((root / "case.json").read_text(encoding="utf-8"))
        scenarios = {row["id"]: row for row in fixture["scenarios"]}
        base = Decimal(fixture["base_value"])
        self.assertEqual(set(scenarios), {"services", "rebates"})
        self.assertEqual(Decimal(scenarios["services"]["value"]) - base, Decimal("-7.82"))
        self.assertEqual(Decimal(scenarios["rebates"]["value"]) - base, Decimal("-2.61"))
        source_ids = set(fixture["sources"])
        for section in ("business", "evidence", "monitor"):
            self.assertTrue(all(row["source"] in source_ids for row in fixture[section]))
        self.assertTrue(all(set(row["sources"]) <= source_ids for row in scenarios.values()))
        self.assertEqual(fixture["audit"]["recomputations"], 438)

    def test_public_case_disallows_unapproved_source(self):
        fixture = build.json.loads((build.SOURCE / build.CASE_OUTPUT.parent / "case.json").read_text(encoding="utf-8"))
        fixture["sources"]["ma_10q"]["url"] = "https://example.org/unknown-report"
        with patch.object(build.json, "loads", return_value=fixture), self.assertRaises(ValueError):
            build.build_case()


if __name__ == "__main__":
    main()
