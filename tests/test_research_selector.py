"""Offline selection and accounting with simulated metering and isolated SQL ledger."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from fennec_harness.budget import BudgetManager, BudgetExceededError
from fennec_harness.llm_sim_optimizer import LLMProposer, run_text_cls_rsi_stage
from fennec_harness.protocols import ModelResponse, UsageMetrics
from fennec_harness.storage import SQLiteStateStore


class SelectorTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = SQLiteStateStore(self.root / "budget.db", project_root=self.root)
        self.budget = BudgetManager(self.store, {"new_spend_usd_per_utc_day": 25})
        self.provider = Mock(metered=True)
        self.provider.estimate_max_cost_usd.return_value = 0.05
        self.provider.generate.side_effect = self.generate
        self.sim = Mock()
        self.sim.load_all.return_value = [{"diagnosis": "previous"}]
        self.policy = Mock(model_id="solver", verified_model_id=None)
        self.policy.evaluate_split.side_effect = self.evaluate
        self.vote = "yes"
        self.gain = True

    def generate(self, req):
        system, msg = (item["content"] for item in req.messages)
        self.assertNotIn("sealed-case", msg)
        payload = json.loads(msg)
        self.assertEqual(payload["self_improvement_memory_view"], self.sim.load_all.return_value)
        if "eligible" in payload:
            self.assertEqual(len(payload["eligible"]), 1)
            choice = payload["eligible"][0]["manifest_id"] if self.vote == "yes" else self.vote
            text = "bad" if self.vote == "bad" else json.dumps({"selected_manifest_id": choice})
        else:
            self.assertNotIn("- retrieval_mode:", system)
            self.assertNotIn("- top_k:", system)
            text = json.dumps({"proposals": [
                {"harness_patch": {"answer_first_schema": True}},
                {"harness_patch": {"retrieval_mode": "first_k"}},
            ]})
        return ModelResponse("test", text, usage=UsageMetrics(calls=1, cost_usd=.02), is_simulated=True)

    def evaluate(self, examples, cfg, run_id, **kwargs):
        self.assertEqual(run_id, "study")
        eid = examples[0]["example_id"]
        score = int(self.gain and cfg.get("answer_first_schema", False))
        return dict(accuracy=score, accuracy_pct=100 * score, total_cost_usd=.01,
                    per_dataset={eid: score}, per_example_scores={eid: score}, results=[],
                    passed=score, total=1, p95_wall_seconds=.1)

    def stage(self, **opts):
        return run_text_cls_rsi_stage(
            self.root, "test", "classification", self.policy,
            LLMProposer(self.provider, "optimizer", self.budget), self.store, self.sim,
            [{"example_id": "evolve"}], [{"example_id": "sealed-case"}], {}, "full_sim",
            rounds=1, lock_retrieval_profile=True, allow_legacy_retrieval_mode=True,
            budget_run_id="study", **opts,
        )

    def test_selector_and_split_cost(self):
        out = self.stage(selector_mode="llm")
        self.assertEqual(out["total_stage_cost_usd"], .08)
        self.assertEqual(out["selector_cost_usd"], .02)
        self.assertEqual(out["proposer_cost_usd"], .02)
        self.assertEqual(self.budget.remaining_summary("study")["run_used_usd"], .04)
        self.assertEqual(out["final_harness_cfg"], {"answer_first_schema": True})
        self.sim.append_attempt.assert_called_once()

    def test_invalid_and_abstention_keep_parent_and_usage(self):
        for vote in ("bad", "unknown", None):
            self.vote = vote
            out = self.stage(selector_mode="llm")
            self.assertEqual(out["final_harness_cfg"], {})
            self.assertEqual(out["selector_cost_usd"], .02)
        self.assertEqual(self.budget.remaining_summary("study")["run_used_usd"], .12)
        self.sim.append_attempt.assert_not_called()

    def test_default_has_no_selector_spend(self):
        out = self.stage()
        self.assertEqual(self.provider.generate.call_count, 1)
        self.assertEqual(out["total_stage_cost_usd"], .06)
        self.assertEqual(out["selector_mode"], "deterministic")

    def test_budget_denial_precedes_selector(self):
        self.budget.max_calls_per_run = 1
        with self.assertRaises(BudgetExceededError):
            self.stage(selector_mode="llm")
        self.assertEqual(self.provider.generate.call_count, 1)

    def test_no_eligible_candidates(self):
        self.gain = False
        out = self.stage(selector_mode="llm")
        self.assertEqual(out["selector_cost_usd"], 0)
        self.assertEqual(self.provider.generate.call_count, 1)
        self.sim.append_attempt.assert_not_called()
