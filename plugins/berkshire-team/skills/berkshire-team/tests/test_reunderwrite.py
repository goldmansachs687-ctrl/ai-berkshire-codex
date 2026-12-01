"""Validate the quarter-to-decision path and the offline report entry point."""

from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from portfolio_ledger import DISCLAIMER, GENESIS_HASH, encode_entry, seal_entry, summarize_portfolio
from reunderwrite import evaluate_reunderwrite, render_note


def review(target="15"):
    return {
        "symbol": "AAA",
        "old_tier": "L1",
        "quote": {
            "price": "100", "currency": "USD",
            "as_of": "2026-12-01T09:30:00-05:00", "source": "本地报价快照",
        },
        "valuation": {"currency": "USD", "bear": "60", "base": "140", "bull": "320"},
        "evidence": {
            "period": "2026Q3",
            "redline_status": "clear", "reestimate_status": "clear",
            "core_facts_verified": True, "cashflow_floor_verified": True,
            "confirmed_quarters": 2, "required_confirmed_quarters": 2,
            "references": {
                "redline": "红线底稿与财报原文",
                "reestimate": "重估线底稿与财报原文",
                "core_facts": "本地核验底稿",
                "cashflow_floor": "现金流附注",
                "upgrade": "连续两个季度实绩",
            },
        },
        "proposed_target_pct": target,
        "sector": {"group": "same", "current_pct": "13", "current_position_pct": "3", "cap_pct": "25"},
        "sandbox": True,
    }


def book(weights):
    mandate = {
        "base_currency": "USD", "initial_nav": "1000", "benchmark": "SANDBOX",
        "single_name_cap_pct": "18", "sector_caps_pct": {"same": "25"},
        "symbol_sectors": {"AAA": "same", "BBB": "same"},
    }
    rows = []
    for index, (symbol, target) in enumerate(weights.items()):
        rows.append(seal_entry({
            "entry_id": str(index), "timestamp": "2026-12-01T09:30:00-05:00",
            "symbol": symbol, "sector_group": "same", "action": "OPEN", "price": "100",
            "currency": "USD", "target_pct": target, "conviction_tier": "L1",
            "thesis_ref": f"{symbol}/report.md", "rationale": "合成测试输入",
        }, rows[-1]["entry_hash"] if rows else GENESIS_HASH))
    return mandate, rows, summarize_portfolio(mandate, rows)


def held_review(target="15"):
    data = review(target)
    del data["sector"]
    return data


PEER = {"BBB": {"currency": "USD", "bear": "50", "base": "100", "bull": "200"}}


