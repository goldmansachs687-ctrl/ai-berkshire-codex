"""Exercise local simulated ledger integrity, accounting, and portfolio caps."""

from decimal import Decimal, ROUND_DOWN, ROUND_UP, localcontext
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from consensus_gap import evaluate_conviction_tier, validate_consensus_gap
from portfolio_ledger import (
    DISCLAIMER,
    GENESIS_HASH,
    _write_dashboard,
    encode_entry,
    projected_sector_limits,
    read_entries,
    render_dashboard_html,
    render_dashboard_markdown,
    seal_entry,
    summarize_portfolio,
    verify_entries,
)


def sample_mandate():
    return {
        "base_currency": "USD",
        "initial_nav": "10000",
        "benchmark": "SYNTHETIC_REFERENCE",
        "single_name_cap_pct": 18,
        "sector_caps_pct": {"online": 25, "brand": 20, "payments": 25, "ai": 25},
        "symbol_sectors": {"AAA": "online", "0700.HK": "online", "BBB": "brand", "CCC": "brand"},
    }


def entry(index=1, **changes):
    return {
        "entry_id": f"E{index}",
        "timestamp": f"2026-12-{index:02d}T16:00:00+08:00",
        "symbol": "AAA",
        "sector_group": "online",
        "action": "OPEN",
        "price": "20",
        "currency": "USD",
        "target_pct": 10,
        "conviction_tier": "L2",
        "thesis_ref": "berkshire-team/example/report.md",
        "rationale": "synthetic offline fixture",
        **changes,
    }


def chain(*records):
    sealed = []
    for record in records:
        sealed.append(seal_entry(record, sealed[-1]["entry_hash"] if sealed else GENESIS_HASH))
    return sealed


