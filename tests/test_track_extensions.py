"""Track A integration tests. Provider is replaced before dispatch. No external requests."""
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fennec_harness import run_track_a as track
from fennec_harness.desktop_bridge import FennecHarnessBridge
from fennec_harness.protocols import ModelResponse, UsageMetrics


@pytest.fixture
def repo(tmp_path):
    for name in ("control", "config", "benchmarks/public_text_cls"):
        shutil.copytree(ROOT / name, tmp_path / name)
    (tmp_path / "src/fennec_harness").mkdir(parents=True)
    shutil.copy2(ROOT / "src/fennec_harness/cli.py", tmp_path / "src/fennec_harness/cli.py")
    shutil.copy2(ROOT / "FENNEC.md", tmp_path / "FENNEC.md")
    return tmp_path


def test_profile_validation():
    assert track.study_seed(None, {})["top_k"] == 0
    for name in track.RETRIEVAL_PROFILES:
        seed = track.study_seed(name, {"top_k": 2})
        assert seed["top_k"] == 2 and seed["retrieval_mode"] != "none"
    for bad in ({"top_k": 999}, {"retrieval_mode": "none"}, {"model_id": "x"}, {"top_k": float("nan")}):
        with pytest.raises(ValueError):
            track.study_seed("lexical_optimized", bad)


def test_guarded_preview(repo):
    bridge = FennecHarnessBridge(repo)
    spec = dict(track="TextClsHarness", mode="live", retrieval_profile="lexical_optimized",
                source_policy_model="gpt-5.4-mini", llm_selector=True, cases_per_dataset=1,
                seed=455, reasoning_effort="medium", rounds=1, proposals=1, patch_overrides={"top_k": 2})
    preview = bridge.preview_experiment(spec)
    assert preview["valid"] and not preview["guardrails_passed"]
    assert preview["estimated_calls"] == 150
    fifth = bridge.preview_experiment({**spec, "sim_strategy":"hybrid"})
    assert fifth["estimated_calls"] == 173 and "--sim-strategy" in fifth["command"]
    assert not bridge.preview_experiment({**spec, "sim_strategy":"invalid"})["valid"]
    assert preview["effective_config"]["top_k"] == 2
    assert "--source-policy-model" in preview["command"]
    assert "--llm-selector" in preview["command"]
    assert "--live-approved" not in preview["command"]
    assert "455" in preview["command"] and "medium" in preview["command"]
    offline = bridge.preview_experiment({**spec, "mode": "offline", "provider": "offline_replay"})
    assert "benchmark" in offline["command"] and "fennec_harness.run_track_a" not in offline["command"]
    assert offline["estimated_cost_usd"] == 0 and not offline["metered"]
    assert not bridge.preview_experiment({**spec, "mode": "offline", "provider": "azure_openai"})["valid"]
    rows = [{"dataset": "d", "example_id": str(i)} for i in range(50)]
    assert track.sampled(rows, 5, 2) != track.sampled(rows, 5, 3)
    for bad in (dict(cases_per_dataset=0), dict(source_policy_model="gpt-6.2-astra"),
                dict(retrieval_profile="missing"), dict(patch_overrides={"top_k": 900})):
        assert not bridge.preview_experiment({**spec, **bad})["valid"]


def test_offline_studies(repo, monkeypatch):
    models = set()

    class Offline:
        metered = False

        def estimate_max_cost_usd(self, request):
            return 0.0

        def generate(self, request):
            models.add(request.model_id)
            return ModelResponse(request.model_id, '{"proposals":[],"label":"none"}',
                                 usage=UsageMetrics(calls=1), is_simulated=True)

    monkeypatch.setattr(track, "_make_provider", lambda model: (Offline(), track.MODEL_PRICING[model]))
    monkeypatch.setattr(track, "check_dispatch_guardrails", lambda *a, **kw: (True, []))
    monkeypatch.setattr(track, "load_operator_policy", lambda *a: {"controls": {}})
    argv = ["track", "--project-root", str(repo), "--retrieval-profile", "lexical_optimized",
            "--patch-json", '{"top_k":2}', "--workers", "1", "--cases-per-dataset", "1",
            "--rounds", "1", "--proposals", "1"]
    for extra in ([], ["--source-policy-model", "gpt-5.4-mini", "--llm-selector", "--sim-strategy", "bm25"]):
        monkeypatch.setattr(sys, "argv", argv + extra)
        assert track.main() == 0
    assert models == {"gpt-5.4-mini", "gpt-6.2-sol", "gpt-6.2-astra"}
    studies = [json.loads(p.read_text(encoding="utf8")) for p in (repo / "experiments/runs").glob("*_complete.json")]
    assert len(studies) == 2
    assert len(list((repo / "state/track_a_arms").glob("*.db"))) == 11
    for study in studies:
        hashes = study["split_hashes"]
        assert (hashes["source_evolve"] == hashes["target_evolve"]) == (study["transfer"] == "cross_model")
        assert study["initial_harness"]["top_k"] == 2
        assert len(study["target_arms"]) == 4 + int(bool(study["sim_strategy"]))
        if study["sim_strategy"]:
            assert "Retrieved_minus_Full_SIM" in study["paired_comparisons"]
        for stage in [study["source_rsi"], *study["target_arms"].values()]:
            assert stage["budget_run_id"] == study["study_id"]
    with sqlite3.connect(repo / "state/fennec_state.db") as db:
        assert {r[0] for r in db.execute("SELECT DISTINCT run_id FROM budget_reservations")} == {s["study_id"] for s in studies}