class ReunderwriteTests(unittest.TestCase):
    def test_exact_cap_allows_higher_tier(self):
        data = evaluate_reunderwrite(review())
        self.assertEqual(data["conclusion"], "触发加仓")
        self.assertEqual((data["old_tier"], data["new_tier"]), ("L1", "L3"))
        self.assertEqual(data["sector"]["projected_pct"], Decimal(25))
        self.assertEqual(data["reward_risk_ratio"], Decimal("5.5"))

    def test_reestimate_takes_precedence_over_upgrade(self):
        data = review()
        data["evidence"]["reestimate_status"] = "triggered"
        self.assertEqual(evaluate_reunderwrite(data)["conclusion"], "触发重估")

    def test_verified_redline_takes_precedence_and_stresses_exit(self):
        data = held_review()
        data["evidence"].update(redline_status="triggered", reestimate_status="triggered")
        result = evaluate_reunderwrite(data, portfolio=book({"AAA": "3", "BBB": "10"})[2], valuations=PEER)
        self.assertEqual((result["conclusion"], result["new_tier"]), ("证伪清仓", "L0"))
        self.assertEqual(result["proposed_target_pct"], Decimal(0))
        self.assertEqual(result["risk"]["what_if"]["before"]["bear"]["drawdown_pct"], Decimal("6.20"))
        self.assertEqual(result["risk"]["what_if"]["after"]["bear"]["drawdown_pct"], Decimal("5.00"))

    def test_unknown_or_short_signal_does_not_authorize_upgrade(self):
        for key, value in (
            ("redline_status", "unknown"), ("reestimate_status", "unknown"), ("confirmed_quarters", 1),
        ):
            with self.subTest(field=key):
                data = review()
                data["evidence"][key] = value
                result = evaluate_reunderwrite(data)
                self.assertEqual(result["conclusion"], "维持观察")
                if key == "redline_status":
                    self.assertEqual(result["new_tier"], "L0")
                    self.assertIn("证伪红线待核，暂按 L0", render_note(result))

    def test_current_position_and_tier_range_must_match_action(self):
        result = evaluate_reunderwrite(review("18.01"))
        self.assertEqual(result["conclusion"], "维持观察")
        self.assertIn("超过单票上限", result["proposal_reasons"])
        result = evaluate_reunderwrite(review("11"))
        self.assertIn("拟议比例与评估阶梯区间不匹配", result["proposal_reasons"])
        data = review("15")
        data["sector"]["current_position_pct"] = data["sector"]["current_pct"] = "15"
        self.assertEqual(evaluate_reunderwrite(data)["conclusion"], "维持观察")

    def test_position_snapshot_passes_limit_and_computes_stress_exactly(self):
        result = evaluate_reunderwrite(held_review(), portfolio=book({"AAA": "3", "BBB": "10"})[2], valuations=PEER)
        self.assertEqual(result["conclusion"], "触发加仓")
        preview = result["risk"]["what_if"]
        self.assertTrue(preview["allowed"])
        self.assertEqual(preview["after"]["bear"]["drawdown_pct"], Decimal("11.00"))
        self.assertEqual(preview["change"]["bear"]["drawdown_pct"], Decimal("4.80"))
        self.assertEqual(preview["after"]["first_tier"]["change_amount"], Decimal("-2.0"))
        text = render_note(result)
        self.assertIn("沙盒演练", text)
        self.assertIn("当前权重快照 3.00%", text)
        self.assertIn("11.00%", text)
        self.assertIn(DISCLAIMER, text)

    def test_sector_cap_blocks_with_hypothetical_impact(self):
        result = evaluate_reunderwrite(held_review(), portfolio=book({"AAA": "3", "BBB": "12"})[2], valuations=PEER)
        self.assertEqual((result["conclusion"], result["new_tier"]), ("维持观察", "L2"))
        self.assertFalse(result["risk"]["what_if"]["allowed"])
        self.assertIn("超过赛道上限", result["proposal_reasons"])
        self.assertEqual(result["sector"]["projected_pct"], Decimal(27))
        self.assertEqual(result["risk"]["what_if"]["after"]["bear"]["drawdown_pct"], Decimal("12"))

    def test_missing_peer_model_blocks_a_risk_dependent_upgrade(self):
        result = evaluate_reunderwrite(held_review(), portfolio=book({"AAA": "3", "BBB": "10"})[2])
        self.assertEqual(result["conclusion"], "维持观察")
        self.assertIsNone(result["risk"])
        self.assertIn("BBB", result["risk_gap"])

    def test_rejects_mismatched_marks_and_unverified_assertions(self):
        data = held_review()
        data["quote"]["price"] = "99"
        with self.assertRaisesRegex(ValueError, "mark must match"):
            evaluate_reunderwrite(data, portfolio=book({"AAA": "3"})[2])
        data = review()
        del data["evidence"]["references"]["redline"]
        with self.assertRaisesRegex(ValueError, "redline evidence reference"):
            evaluate_reunderwrite(data)
        data = review()
        data["evidence"]["confirmed_quarters"] = True
        with self.assertRaisesRegex(ValueError, "nonnegative integer"):
            evaluate_reunderwrite(data)

    def test_uses_unrounded_odds_at_upgrade_boundary(self):
        data = review()
        data["valuation"]["bull"] = "299.999"
        result = evaluate_reunderwrite(data)
        self.assertLess(result["reward_risk_ratio"], Decimal(5))
        self.assertEqual(result["new_tier"], "L2")
        self.assertEqual(result["conclusion"], "维持观察")

    def test_cli_writes_note_without_mutating_the_ledger(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mandate, rows, _ = book({"AAA": "3", "BBB": "10"})
            (root / "mandate.json").write_text(json.dumps(mandate), encoding="utf-8")
            ledger_file = root / "ledger.jsonl"
            original = "".join(encode_entry(row) for row in rows).encode("utf-8")
            ledger_file.write_bytes(original)
            note = root / "note.md"
            data = held_review()
            del data["valuation"]
            model = root / "model.json"
            model.write_text(json.dumps(review()["valuation"]), encoding="utf-8")
            data["valuation"] = {"valuation_file": model.name, "currency": "USD"}
            (root / "review.json").write_text(json.dumps(data), encoding="utf-8")
            (root / "valuations.json").write_text(json.dumps(PEER), encoding="utf-8")
            job = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "reunderwrite.py"),
                 "--input", str(root / "review.json"), "--output", str(note),
                 "--portfolio-dir", str(root), "--valuations", str(root / "valuations.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(job.returncode, 0, job.stderr)
            self.assertIn("触发加仓", note.read_text(encoding="utf-8"))
            self.assertEqual(original, ledger_file.read_bytes())


if __name__ == "__main__":
    unittest.main()
