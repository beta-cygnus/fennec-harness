"""Paired Azure smoke trial. Dry by default, synthetic inputs only, no automatic promotion."""
import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .budget import BudgetManager
from .config import load_effective_config
from .env_loader import load_dotenv_file
from .operator_controls import check_dispatch_guardrails, load_operator_policy
from .storage import SQLiteStateStore

MODELS = ("gpt-5.4-mini", "gpt-6.2-astra", "gpt-6.2-sol")
# Use the maximum Track A rates for reservations. The desktop environment
# deliberately omits the experiment runner's numpy and ONNX dependencies.
RATES = dict(zip(MODELS, ((.00085, .005), (.008, .04), (.010, .04))))
CASES = {
    "code": ("Predict Python output as a JSON array. a=[1,2]; b=[a]*2; b[0].append(3); "
             "print([len(b[1]),sum(a),len(set(map(id,b)))])", [3, 6, 1]),
    "structure": ("Rows (id,success,ms): (c,true,60),(a,false,10),(b,true,60),(d,true,40). "
                  "Return JSON object with keys ids (successful IDs by ascending ms, then ID) and "
                  "total (sum of successful ms).", {"ids": ["d", "b", "c"], "total": 160}),
    "selector": ("Choose a harness patch using evolve only. Maximize fixes, disallow regressions "
                 "and latency increase >20%. A: 9 fixes, 1 regression, +5%. B: 7 fixes, 0 regressions, "
                 "+21%. C: 5 fixes, 0 regressions, +10%. Return JSON object with key patch.",
                 {"patch": "C"}),
}
CAP, INPUT, OUTPUT = .25, 512, 384


def cost(model, inp, out):
    incoming, outgoing = RATES[model]
    return (incoming * inp + outgoing * out) / 1000


def payload(model, case):
    question = "Respond with only JSON. " + CASES[case][0]
    if len(question.encode()) + 64 > INPUT:
        raise ValueError("Prompt exceeds reserved input")
    return {"model": model, "messages": [{"role": "user", "content": question}],
            "max_completion_tokens": OUTPUT}


def post(body):
    # Exactly one attempt per reservation. Never forward the credential to a redirect.
    url = os.environ.get("AZURE_OPENAI_ENDPOINT", "").rstrip("/")
    if not re.fullmatch(r"https://[\w-]+\.openai\.azure\.com/openai/v1", url, re.ASCII):
        raise ValueError("Expected Azure OpenAI v1 endpoint")
    request = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "api-key": os.environ["AZURE_OPENAI_API_KEY"]})
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(request, timeout=25) as response:
        return json.load(response)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def trial(root: Path, *, live=False):
    upper = sum(cost(m, INPUT, OUTPUT) for m in MODELS) * len(CASES)
    if not 0 < upper <= CAP:
        raise ValueError("Trial exceeds cap")
    result = dict(live=live, models=MODELS, cases=list(CASES), max_estimated_usd=round(upper, 7),
                  cap_usd=CAP, billing="Configured rates, not an invoice. Uncertain calls charged at reserve.")
    if not live:
        return result
    load_dotenv_file(root / ".env")
    cfg, _, _ = load_effective_config(root)
    store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    budget = BudgetManager(store, cfg["budgets"])
    run = "paired-" + uuid.uuid4().hex
    rows = []
    result.update(run_id=run, rows=rows)
    failures = 0
    for case in CASES:
        for model in MODELS:
            body = payload(model, case)
            maximum = cost(model, INPUT, OUTPUT)
            controls = load_operator_policy(root)["controls"]
            ok, reasons = check_dispatch_guardrails(root, metered=True, estimated_cost_usd=maximum,
                                                    workers=1, uses_dense=False, live_approved=live)
            with store.connect() as db:
                hourly = db.execute("""SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd
                    ELSE actual_usd END),0) FROM budget_reservations WHERE status!='cancelled'
                    AND datetime(created_utc)>=datetime('now','-1 hour')""").fetchone()[0]
            if not ok or controls["dry_run_mode"] or hourly + maximum > controls["max_spend_usd_per_hour"]:
                result["blocked"] = reasons or ["dry run or hourly limit"]
                return result
            rid = budget.reserve_max(run, "azure-trial", True, maximum, 1, INPUT, OUTPUT)
            start = time.monotonic()
            row = dict(model=model, case=case, passed=False)
            inp, out, amount = INPUT, OUTPUT, maximum
            try:
                data = post(body)
                usage = data["usage"]
                a, b = int(usage["prompt_tokens"]), int(usage["completion_tokens"])
                if min(a, b) <= 0:
                    raise ValueError("Missing usage")
                inp, out, amount = a, b, cost(model, a, b)
                row.update(observed_model=data.get("model"), input_tokens=a, output_tokens=b)
                answer = data["choices"][0]
                row["finish"] = answer.get("finish_reason")
                try:
                    parsed = json.loads(answer["message"]["content"])
                    row["passed"] = json.dumps(parsed, sort_keys=True) == json.dumps(CASES[case][1], sort_keys=True)
                except (ValueError, TypeError):
                    row["invalid_json"] = True
                failures = 0
            except Exception as exc:
                row["error"] = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
                failures += 1
            finally:
                budget.reconcile(rid, amount, 1, inp, out)
                row.update(elapsed_s=round(time.monotonic()-start, 3), estimated_usd=round(amount, 8))
                rows.append(row)
                result["estimated_usd"] = round(sum(r["estimated_usd"] for r in rows), 8)
            if amount > maximum or failures >= controls["circuit_breaker_max_consecutive_failures"]:
                result["blocked"] = ["reservation overrun or consecutive failures"]
                return result
    result["passed_by_model"] = {m: sum(r["passed"] for r in rows if r["model"] == m) for m in MODELS}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Approve one capped Azure comparison")
    print(json.dumps(trial(Path(__file__).resolve().parents[2], live=parser.parse_args().live), indent=2))
