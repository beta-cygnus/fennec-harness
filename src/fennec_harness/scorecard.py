"""Static Markdown and HTML local scorecard publisher."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fennec_harness.control import utc_now_iso


def render_scorecard_markdown(
    evolution_report: Dict[str, Any],
    amdahl_report: Optional[Dict[str, Any]],
    sim_records: List[Dict[str, Any]],
    audit_log: List[Dict[str, Any]],
    checkpoint: Optional[Dict[str, Any]],
) -> str:
    seed_s = evolution_report["seed_summary"]
    fin_s = evolution_report["final_summary"]
    ov = evolution_report["overall_vs_seed_paired"]
    is_sim = evolution_report.get("is_functional_simulation", True)
    banner = (
        "> [!WARNING]\n"
        "> **FUNCTIONAL CHECK SIMULATION ONLY** — Executed with `offline_replay` provider under `new_spend_usd_per_utc_day: 0`. "
        "Do NOT interpret simulated scores as live LLM capability claims.\n"
        if is_sim
        else "> [!NOTE]\n> **LIVE MODEL EVALUATION** — Executed against real provider API.\n"
    )

    lines = [
        "# Fennec Harness Local Scorecard",
        "",
        f"- **Generated (UTC):** `{utc_now_iso()}`",
        f"- **Run ID:** `{evolution_report['run_id']}`",
        f"- **Evaluation Mode:** `{evolution_report['evaluation_mode']}`",
        f"- **Provider / Model:** `{evolution_report['provider']}` / `{evolution_report['model_id']}`",
        f"- **Config Hash:** `{evolution_report['config_hash'][:16]}`",
        f"- **Seed Harness Hash:** `{evolution_report['seed_harness_hash'][:16]}`",
        f"- **Experimental Head Hash:** `{evolution_report['final_harness_hash'][:16]}`",
        f"- **Scheduler Status:** `{(checkpoint or {}).get('scheduler_status', 'prepared')}`",
        "",
        banner,
        "## 1. Baseline vs Final Experimental Candidate (Paired, Evolve Suite)",
        "",
        "| Metric | Seed Baseline | Final Experimental | Delta / Ratio |",
        "| --- | ---: | ---: | ---: |",
        f"| Verified Success Rate | {seed_s['verified_success_rate']:.4f} ({seed_s['passed_rollouts']}/{seed_s['total_rollouts']}) | {fin_s['verified_success_rate']:.4f} ({fin_s['passed_rollouts']}/{fin_s['total_rollouts']}) | {ov['overall']['mean_diff']:+.4f} (95% CI [{ov['overall']['ci95_low']:+.4f}, {ov['overall']['ci95_high']:+.4f}]) |",
        f"| First-Attempt Success Rate | {seed_s['first_attempt_success_rate']:.4f} | {fin_s['first_attempt_success_rate']:.4f} | {ov['tradeoffs']['first_attempt_delta']:+.4f} |",
        f"| Regressed Tasks | 0 | {len(ov['regressed_ids'])} | {ov['regressed_ids'] or 'None'} |",
        f"| p50 Wall Time (s) | {seed_s['p50_wall_seconds']:.4f} | {fin_s['p50_wall_seconds']:.4f} | {fin_s['p50_wall_seconds'] - seed_s['p50_wall_seconds']:+.4f}s |",
        f"| p95 Wall Time (s) | {seed_s['p95_wall_seconds']:.4f} | {fin_s['p95_wall_seconds']:.4f} | {ov['tradeoffs']['p95_latency_ratio']:.3f}x ({ov['tradeoffs']['p95_latency_delta_s']:+.4f}s) |",
        f"| Model Calls | {seed_s['model_calls']} | {fin_s['model_calls']} | {ov['tradeoffs']['calls_delta']:+d} |",
        f"| Tool Calls | {seed_s['tool_calls']} | {fin_s['tool_calls']} | {ov['tradeoffs']['tool_calls_delta']:+d} |",
        f"| Retries | {seed_s['retries']} | {fin_s['retries']} | {ov['tradeoffs']['retries_delta']:+d} |",
        f"| Input / Output Tokens | {seed_s['input_tokens']} / {seed_s['output_tokens']} | {fin_s['input_tokens']} / {fin_s['output_tokens']} | — |",
        f"| Total Spend (USD) | ${seed_s['total_cost_usd']:.6f} | ${fin_s['total_cost_usd']:.6f} | ${ov['tradeoffs']['cost_delta_usd']:+.6f} |",
        f"| Spend / Verified Success | {seed_s['spend_per_verified_success_usd'] if not seed_s['zero_successes'] else 'ZERO_SUCCESSES'} | {fin_s['spend_per_verified_success_usd'] if not fin_s['zero_successes'] else 'ZERO_SUCCESSES'} | — |",
        "",
        "## 2. Per-Family Breakdown (Clustered 95% Bootstrap CI)",
        "",
        "| Task Family | Seed Rate | Final Rate | Paired Diff | 95% CI |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for fam, ci in sorted(ov["per_family"].items()):
        sr = seed_s["per_family"].get(fam, {}).get("verified_success_rate", 0.0)
        fr = fin_s["per_family"].get(fam, {}).get("verified_success_rate", 0.0)
        lines.append(
            f"| `{fam}` | {sr:.4f} | {fr:.4f} | {ci['mean_diff']:+.4f} | [{ci['ci95_low']:+.4f}, {ci['ci95_high']:+.4f}] |"
        )

    lines.extend(["", "## 3. Round-by-Round Accept / Reject / Screen-Out Decisions", ""])
    for rd in evolution_report.get("rounds", []):
        lines.append(f"### Round {rd['round']} — Decision: `{rd['decision']}` (Post-round success: `{rd['post_round_success_rate']:.4f}`)")
        if rd["screened_out"]:
            for so in rd["screened_out"]:
                lines.append(f"- **Screened out (unscored):** `{so['manifest_id']}` — `{', '.join(so['reasons'])}`")
        lines.extend([
            "",
            "| Manifest | Root Cause | Gate | Verified Success | Diff (95% CI) | Fixed | Regressed | Calls / Retries |",
            "| --- | --- | --- | ---: | --- | --- | --- | --- |",
        ])
        for c in rd["candidates_evaluated"]:
            ci_str = f"{c['mean_diff']:+.4f} [{c['ci95'][0]:+.4f}, {c['ci95'][1]:+.4f}]"
            lines.append(
                f"| `{c['manifest_id']}` | {c['root_cause']} | `{c['gate_code']}` | {c['verified_success_rate']:.4f} | {ci_str} | {len(c['fixed_ids'])} | {len(c['regressed_ids'])} | {c['model_calls']} / {c['retries']} |"
            )
        lines.append("")

    if amdahl_report:
        lines.extend([
            "## 4. Amdahl's Law Worker Scaling & Bottleneck Profile",
            "",
            f"- **Recommended Batch Workers (5% rule):** `{amdahl_report['recommended_batch_workers_5pct_rule']}` (cap: `{amdahl_report['max_parallel_workers_cap']}`)",
            "",
            "| Workers (n) | Measured T(n) s | Ideal S(n) | Observed Speedup | Est. Overhead H(n) s | Throughput (rollouts/s) | Within 5% Best |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ])
        for row in amdahl_report["scaling_measurements"]:
            lines.append(
                f"| {row['workers']} | {row['measured_T_n_seconds']:.4f} | {row['ideal_speedup_S_n']:.3f}x | {row['observed_speedup']:.3f}x | {row['estimated_overhead_H_n_seconds']:.4f} | {row['throughput_rollouts_per_sec']:.3f} | {row['within_5pct_of_best']} |"
            )
        lines.append("")

    lines.extend([
        "## 5. Self-Improvement Memory (SIM) & Audit Summary",
        "",
        f"- **Active SIM Problem Records:** `{len(sim_records)}`",
        f"- **Separate Proposal Audit Log Entries:** `{len(audit_log)}`",
        "",
    ])
    for rec in sim_records:
        lines.append(f"- `{rec['problem_id']}` — **{rec['diagnosis']}** (`{len(rec.get('attempts', []))}` attempt(s))")

    lines.extend([
        "",
        "## 6. Replay / Reproduction Metadata",
        "",
        "```powershell",
        f"fennec-harness reproduce --run-id {evolution_report['run_id']}",
        "```",
    ])
    return "\n".join(lines) + "\n"


def render_scorecard_html(md_title: str, evolution_report: Dict[str, Any], amdahl_report: Optional[Dict[str, Any]]) -> str:
    seed_s = evolution_report["seed_summary"]
    fin_s = evolution_report["final_summary"]
    ov = evolution_report["overall_vs_seed_paired"]
    is_sim = evolution_report.get("is_functional_simulation", True)
    badge = "FUNCTIONAL CHECK SIMULATION ONLY" if is_sim else "LIVE MODEL EVALUATION"
    badge_bg = "#b45309" if is_sim else "#047857"

    fam_rows = ""
    for fam, ci in sorted(ov["per_family"].items()):
        sr = seed_s["per_family"].get(fam, {}).get("verified_success_rate", 0.0)
        fr = fin_s["per_family"].get(fam, {}).get("verified_success_rate", 0.0)
        fam_rows += (
            f"<tr><td><code>{html.escape(fam)}</code></td><td>{sr:.4f}</td><td>{fr:.4f}</td>"
            f"<td>{ci['mean_diff']:+.4f}</td><td>[{ci['ci95_low']:+.4f}, {ci['ci95_high']:+.4f}]</td></tr>"
        )

    amdahl_rows = ""
    if amdahl_report:
        for r in amdahl_report["scaling_measurements"]:
            amdahl_rows += (
                f"<tr><td>{r['workers']}</td><td>{r['measured_T_n_seconds']:.4f}s</td>"
                f"<td>{r['ideal_speedup_S_n']:.3f}x</td><td>{r['observed_speedup']:.3f}x</td>"
                f"<td>{r['estimated_overhead_H_n_seconds']:.4f}s</td><td>{r['within_5pct_of_best']}</td></tr>"
            )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(md_title)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: #0f172a; color: #e2e8f0; margin: 2rem auto; max-width: 1020px; padding: 0 1.25rem; line-height: 1.5; }}
  .badge {{ display: inline-block; padding: 0.25rem 0.7rem; border-radius: 999px; font-weight: 700; font-size: 0.8rem; background: {badge_bg}; color: #fff; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 1rem; margin: 1.25rem 0; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 1rem; }}
  .card .label {{ font-size: 0.8rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.04em; }}
  .card .val {{ font-size: 1.5rem; font-weight: 700; margin-top: 0.25rem; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1rem 0 2rem; background: #1e293b; border-radius: 8px; overflow: hidden; }}
  th, td {{ text-align: left; padding: 0.65rem 0.85rem; border-bottom: 1px solid #334155; font-size: 0.92rem; }}
  th {{ background: #0b1220; color: #93c5fd; }}
  code {{ background: #0b1220; padding: 0.1rem 0.35rem; border-radius: 4px; color: #f8fafc; }}
</style>
</head>
<body>
  <h1>Gemini 4 Neon | Harness Scorecard</h1>
  <span class="badge">{badge}</span>
  <p>Run <code>{html.escape(evolution_report['run_id'])}</code> &bull; Provider <code>{html.escape(evolution_report['provider'])}</code> &bull; Model <code>{html.escape(evolution_report['model_id'])}</code></p>
  <div class="cards">
    <div class="card"><div class="label">Seed Success</div><div class="val">{seed_s['verified_success_rate']*100:.1f}%</div></div>
    <div class="card"><div class="label">Final Experimental</div><div class="val">{fin_s['verified_success_rate']*100:.1f}%</div></div>
    <div class="card"><div class="label">Paired Gain (95% CI)</div><div class="val">{ov['overall']['mean_diff']*100:+.1f} pts</div><div>[{ov['overall']['ci95_low']*100:+.1f}, {ov['overall']['ci95_high']*100:+.1f}]</div></div>
    <div class="card"><div class="label">Total Spend</div><div class="val">${fin_s['total_cost_usd']:.4f}</div><div>Regressions: {len(ov['regressed_ids'])}</div></div>
  </div>
  <h2>Per-Family Paired Breakdown</h2>
  <table><thead><tr><th>Family</th><th>Seed</th><th>Final</th><th>Diff</th><th>95% Clustered CI</th></tr></thead><tbody>{fam_rows}</tbody></table>
  <h2>Amdahl Worker Scaling</h2>
  <table><thead><tr><th>Workers</th><th>Measured T(n)</th><th>Ideal S(n)</th><th>Observed</th><th>Overhead H(n)</th><th>Within 5% Best</th></tr></thead><tbody>{amdahl_rows}</tbody></table>
</body>
</html>
"""


def publish_scorecard(
    project_root: Path,
    evolution_report: Dict[str, Any],
    amdahl_report: Optional[Dict[str, Any]],
    sim_records: List[Dict[str, Any]],
    audit_log: List[Dict[str, Any]],
    checkpoint: Optional[Dict[str, Any]],
) -> Dict[str, str]:
    out_dir = project_root / "experiments" / "scorecards"
    out_dir.mkdir(parents=True, exist_ok=True)
    md_text = render_scorecard_markdown(evolution_report, amdahl_report, sim_records, audit_log, checkpoint)
    html_text = render_scorecard_html("Gemini 4 Neon | Harness Scorecard", evolution_report, amdahl_report)
    md_path = out_dir / "latest_scorecard.md"
    html_path = out_dir / "latest_scorecard.html"
    md_path.write_text(md_text, encoding="utf-8")
    html_path.write_text(html_text, encoding="utf-8")
    return {"markdown": str(md_path), "html": str(html_path)}
