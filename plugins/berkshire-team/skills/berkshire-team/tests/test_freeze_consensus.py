"""Offline tests for freezing and merging synthetic US consensus snapshots."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from consensus_gap import load_consensus_gap, render_consensus_gap
import us_earnings


AS_OF = "2026-11-30"
HORIZONS = ("0q", "+1q", "0y", "+1y")


def dataset(name, values):
    return {
        "name": name, "status": "FETCHED", "truncated": False, "exported_rows": len(values),
        "row_labels": list(values), "provider_method": f"yfinance.Ticker.{name}",
        "rows": [{"avg": average, "numberOfAnalysts": 8} for average in values.values()],
    }


def provider_result():
    return {
        "status": "FETCHED",
        "security": {"symbol": "AAPL", "exchange": "NMS", "quoteType": "EQUITY", "financialCurrency": "USD"},
        "datasets": [
            dataset("revenue_estimate", dict(zip(HORIZONS, ("1200.10", 2100, "8800", "9100")))),
            dataset("earnings_estimate", dict(zip(HORIZONS, ("1.25", "1.35", 3.5, "4.0")))),
        ],
        "sources": [{"source": "https://finance.yahoo.com/quote/AAPL/analysis/",
                     "locator": "revenue_estimate, earnings_estimate", "origin_group": "yahoo-finance:AAPL"}],
    }


def read_snapshot(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_snapshot(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def metric(data, period, name, as_of=AS_OF):
    return next(row for row in data["metrics"]
                if (row["period"], row["metric_name"], row.get("snapshot_as_of")) == (period, name, as_of))


def freeze(path, result, *, today=AS_OF, as_of=None, symbol="AAPL"):
    argv = ["us_earnings.py", "freeze-consensus", "--symbol", symbol, "--output", str(path)]
    if as_of is not None:
        argv.extend(("--as-of", as_of))
    clock = datetime.fromisoformat(today + "T10:30:00+00:00").astimezone(timezone.utc)
    stdout = StringIO()
    with (patch.object(sys, "argv", argv),
          patch.object(us_earnings, "local_today", return_value=today),
          patch.object(us_earnings, "datetime", wraps=datetime) as datetime_mock,
          patch.object(us_earnings, "runtime_config", return_value=(sys.executable, {})),
          patch.object(us_earnings, "query_worker", return_value=deepcopy(result)) as query,
          redirect_stdout(stdout)):
        datetime_mock.now.return_value = clock
        code = us_earnings.main()
    return code, stdout.getvalue(), query.call_count


class FreezeConsensusTests(unittest.TestCase):
    def test_creates_new_snapshot_with_eight_traceable_rows(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "new-run" / "consensus_gap.json"
            code, status, calls = freeze(path, provider_result(), symbol="aapl", as_of=AS_OF)
            self.assertEqual(code, 0, status)
            self.assertEqual(calls, 1)
            saved = read_snapshot(path)
            self.assertEqual((saved["symbol"], saved["as_of_date"], saved["currency"]), ("AAPL", AS_OF, "USD"))
            self.assertEqual(len(saved["metrics"]), 8)
            for name, unit in (("营收", "units"), ("EPS", "per share")):
                rows = [row for row in saved["metrics"] if row["metric_name"] == name]
                self.assertEqual([row["period"] for row in rows], list(HORIZONS))
                for row in rows:
                    self.assertEqual(row["snapshot_as_of"], AS_OF)
                    self.assertEqual(row["unit"], unit)
                    self.assertIsNone(row["our_base"])
                    self.assertIsNone(row["implied_by_price"])
                    provenance = json.dumps(row["consensus_source"], ensure_ascii=False)
                    self.assertIn("finance.yahoo.com/quote/AAPL/analysis/", provenance)
                    self.assertIn(AS_OF + "T10:30:00", provenance)
            self.assertEqual(metric(saved, "0q", "营收")["consensus"], "1200.10")
            self.assertEqual(Decimal(metric(saved, "+1y", "EPS")["consensus"]), Decimal("4.0"))
            chart = render_consensus_gap(load_consensus_gap(path.parent))
            self.assertIn("EPS", chart)
            self.assertIn("1200.10", chart)

    def test_same_day_refresh_preserves_manual_fields_and_is_idempotent(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            result = provider_result()
            self.assertEqual(freeze(path, result)[0], 0)
            snapshot = read_snapshot(path)
            row = metric(snapshot, "0q", "EPS")
            row.update(our_base=2.875, implied_by_price="3.125", gap_summary="保留手写假设", reviewer_note="研究员批注")
            manual = {"period": "FY2027", "metric_name": "EPS", "consensus": None, "our_base": "8.0",
                      "implied_by_price": None, "gap_summary": "单独保留已核实的绝对财期"}
            snapshot["metrics"].append(manual)
            snapshot["research_note"] = "保留研究记录"
            write_snapshot(path, snapshot)
            result["datasets"][1]["rows"][0].update(avg="1.45", numberOfAnalysts=12)

            code, status, _ = freeze(path, result)
            self.assertEqual(code, 0, status)
            updated_bytes = path.read_bytes()
            updated = read_snapshot(path)
            refreshed = metric(updated, "0q", "EPS")
            self.assertEqual(len(updated["metrics"]), 9)
            self.assertEqual(Decimal(refreshed["consensus"]), Decimal("1.45"))
            for field in ("our_base", "implied_by_price", "gap_summary", "reviewer_note"):
                self.assertEqual(refreshed[field], row[field])
            self.assertIn(manual, updated["metrics"])
            self.assertEqual(updated["research_note"], snapshot["research_note"])
            self.assertEqual(freeze(path, result)[0], 0)
            self.assertEqual(path.read_bytes(), updated_bytes)

    def test_next_day_rolling_labels_are_distinct_snapshots(self):
        previous_day = "2026-11-29"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            result = provider_result()
            self.assertEqual(freeze(path, result, today=previous_day)[0], 0)
            previous = read_snapshot(path)
            prior_row = metric(previous, "0q", "EPS", previous_day)
            prior_row.update(our_base="2.5", gap_summary="上一个快照的口径与假设")
            prior_row.pop("snapshot_as_of")  # Existing provider-style rows may predate row-level dates.
            write_snapshot(path, previous)
            result["datasets"][1]["rows"][0]["avg"] = "1.9"

            code, status, _ = freeze(path, result)
            self.assertEqual(code, 0, status)
            saved = read_snapshot(path)
            self.assertEqual(saved["as_of_date"], AS_OF)
            self.assertEqual(len(saved["metrics"]), 16)
            old = metric(saved, "0q", "EPS", previous_day)
            new = metric(saved, "0q", "EPS")
            self.assertEqual((Decimal(old["consensus"]), old["our_base"], old["gap_summary"]),
                             (Decimal("1.25"), "2.5", "上一个快照的口径与假设"))
            self.assertIn(previous_day, json.dumps(old["consensus_source"], ensure_ascii=False))
            self.assertEqual(Decimal(new["consensus"]), Decimal("1.9"))
            self.assertIsNone(new["our_base"])
            self.assertIsNone(new["implied_by_price"])
            chart = render_consensus_gap(load_consensus_gap(path.parent))
            self.assertIn(f"0q（{previous_day}）", chart)
            self.assertIn(f"0q（{AS_OF}）", chart)
            self.assertIn(previous_day + "T10:30:00", chart)

    def test_known_zero_is_preserved_and_missing_values_stay_empty(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            result = provider_result()
            rows = result["datasets"][1]["rows"]
            for row, average in zip(rows, (0, None, 0, "-1.125")):
                row["avg"] = average
            rows[2]["numberOfAnalysts"] = 0
            result["datasets"][0]["rows"][2]["avg"] = "NaN"
            code, status, _ = freeze(path, result)
            self.assertEqual(code, 0, status)
            saved = read_snapshot(path)
            estimates = {row["period"]: row["consensus"] for row in saved["metrics"] if row["metric_name"] == "EPS"}
            self.assertEqual(Decimal(estimates["0q"]), Decimal(0))
            self.assertIsNone(estimates.get("+1q"))
            self.assertIsNone(estimates.get("0y"))
            self.assertIsNone(metric(saved, "0y", "营收")["consensus"])
            self.assertEqual(Decimal(estimates["+1y"]), Decimal("-1.125"))

    def test_high_precision_and_zero_manual_values_survive_refresh(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            result = provider_result()
            self.assertEqual(freeze(path, result)[0], 0)
            saved = read_snapshot(path)
            row = metric(saved, "0q", "EPS")
            row.update(our_base=0, implied_by_price="FULL_PRECISION")
            precise = "0.12345678901234567890123456789"
            # Start with a JSON number to expose any precision loss during parsing.
            path.write_text(json.dumps(saved, ensure_ascii=False).replace('"FULL_PRECISION"', precise),
                            encoding="utf-8")
            self.assertEqual(freeze(path, result)[0], 0)
            final = metric(read_snapshot(path), "0q", "EPS")
            self.assertEqual(final["our_base"], 0)
            self.assertIsInstance(final["our_base"], int)
            self.assertEqual(Decimal(str(final["implied_by_price"])), Decimal(precise))

    def test_concurrent_partial_rows_merge_without_losing_valid_estimates(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            args = SimpleNamespace(as_of=AS_OF, symbol="AAPL", output=str(path))
            snapshots = [provider_result(), provider_result()]
            for index, result in enumerate(snapshots):
                result["accessed_at"] = AS_OF + "T10:30:00+00:00"
                for row in result["datasets"][index]["rows"]:
                    row["avg"] = None

            ready = Barrier(len(snapshots))

            def freeze_concurrently(result):
                ready.wait(timeout=5)
                return us_earnings._freeze_consensus(args, result)

            with (patch.object(us_earnings, "local_today", return_value=AS_OF),
                  ThreadPoolExecutor(max_workers=len(snapshots)) as pool):
                paths = list(pool.map(freeze_concurrently, snapshots))
            self.assertEqual(paths, [path.resolve()] * len(snapshots))
            saved = read_snapshot(path)
            self.assertEqual(len(saved["metrics"]), 8)
            self.assertTrue(all(row["consensus"] is not None for row in saved["metrics"]))

    def test_failed_provider_query_leaves_existing_snapshot_bytes_intact(self):
        failure = {"status": "INCOMPLETE", "error_code": "PROVIDER_DNS_UNAVAILABLE", "datasets": []}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "consensus_gap.json"
            self.assertEqual(freeze(existing, provider_result())[0], 0)
            initial = existing.read_bytes()
            for path in (existing, root / "new" / "consensus_gap.json"):
                with self.subTest(exists=path.exists()):
                    code, _, calls = freeze(path, failure)
                    self.assertEqual(code, 2)
                    self.assertEqual(calls, 1)
                    if path == existing:
                        self.assertEqual(path.read_bytes(), initial)
                    else:
                        self.assertFalse(path.exists())

    def test_conflicting_symbol_or_currency_does_not_overwrite_snapshot(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            self.assertEqual(freeze(path, provider_result())[0], 0)
            initial = path.read_bytes()
            for field, value in (("symbol", "MSFT"), ("financialCurrency", "EUR")):
                with self.subTest(field=field):
                    result = provider_result()
                    result["security"][field] = value
                    code, _, _ = freeze(path, result)
                    self.assertEqual(code, 2)
                    self.assertEqual(path.read_bytes(), initial)

    def test_historical_live_date_fails_before_querying(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "consensus_gap.json"
            code, status, calls = freeze(path, provider_result(), as_of="2026-11-29")
            self.assertEqual(code, 2, status)
            self.assertEqual(calls, 0)
            self.assertFalse(path.exists())

    def test_fetch_touches_only_the_two_required_estimate_endpoints(self):
        reads = []

        class Ticker:
            def get_info(self):
                return provider_result()["security"]

            @property
            def revenue_estimate(self):
                reads.append("revenue_estimate")
                return object()

            @property
            def earnings_estimate(self):
                reads.append("earnings_estimate")
                return object()

        def fake_export(name, frame, limit):
            return dataset(name, {"0q": 1})

        args = us_earnings.parser().parse_args(
            ["freeze-consensus", "--symbol", "AAPL", "--output", "consensus_gap.json"]
        )
        with patch.object(us_earnings, "export_frame", side_effect=fake_export):
            bundle = us_earnings.fetch(args, SimpleNamespace(Ticker=lambda _: Ticker()))
        requested = {"revenue_estimate", "earnings_estimate"}
        self.assertEqual(set(reads), requested)
        self.assertEqual(len(reads), len(requested))
        self.assertEqual({entry["name"] for entry in bundle["datasets"]}, requested)


if __name__ == "__main__":
    unittest.main()
