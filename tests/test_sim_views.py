"""Synthetic retrieval checks. No task corpus, credentials or remote calls."""
from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from fennec_harness.llm_sim_optimizer import run_text_cls_rsi_stage
from fennec_harness.retrieval.dense_encoder import DeterministicFixtureEncoder
from fennec_harness.sim_views import STRATEGIES, local_encoder, select_view


def entry(i, diagnosis, domain="coding", model="other"):
    return {"problem_id": str(i), "diagnosis": diagnosis,
            "attempts": [{"domain": domain, "policy_version": model, "rationale": ""}]}


CASES = [
    ("payment card cash withdrawal declined", "ATM rejected debit transaction"),
    ("password reset fails", "password recovery failed"),
    ("JSON parse error", "malformed JSON syntax"),
    ("test suite skipped before completion", "finished work without running tests"),
    ("tool execution deadline exceeded", "command timed out"),
    ("near duplicate training examples", "repeated samples"),
    ("chemical formula punctuation stripped", "chemical formula loses symbols"),
    ("class imbalance in retrieved labels", "class imbalance"),
]


class ViewTests(TestCase):
    def setUp(self):
        self.enc = DeterministicFixtureEncoder(dimensions=32)
        self.rows = [entry(i, desc) for i, (desc, _) in enumerate(CASES)]

    def test_reference_untouched(self):
        view = select_view(self.rows, "", "full", 1, "", "", Mock())
        self.assertEqual(view, self.rows)
        view[0]["attempts"].clear()
        self.assertTrue(self.rows[0]["attempts"])

    def test_bm25_excludes_nonmatches_and_no_encoder(self):
        enc = Mock()
        result = select_view(self.rows, "json", "bm25", 3, "", "", enc)
        self.assertEqual(result, [self.rows[2]])
        self.assertFalse(enc.mock_calls)
        self.assertEqual(select_view(self.rows, "absent", "bm25", 4, "", ""), [])

    def test_bounds_and_repeatability(self):
        with self.assertRaises(ValueError):
            select_view(self.rows, "x", "invalid", 4, "", "")
        for strategy in STRATEGIES[1:]:
            args = ("json password error", strategy, 2, "", "", self.enc)
            first = select_view(self.rows, *args)
            self.assertEqual(first, select_view(self.rows, *args))
            self.assertEqual(len(first), 2)
            self.assertEqual(select_view([], *args), [])

    def test_scope_priority_and_diversity(self):
        records = [entry(1, "regression"), entry(2, "regression", model="B"),
                   entry(3, "regression", model="B")]
        def ids(strategy):
            return [r["problem_id"] for r in select_view(
                records, "regression", strategy, 2, "B", "coding", self.enc)]
        self.assertEqual(ids("hybrid"), ["1", "2"])
        self.assertEqual(ids("rerank")[0], "2")
        self.assertEqual(ids("hierarchical"), ["2", "1"])

    def test_encoder_failure_is_explicit(self):
        enc = Mock()
        enc.encode_documents.side_effect = RuntimeError("no local weights")
        with self.assertRaisesRegex(RuntimeError, "weights"):
            select_view(self.rows, "json", "dense", 1, "", "", enc)

    def test_stage_routes_only_evolve_evidence_and_preserves_legacy(self):
        policy = Mock(model_id="solver", verified_model_id=None)
        policy.evaluate_split.return_value = dict(
            accuracy_pct=0, per_example_scores={"sealed": 0}, total_cost_usd=0, per_dataset={},
        )
        parent = dict(accuracy_pct=0, results=[
            dict(dataset="json", true_label="parse", predicted_label="syntax", correct=False),
        ])
        proposer = Mock(model_id="optimizer", verified_model_id=None, last_cost_usd=0)
        proposer.propose.return_value = []
        sim = Mock()
        sim.load_all.return_value = self.rows
        sim.retrieve_for_optimizer.return_value = []
        with TemporaryDirectory() as folder:
            def run(cfg):
                return run_text_cls_rsi_stage(
                    Path(folder), "test", "coding", policy, proposer, Mock(), sim,
                    [], [], {}, "retrieved_sim", rounds=1, precomputed_evolve_r0=parent,
                    sim_retrieval_cfg=cfg,
                )
            with patch("fennec_harness.llm_sim_optimizer.select_view", wraps=select_view) as select:
                report = run({"strategy": "bm25", "k": 1})
                self.assertEqual(select.call_args.args[1], "json parse syntax")
                self.assertEqual(proposer.propose.call_args.kwargs["sim_view"], [self.rows[2]])
                self.assertEqual(report["round_logs"][0]["sim_problem_ids"], ["2"])
                run({"enabled": True})
                self.assertEqual(select.call_count, 1)
                sim.retrieve_for_optimizer.assert_called_once()

    def test_real_local_smoke(self):
        """Illustrative synthetic recall counts only. Full has no ranked top-one result."""
        encoder = local_encoder()
        ok, reason = encoder.is_available()
        if not ok:
            self.skipTest(reason)
        self.addCleanup(encoder.unload)
        for strategy in STRATEGIES:
            hits = first = count = 0
            for i, (_, query) in enumerate(CASES):
                result = select_view(self.rows, query, strategy, 2, "solver", "coding", encoder)
                count += len(result)
                hits += self.rows[i] in result
                first += self.rows[i] in result[:1]
            print(strategy, "first", first if strategy != "full" else "n/a",
                  "included", hits, "records", count, "queries", len(CASES))
            if strategy in ("dense", "hybrid", "rerank", "hierarchical"):
                self.assertEqual(count, 2 * len(CASES))
