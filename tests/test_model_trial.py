"""Off-network checks for the paired Azure trial."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fennec_harness import model_trial as trial

ROOT = Path(__file__).resolve().parents[1]


class TrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        cfg = trial.load_effective_config(ROOT)
        policy = trial.load_operator_policy(ROOT)
        for name, value in (("load_effective_config", cfg), ("load_operator_policy", policy),
                            ("check_dispatch_guardrails", (True, [])), ("load_dotenv_file", [])):
            context = patch.object(trial, name, return_value=value)
            context.start()
            self.addCleanup(context.stop)

    def test_no_implicit_requests(self):
        with patch.object(trial, "post") as call:
            report = trial.trial(self.root)
            self.assertLessEqual(report["max_estimated_usd"], .25)
            self.assertFalse((self.root / "state").exists())
            call.assert_not_called()

    def test_guard(self):
        with patch.object(trial, "post") as call:
            trial.check_dispatch_guardrails.return_value = (False, ["paused"])
            self.assertEqual(trial.trial(self.root, live=True)["blocked"], ["paused"])
            call.assert_not_called()

    def test_measured_usage(self):
        def answer(payload):
            case = next(c for c in trial.CASES if trial.CASES[c][0] in payload["messages"][0]["content"])
            content = json.dumps(trial.CASES[case][1]) if case != "selector" else "bad answer"
            return {"model": "resolved-model", "usage": {"prompt_tokens": 120, "completion_tokens": 32},
                    "choices": [{"message": {"content": content}}]}
        with patch.object(trial, "post", side_effect=answer):
            report = trial.trial(self.root, live=True)
        self.assertEqual(report["passed_by_model"], dict.fromkeys(trial.MODELS, 2))
        self.assertEqual(len(report["rows"]), 9)
        self.assertAlmostEqual(report["estimated_usd"], 3*sum(trial.cost(m, 120, 32) for m in trial.MODELS))
        self.assertNotIn("bad answer", json.dumps(report))

    def test_timeout(self):
        with patch.object(trial, "post", side_effect=TimeoutError("sensitive data")):
            report = trial.trial(self.root, live=True)
        self.assertIn("blocked", report)
        self.assertNotIn("sensitive data", json.dumps(report))
        self.assertAlmostEqual(report["estimated_usd"], sum(trial.cost(m, trial.INPUT, trial.OUTPUT)
                                                           for m in trial.MODELS))


if __name__ == "__main__":
    unittest.main()