class ChainTests(unittest.TestCase):
    def test_empty_chain_is_genesis(self):
        self.assertEqual(verify_entries([], expected_head=GENESIS_HASH), GENESIS_HASH)

    def test_changed_tail_is_detected(self):
        records = chain(entry(), entry(2, action="ADD", target_pct=11))
        records[-1]["rationale"] = "changed after the entry was sealed"
        with self.assertRaisesRegex(ValueError, "entry_hash mismatch"):
            verify_entries(records)

    def test_reorder_or_deleted_interior_row_breaks_link(self):
        records = chain(entry(), entry(2, action="ADD", target_pct=11), entry(3, action="CLOSE", target_pct=0))
        for reordered in (records[::-1], [records[0], records[2]]):
            with self.subTest(reordered=reordered), self.assertRaisesRegex(ValueError, "broken prev_hash"):
                verify_entries(reordered)

    def test_head_anchor_detects_removed_tail_or_full_rehash(self):
        records = chain(entry(), entry(2, action="ADD", target_pct=11))
        for modified in (records[:-1], chain(entry(rationale="edited and resealed"), entry(2))):
            with self.subTest(modified=modified), self.assertRaisesRegex(ValueError, "expected_head"):
                verify_entries(modified, expected_head=records[-1]["entry_hash"])

    def test_canonical_serialization_keeps_unicode_and_numeric_types(self):
        records = chain(entry(price=Decimal("20.00000000000002"), rationale="研究\u2028作业"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text(encode_entry(records[0]), encoding="utf-8")
            loaded = read_entries(path)
            self.assertEqual(loaded, records)
            self.assertEqual(verify_entries(loaded), records[0]["entry_hash"])
            loaded[0]["price"] = str(loaded[0]["price"])
            with self.assertRaisesRegex(ValueError, "entry_hash mismatch"):
                encode_entry(loaded[0])

    def test_duplicate_json_keys_and_blank_records_rejected(self):
        for payload in ('{"entry_id":"a","entry_id":"b"}\n', "\n"):
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "ledger.jsonl"
                path.write_text(payload, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "row 1"):
                    read_entries(path)


class PortfolioAccountingTests(unittest.TestCase):
    def test_empty_portfolio_keeps_all_cash_and_four_sectors(self):
        result = summarize_portfolio(sample_mandate(), [])
        self.assertEqual(result["nav"], Decimal("10000"))
        self.assertEqual(result["cash_pct"], Decimal("100"))
        self.assertEqual(result["return_pct"], Decimal(0))
        self.assertEqual(result["positions"], {})
        self.assertEqual(len(result["sector_exposures_pct"]), 4)
        self.assertEqual(result["disclaimer"], DISCLAIMER)

    def test_cross_currency_nav_and_attribution_are_exact(self):
        records = chain(
            entry(),
            entry(2, symbol="0700.HK", price="200", currency="HKD", target_pct=15, fx_rate=Decimal("0.125")),
        )
        quotes = {"AAA": "24", "0700.HK": {"price": "210", "currency": "HKD"}}
        result = summarize_portfolio(sample_mandate(), records, quotes, {"HKD": "0.12"})
        self.assertEqual(result["cash"], Decimal("7500"))
        self.assertEqual(result["nav"], Decimal("10212"))
        self.assertEqual(result["pnl"], Decimal("212"))
        self.assertEqual(result["return_pct"], Decimal("2.12"))
        self.assertEqual(result["positions"]["0700.HK"]["quantity"], Decimal("60"))
        self.assertEqual(result["positions"]["0700.HK"]["market_value"], Decimal("1512"))
        self.assertEqual(result["historical_fx_fallback_symbols"], [])
        self.assertEqual(result["pnl_by_symbol"]["0700.HK"]["unrealized_pnl"], Decimal("12"))
        self.assertEqual(result["pnl_by_symbol"]["AAA"]["pnl"], Decimal("200"))
        self.assertEqual(result["pnl_by_sector"]["online"]["pnl"], Decimal("212"))
        with localcontext() as changed_context:
            changed_context.prec = 4
            self.assertEqual(summarize_portfolio(sample_mandate(), records, quotes, {"HKD": "0.12"}), result)

    def test_open_add_trim_close_and_average_cost_realized_pnl(self):
        records = chain(
            entry(price="10"),
            entry(2, action="ADD", price="10", target_pct=15),
            entry(3, action="TRIM", target_pct=10),
            entry(4, action="CLOSE", target_pct=0, conviction_tier="L0"),
        )
        part = summarize_portfolio(sample_mandate(), records[:-1])
        self.assertEqual(part["positions"]["AAA"]["cost_basis"], Decimal("575"))
        self.assertEqual(part["pnl_by_symbol"]["AAA"]["realized_pnl"], Decimal("925"))
        self.assertEqual(part["pnl_by_symbol"]["AAA"]["unrealized_pnl"], Decimal("575"))
        finished = summarize_portfolio(sample_mandate(), records)
        self.assertEqual(finished["nav"], Decimal("11500"))
        self.assertEqual(finished["pnl_by_symbol"]["AAA"]["realized_pnl"], Decimal("1500"))
        self.assertEqual(finished["pnl_by_sector"]["online"]["pnl"], Decimal("1500"))
        self.assertEqual(finished["positions"], {})

    def test_foreign_position_requires_explicit_fx_and_matching_quote_currency(self):
        foreign = entry(symbol="0700.HK", price="200", currency="HKD")
        with self.assertRaisesRegex(ValueError, "explicit FX rate required"):
            summarize_portfolio(sample_mandate(), chain(foreign))
        with self.assertRaisesRegex(ValueError, "quote currency mismatch"):
            summarize_portfolio(
                sample_mandate(), chain(foreign), {"0700.HK": {"price": "200", "currency": "USD"}}, {"HKD": "0.125"},
            )
        with self.assertRaisesRegex(ValueError, "explicit FX rate required"):
            summarize_portfolio(sample_mandate(), chain({**foreign, "fx_rate": "0.125"}), {"0700.HK": "210"})
        replay = summarize_portfolio(sample_mandate(), chain(foreign), fx_rates={"HKD": "0.125"})
        self.assertEqual(replay["marks"], "last_ledger_marks")
        self.assertEqual(replay["positions"]["0700.HK"]["quantity"], Decimal("40"))
        self.assertEqual(replay["historical_fx_fallback_symbols"], ["0700.HK"])
        for render in (render_dashboard_markdown, render_dashboard_html):
            self.assertIn("0700.HK 的部分记录缺当时汇率", render(replay))

    def test_equivalent_hk_symbols_match_but_duplicate_aliases_are_rejected(self):
        foreign = entry(symbol="00700.hk", price="200", currency="HKD", fx_rate="0.125")
        result = summarize_portfolio(
            sample_mandate(), chain(foreign), {"700.HK": "200"}, {"HKD": "0.12"},
        )
        self.assertEqual(set(result["positions"]), {"0700.HK"})
        self.assertEqual(result["positions"]["0700.HK"]["market_value"], Decimal("960"))
        with self.assertRaisesRegex(ValueError, "duplicate quote for 0700.HK"):
            summarize_portfolio(
                sample_mandate(), chain(foreign), {"0700.HK": "200", "00700.HK": "201"}, {"HKD": "0.12"},
            )
        mandate = sample_mandate()
        mandate["symbol_sectors"]["00700.HK"] = "online"
        with self.assertRaisesRegex(ValueError, "duplicate symbol_sectors"):
            summarize_portfolio(mandate, [])

    def test_duplicate_normalized_fx_currency_is_rejected_in_either_order(self):
        foreign = entry(symbol="0700.HK", price="200", currency="HKD", fx_rate="0.125")
        rates = [("HKD", "0.12"), (" HKD ", "0.24")]
        for order in (rates, rates[::-1]):
            with self.subTest(order=order), self.assertRaisesRegex(ValueError, "duplicate FX rate for HKD"):
                summarize_portfolio(sample_mandate(), chain(foreign), {"0700.HK": "200"}, dict(order))

    def test_recorded_marks_make_sector_sizing_replay_use_the_same_quotes(self):
        first = entry(symbol="BBB", sector_group="brand", target_pct=12)
        second = entry(2, symbol="CCC", sector_group="brand", target_pct=10)
        with self.assertRaisesRegex(ValueError, "exceed the brand sector cap"):
            summarize_portfolio(sample_mandate(), chain(first, second))

        latest = summarize_portfolio(sample_mandate(), chain(first), {"BBB": "10"})
        replay_rows = chain(first, {**second, "marks": {"BBB": {"price": "10", "currency": "USD"}}})
        replay = summarize_portfolio(sample_mandate(), replay_rows)
        self.assertEqual(replay["nav"], latest["nav"])
        self.assertEqual(replay["positions"]["BBB"], latest["positions"]["BBB"])
        self.assertEqual(replay["positions"]["CCC"]["market_value"], Decimal("940"))
        self.assertEqual(replay["breaches"]["sector"], [])

        replay_rows[1]["marks"]["BBB"]["price"] = "20"
        with self.assertRaisesRegex(ValueError, "entry_hash mismatch"):
            summarize_portfolio(sample_mandate(), replay_rows)

    def test_recorded_marks_require_exact_coverage_and_foreign_fx(self):
        first = entry(symbol="0700.HK", price="200", currency="HKD", fx_rate="0.125")
        second = entry(2, symbol="BBB", sector_group="brand", target_pct=6)
        foreign_mark = {"price": "210", "currency": "HKD", "fx_rate": "0.12"}
        for marks, expected_error in (
            ({}, "exactly the other open holdings"),
            ({"0700.HK": foreign_mark, "BBB": foreign_mark}, "exactly the other open holdings"),
            ({"0700.HK": foreign_mark, "00700.HK": foreign_mark}, "duplicate recorded mark"),
            ({"0700.HK": {"price": "210", "currency": "USD"}}, "mark currency mismatch"),
            ({"0700.HK": {"price": "210", "currency": "HKD"}}, "explicit FX rate required"),
        ):
            with self.subTest(marks=marks), self.assertRaisesRegex(ValueError, expected_error):
                summarize_portfolio(sample_mandate(), chain(first, {**second, "marks": marks}), fx_rates={"HKD": "0.12"})
        with_marks = chain(first, {**second, "marks": {"00700.HK": foreign_mark}})
        replay = summarize_portfolio(sample_mandate(), with_marks)
        self.assertEqual(replay["nav"], Decimal("10008"))
        self.assertEqual(replay["positions"]["0700.HK"]["fx_rate"], Decimal("0.12"))
        self.assertEqual(replay["positions"]["0700.HK"]["quantity"], Decimal("40"))
        self.assertEqual(replay["positions"]["BBB"]["market_value"], Decimal("600.48"))

    def test_latest_snapshot_cannot_be_partially_priced(self):
        with self.assertRaisesRegex(ValueError, "latest quote missing"):
            summarize_portfolio(sample_mandate(), chain(entry()), {"BBB": "1"})

    def test_dashboard_rounding_ignores_the_ambient_decimal_context(self):
        mandate = {**sample_mandate(), "initial_nav": "1000.005"}
        summary = summarize_portfolio(mandate, [])
        for render in (render_dashboard_markdown, render_dashboard_html):
            with localcontext() as context:
                context.rounding = ROUND_DOWN
                downward = render(summary)
            with localcontext() as context:
                context.rounding = ROUND_UP
                upward = render(summary)
            self.assertEqual(upward, downward)
            self.assertIn("1,000.00", upward)

    def test_dashboard_html_has_offline_csp_budget_and_grouped_currency(self):
        group = "china_online_consumer"
        mandate = {
            **sample_mandate(), "sector_caps_pct": {group: "25", "ai_infrastructure": "25"},
            "symbol_sectors": {"AAA": group},
        }
        summary = summarize_portfolio(mandate, chain(entry(sector_group=group)))
        html = render_dashboard_html(summary)
        self.assertIn("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'", html)
        self.assertIn("10,000.00 USD", html)
        self.assertIn("1,000.00 USD", html)
        self.assertIn("中国线上消费与商家投放", html)
        self.assertIn("AI 基础设施", html)
        self.assertIn('<progress class="dashboard-meter"', html)
        self.assertIn("tabular-nums", html)
        self.assertNotIn(group, html)

    def test_float_and_nonfinite_values_cannot_enter_calculation(self):
        with self.assertRaisesRegex(ValueError, "unsupported JSON value"):
            chain(entry(price=20.0))
        for bad_quote in (1.25, float("nan"), "Infinity", True):
            with self.subTest(bad_quote=bad_quote), self.assertRaises(ValueError):
                summarize_portfolio(sample_mandate(), chain(entry()), {"AAA": bad_quote})

    def test_timestamp_and_sizing_action_validation(self):
        for invalid in (
            entry(action="ADD"), entry(action="CLOSE", target_pct=0), entry(action="OPEN", target_pct=0),
            entry(target_pct="18.01"), entry(conviction_tier="L4"),
            entry(timestamp="2026-12-01T08:00:00"), entry(thesis_ref="/private/report.md"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                summarize_portfolio(sample_mandate(), chain(invalid))
        records = chain(entry(2), entry(1, action="ADD", target_pct=11))
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            summarize_portfolio(sample_mandate(), records)

    def test_symbol_must_stay_in_mandated_sector(self):
        with self.assertRaisesRegex(ValueError, "is not assigned"):
            summarize_portfolio(sample_mandate(), chain(entry(sector_group="ai")))

    def test_sector_limit_at_exact_boundary_and_crossing_is_detected(self):
        one = entry(symbol="BBB", sector_group="brand", target_pct=12)
        two = entry(2, symbol="CCC", sector_group="brand", target_pct=8)
        at_cap = summarize_portfolio(sample_mandate(), chain(one, two))
        self.assertEqual(at_cap["sector_exposures_pct"]["brand"], Decimal(20))
        self.assertEqual(at_cap["breaches"]["sector"], [])
        with self.assertRaisesRegex(ValueError, "exceed the brand sector cap"):
            summarize_portfolio(sample_mandate(), chain(one, {**two, "target_pct": "8.000001"}))

    def test_market_drift_can_be_reported_without_fabricating_a_transaction(self):
        records = chain(
            entry(symbol="BBB", sector_group="brand"),
            entry(2, symbol="CCC", sector_group="brand"),
        )
        result = summarize_portfolio(sample_mandate(), records, {"BBB": "40", "CCC": "20"})
        self.assertEqual(result["breaches"], {"single_name": ["BBB"], "sector": ["brand"]})
        self.assertEqual(result["entry_count"], 2)

    def test_cash_limit_blocks_unfunded_purchase(self):
        groups = {f"sector{i}": 25 for i in range(1, 7)}
        mandate = {**sample_mandate(), "sector_caps_pct": groups, "symbol_sectors": {}}
        records = chain(*(
            entry(i, symbol=f"S{i}", sector_group=f"sector{i}", target_pct=18) for i in range(1, 7)
        ))
        with self.assertRaisesRegex(ValueError, "more cash"):
            summarize_portfolio(mandate, records)


class ConvictionIntegrationTests(unittest.TestCase):
    def test_projected_sector_cap_prevents_l3(self):
        records = chain(entry(symbol="BBB", sector_group="brand", target_pct=12))
        result = summarize_portfolio(sample_mandate(), records)
        options = {
            "current_price": 10, "first_tier_price": 12, "second_tier_price": 10,
            "reward_risk_ratio": 5, "core_facts_verified": True, "cashflow_floor_verified": True,
            "confirmed_quarters": 1,
        }
        within = projected_sector_limits(result, "CCC", "8")
        above = projected_sector_limits(result, "CCC", "15")
        self.assertEqual(within, {
            "sector_exposure_pct": Decimal(20), "sector_cap_pct": Decimal(20), "portfolio_mandate": True,
        })
        self.assertEqual(result["conviction_inputs"]["brand"]["sector_exposure_pct"], Decimal(12))
        self.assertEqual(evaluate_conviction_tier(**options, **within)["tier"], "L3")
        self.assertEqual(evaluate_conviction_tier(**options, **above)["tier"], "L2")

    def test_schema_allows_twenty_percent_only_for_portfolio_mandate(self):
        snapshot = {
            "symbol": "SYNTH", "as_of_date": "2026-12-01", "currency": "USD",
            "consensus_source": None, "metrics": [],
            "conviction_ladder": {
                "tier": "L2", "target_range_pct": [6, 10], "upgrade_trigger": "先核同口径现金",
                "sector_cap_pct": 20,
            },
        }
        with self.assertRaisesRegex(ValueError, "sector_cap_pct"):
            validate_consensus_gap(snapshot)
        snapshot["conviction_ladder"]["portfolio_mandate"] = True
        result = validate_consensus_gap(snapshot)
        self.assertEqual(result["conviction_ladder"]["sector_cap_pct"], Decimal(20))


class CommandTests(unittest.TestCase):
    def _cli(self, command, directory, *options):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "portfolio_ledger.py"), command, "--portfolio-dir", str(directory),
             *options],
            text=True, capture_output=True, check=False,
        )

    def _record_files(self, rows=()):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        ledger = directory / "ledger.jsonl"
        ledger.write_text("".join(map(encode_entry, rows)), encoding="utf-8")
        self._json(directory, "mandate", sample_mandate())
        return directory, ledger

    def _json(self, directory, name, data):
        path = directory / f"{name}.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_cli_verify_summary_and_risk_dashboard_are_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "mandate.json").write_text(json.dumps(sample_mandate()), encoding="utf-8")
            records = chain(entry())
            (directory / "ledger.jsonl").write_text("".join(map(encode_entry, records)), encoding="utf-8")
            quotes = directory / "quotes.json"
            quotes.write_text('{"AAA":"24"}', encoding="utf-8")
            valuations = directory / "valuations.json"
            valuations.write_text('{"AAA":{"currency":"USD","bear":"10","base":"25","bull":"40"}}', encoding="utf-8")
            export = directory / "output"

            verification = self._cli("verify", directory, "--expected-head", records[-1]["entry_hash"])
            self.assertEqual(verification.returncode, 0, verification.stderr)
            self.assertTrue(json.loads(verification.stdout)["verified"])
            report = self._cli("summary", directory, "--quotes", str(quotes))
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertEqual(json.loads(report.stdout)["nav"], "10200")
            generated = self._cli(
                "dashboard", directory, "--quotes", str(quotes), "--valuations", str(valuations),
                "--output-dir", str(export), "--sandbox",
            )
            self.assertEqual(generated.returncode, 0, generated.stderr)
            for name in ("portfolio-dashboard.md", "portfolio-dashboard.html"):
                artifact = (export / name).read_text(encoding="utf-8")
                self.assertIn(DISCLAIMER, artifact)
                self.assertIn("Risk X-Ray", artifact)
                self.assertIn("AAA", artifact)
                self.assertIn("沙盒演练", artifact)
            self.assertEqual(read_entries(directory / "ledger.jsonl"), records)

    def test_dashboard_loads_simulator_universe_from_watchlist_export(self):
        directory, ledger = self._record_files(chain(entry()))
        original_ledger = ledger.read_bytes()
        watchlist = self._json(directory, "watchlist-screener", {"watchlist": [
            {
                "symbol": "AAA", "company": "现有持仓", "sector_group": "online",
                "quote": {"price": "20", "currency": "USD"},
                "valuation": {"bear": "10", "base": "25", "bull": "40", "first_tier": "20", "currency": "USD"},
            },
            {
                "symbol": "BBB", "company": "港币候选", "sector_group": "brand",
                "quote": {"price": "200", "currency": "HKD"},
                "valuation": {"bear": "100", "base": "250", "bull": "400", "first_tier": "200", "currency": "HKD"},
            },
        ]})
        rates = self._json(directory, "rates", {"HKD": "0.128"})
        result = self._cli("dashboard", directory, "--watchlist-data", watchlist, "--fx-rates", rates)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = (directory / "portfolio-dashboard.html").read_text(encoding="utf-8")
        payload = re.search(r'<script data-live-market type="application/json">(.*?)</script>', html)
        self.assertIsNotNone(payload)
        candidate = json.loads(payload.group(1))["candidates"]["BBB"]
        self.assertEqual(candidate["company"], "港币候选")
        self.assertEqual(candidate["fx_rate"], "0.128")
        self.assertIn("Risk X-Ray", html)
        self.assertEqual(ledger.read_bytes(), original_ledger)

    def test_cli_reports_invalid_chain_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "mandate.json").write_text(json.dumps(sample_mandate()), encoding="utf-8")
            records = chain(entry())
            records[-1]["target_pct"] = 14
            (directory / "ledger.jsonl").write_text(json.dumps(records[-1]) + "\n", encoding="utf-8")
            result = self._cli("verify", directory)
            self.assertEqual(result.returncode, 1)
            self.assertIn("entry_hash mismatch", result.stderr)
            self.assertFalse((directory / "portfolio-dashboard.md").exists())

    def test_record_seals_new_row_and_preserves_previous_bytes(self):
        first = seal_entry(entry())
        directory, ledger = self._record_files([first])
        # Externally formatted JSON without a trailing newline is still a valid prior entry.
        prior = json.dumps(first, ensure_ascii=False).encode("utf-8")
        ledger.write_bytes(prior)
        payload = self._json(directory, "entry", entry(2, action="ADD", target_pct=12, conviction_tier="L3"))
        result = self._cli("record", directory, "--entry", payload, "--expected-head", first["entry_hash"])
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        rows = read_entries(ledger)
        self.assertTrue(out["recorded"])
        self.assertEqual(rows[1]["prev_hash"], first["entry_hash"])
        self.assertEqual(verify_entries(rows), out["head_hash"])
        self.assertEqual(ledger.read_bytes(), prior + b"\n" + encode_entry(rows[1]).encode("utf-8"))
        self.assertEqual(out["disclaimer"], DISCLAIMER)

    def test_record_rejects_single_and_sector_caps_without_writing(self):
        rows = chain(entry(target_pct=3), entry(2, symbol="0700.HK", currency="HKD", fx_rate="0.128", target_pct=12))
        directory, ledger = self._record_files(rows)
        prior = ledger.read_bytes()
        for target, reason in ((19, "target_pct must be between 0 and 18"), (15, "exceed the online sector cap")):
            with self.subTest(target=target):
                payload = self._json(directory, "entry", entry(3, action="ADD", target_pct=target))
                result = self._cli("record", directory, "--entry", payload)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertIn(DISCLAIMER, result.stderr)
                self.assertEqual(ledger.read_bytes(), prior)

    def test_record_rejects_duplicate_presealed_stale_and_corrupt_rows(self):
        first = seal_entry(entry())
        directory, ledger = self._record_files([first])
        prior = ledger.read_bytes()
        for raw, expected, reason in (
            (entry(action="ADD", target_pct=12), first["entry_hash"], "duplicate entry_id"),
            (seal_entry(entry(2)), first["entry_hash"], "expects an unsigned entry"),
            (entry(2), GENESIS_HASH, "does not match expected_head"),
        ):
            with self.subTest(reason=reason):
                payload = self._json(directory, "entry", raw)
                result = self._cli("record", directory, "--entry", payload, "--expected-head", expected)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertEqual(ledger.read_bytes(), prior)
        corrupt = prior.replace(b"synthetic", b"tampered")
        ledger.write_bytes(corrupt)
        result = self._cli("record", directory, "--entry", payload)
        self.assertEqual(result.returncode, 1)
        self.assertIn("entry_hash mismatch", result.stderr)
        self.assertEqual(ledger.read_bytes(), corrupt)

    def test_record_conviction_uses_ledger_mandate_and_rejects_wrong_tier_or_size(self):
        first = seal_entry(entry(symbol="CCC", sector_group="brand", target_pct=5))
        directory, ledger = self._record_files([first])
        prior = ledger.read_bytes()
        evidence = {
            "currency": "USD", "first_tier_price": "25", "second_tier_price": "10",
            "reward_risk_ratio": 6, "core_facts_verified": True, "cashflow_floor_verified": True,
        }
        valid = self._json(directory, "conviction", evidence)
        for tier, target, argument, reason in (
            ("L2", 8, valid, "does not match evaluated tier L3"),
            ("L3", 11, valid, "within 12%–18%"),
            ("L3", 15, self._json(directory, "override", {**evidence, "sector_cap_pct": 80}), "unsupported conviction fields"),
            ("L3", 15, self._json(directory, "redline", {**evidence, "redline_triggered": True}), "does not match evaluated tier L0"),
        ):
            with self.subTest(tier=tier, target=target, argument=argument):
                draft = entry(2, symbol="BBB", sector_group="brand", target_pct=target, conviction_tier=tier)
                payload = self._json(directory, "entry", draft)
                result = self._cli("record", directory, "--entry", payload, "--conviction", argument)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertEqual(ledger.read_bytes(), prior)
        payload = self._json(directory, "entry", entry(
            2, symbol="BBB", sector_group="brand", target_pct=15, conviction_tier="L3",
        ))
        result = self._cli("record", directory, "--entry", payload, "--conviction", valid)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["sector_cap_pct"], "20")
        self.assertEqual(out["sector_exposure_after_pct"], "20")
        self.assertEqual(out["conviction"]["tier"], "L3")

    def test_record_conviction_does_not_block_a_zero_weight_close(self):
        directory, ledger = self._record_files(chain(entry()))
        payload = self._json(directory, "entry", entry(2, action="CLOSE", target_pct=0, conviction_tier="L0"))
        config = self._json(directory, "conviction", {
            "first_tier_price": 25, "second_tier_price": 10, "reward_risk_ratio": 4, "core_facts_verified": True,
        })
        result = self._cli("record", directory, "--entry", payload, "--conviction", config)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["conviction"]["close_override"])
        self.assertEqual(read_entries(ledger)[-1]["action"], "CLOSE")

    def test_record_freezes_other_holdings_from_the_same_what_if_quotes(self):
        prior_rows = chain(
            entry(target_pct=3),
            entry(2, symbol="0700.HK", currency="HKD", price=80, fx_rate="0.1", target_pct=12),
        )
        directory, ledger = self._record_files(prior_rows)
        prior = ledger.read_bytes()
        quotes = self._json(directory, "quotes", {"AAA": 20, "00700.HK": 50})
        rates = self._json(directory, "fx", {"HKD": "0.125"})
        configs = self._json(directory, "valuations", {
            "AAA": {"currency": "USD", "bear": 10, "base": 25, "bull": 40},
            "0700.HK": {"currency": "HKD", "bear": 30, "base": 75, "bull": 90},
        })
        proposal = self._json(directory, "proposal", {"symbol": "AAA", "target_pct": 15})
        result = self._cli(
            "what-if", directory, "--quotes", quotes, "--fx-rates", rates,
            "--proposal", proposal, "--valuations", configs,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        review = out["what_if"]
        self.assertTrue(review["allowed"])
        self.assertEqual(out["disclaimer"], DISCLAIMER)
        self.assertEqual(
            Decimal(review["sector_exposure_change_pct"]).quantize(Decimal("0.00000001")),
            Decimal("11.91912709"),
        )
        self.assertEqual(ledger.read_bytes(), prior)

        draft = self._json(directory, "entry", entry(3, action="ADD", target_pct=15, conviction_tier="L3"))
        result = self._cli("record", directory, "--entry", draft)
        self.assertEqual(result.returncode, 1)
        self.assertIn("exceed the online sector cap", result.stderr)
        self.assertEqual(ledger.read_bytes(), prior)
        result = self._cli("record", directory, "--entry", draft, "--quotes", quotes, "--fx-rates", rates)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["entry"]["marks"], {"0700.HK": {"currency": "HKD", "price": "50", "fx_rate": "0.125"}})
        self.assertEqual(out["sector_exposure_after_pct"], review["sector_exposure_after_pct"])

    def test_what_if_reports_block_without_writing(self):
        prior_rows = chain(
            entry(target_pct=3),
            entry(2, symbol="0700.HK", currency="HKD", price=80, fx_rate="0.1", target_pct=12),
        )
        directory, ledger = self._record_files(prior_rows)
        prior = ledger.read_bytes()
        configs = self._json(directory, "valuations", {
            "AAA": {"currency": "USD", "bear": 10, "base": 25, "bull": 40},
            "0700.HK": {"currency": "HKD", "bear": 30, "base": 75, "bull": 90},
        })
        proposal = self._json(directory, "proposal", {"symbol": "AAA", "target_pct": 15})
        result = self._cli("what-if", directory, "--what-if", proposal, "--valuations", configs)
        self.assertEqual(result.returncode, 0, result.stderr)
        preview = json.loads(result.stdout)["what_if"]
        self.assertFalse(preview["allowed"])
        self.assertEqual(preview["block_reasons"], ["sector_cap"])
        self.assertEqual(preview["sector_exposure_before_pct"], "15")
        self.assertEqual(preview["sector_exposure_after_pct"], "27")
        self.assertEqual(preview["sector_exposure_change_pct"], "12")
        self.assertEqual(ledger.read_bytes(), prior)

    def test_concurrent_records_with_the_same_expected_head_only_append_once(self):
        directory, ledger = self._record_files()
        inputs = [
            self._json(directory, "entry1", entry()),
            self._json(directory, "entry2", entry(2, symbol="BBB", sector_group="brand")),
        ]
        opt = [sys.executable, "-B", str(SCRIPTS / "portfolio_ledger.py"),
               "record", "--portfolio-dir", str(directory), "--expected-head", GENESIS_HASH]
        processes = [
            subprocess.Popen([*opt, "--entry", file], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for file in inputs
        ]
        results = [process.communicate(timeout=10) for process in processes]
        self.assertEqual(sorted(process.returncode for process in processes), [0, 1], results)
        self.assertTrue(any("does not match expected_head" in stderr for _, stderr in results), results)
        rows = read_entries(ledger)
        self.assertEqual(len(rows), 1)
        self.assertEqual(verify_entries(rows), rows[0]["entry_hash"])

    def test_dashboard_directory_conflict_preserves_previous_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            markdown = directory / "portfolio-dashboard.md"
            markdown.write_text("old markdown", encoding="utf-8")
            (directory / "portfolio-dashboard.html").mkdir()
            with self.assertRaisesRegex(OSError, "dashboard output"):
                _write_dashboard(directory, "new markdown", "new html")
            self.assertEqual(markdown.read_text(encoding="utf-8"), "old markdown")

    def test_dashboard_second_replace_failure_restores_prior_files(self):
        for old_markdown in (None, "old markdown"):
            with self.subTest(old_markdown=old_markdown), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                markdown = directory / "portfolio-dashboard.md"
                html = directory / "portfolio-dashboard.html"
                html.write_text("old html", encoding="utf-8")
                if old_markdown is not None:
                    markdown.write_text(old_markdown, encoding="utf-8")
                original_replace = Path.replace

                def reject_new_html(source, target):
                    if target == html:
                        raise OSError("simulated HTML replace failure")
                    return original_replace(source, target)

                with patch.object(Path, "replace", reject_new_html):
                    with self.assertRaisesRegex(OSError, "simulated HTML replace failure"):
                        _write_dashboard(directory, "new markdown", "new html")
                self.assertEqual(html.read_text(encoding="utf-8"), "old html")
                if old_markdown is None:
                    self.assertFalse(markdown.exists())
                else:
                    self.assertEqual(markdown.read_text(encoding="utf-8"), old_markdown)


if __name__ == "__main__":
    unittest.main()
