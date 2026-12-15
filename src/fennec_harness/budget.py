"""Atomic shared budget manager enforcing daily spend, per-run caps, tokens, calls, and zero-spend protection."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fennec_harness.control import utc_now_iso
from fennec_harness.storage import SQLiteStateStore


class BudgetExceededError(RuntimeError):
    """Raised when an operation cannot be bounded or would breach shared budget caps."""


def utc_day_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class BudgetManager:
    """Enforces shared time, call, token, cost, storage, and concurrency limits atomically."""

    def __init__(self, store: SQLiteStateStore, budgets_cfg: Dict[str, Any]) -> None:
        self.store = store
        self.cfg = budgets_cfg
        self.daily_cap_usd = float(budgets_cfg.get("new_spend_usd_per_utc_day", 0.0))
        self.max_run_fraction = float(budgets_cfg.get("max_fraction_of_daily_spend_per_run", 0.10))
        self.run_cap_usd = self.daily_cap_usd * self.max_run_fraction
        self.max_calls_per_run = int(budgets_cfg.get("max_calls_per_run", 250))
        self.max_input_tokens_per_run = int(budgets_cfg.get("max_input_tokens_per_run", 500000))
        self.max_output_tokens_per_run = int(budgets_cfg.get("max_output_tokens_per_run", 120000))

    def reserve_max(
        self,
        run_id: str,
        worker_id: str,
        metered: bool,
        max_cost_usd: Optional[float],
        max_calls: int = 1,
        max_input_tokens: int = 0,
        max_output_tokens: int = 0,
        reservation_id: Optional[str] = None,
    ) -> str:
        """Atomically reserve worst-case cost/calls/tokens before dispatch.

        Blocks metered work if cost cannot be bounded (`max_cost_usd is None`) or
        if `new_spend_usd_per_utc_day == 0` and `max_cost_usd > 0`.
        """
        if metered and max_cost_usd is None:
            raise BudgetExceededError("Blocked metered call: maximum cost cannot be bounded.")

        cost_to_reserve = 0.0 if not metered else float(max_cost_usd or 0.0)
        if metered and cost_to_reserve > 0.0 and self.daily_cap_usd <= 0.0:
            raise BudgetExceededError(
                f"Blocked metered call (max_cost_usd=${cost_to_reserve:.6f}): "
                "new_spend_usd_per_utc_day is 0.0 (zero incremental spend policy)."
            )

        res_id = reservation_id or f"res-{uuid.uuid4().hex[:16]}"
        day = utc_day_str()
        now_iso = utc_now_iso()

        with self.store.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Idempotent check to prevent double billing on crash recovery
                existing = conn.execute(
                    "SELECT reservation_id, status FROM budget_reservations WHERE reservation_id = ?",
                    (res_id,),
                ).fetchone()
                if existing:
                    conn.execute("COMMIT")
                    return res_id

                day_row = conn.execute(
                    """
                    SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd ELSE actual_usd END), 0.0) AS used_usd
                    FROM budget_reservations WHERE utc_day = ? AND status != 'cancelled'
                    """,
                    (day,),
                ).fetchone()
                used_day_usd = float(day_row["used_usd"])

                run_row = conn.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd ELSE actual_usd END), 0.0) AS run_usd,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_calls ELSE actual_calls END), 0) AS run_calls,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_input_tokens ELSE actual_input_tokens END), 0) AS run_in,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_output_tokens ELSE actual_output_tokens END), 0) AS run_out
                    FROM budget_reservations WHERE run_id = ? AND status != 'cancelled'
                    """,
                    (run_id,),
                ).fetchone()

                if cost_to_reserve > 0.0:
                    if used_day_usd + cost_to_reserve > self.daily_cap_usd + 1e-12:
                        raise BudgetExceededError(
                            f"Daily spend cap breached: used=${used_day_usd:.6f} + req=${cost_to_reserve:.6f} > cap=${self.daily_cap_usd:.6f}"
                        )
                    if float(run_row["run_usd"]) + cost_to_reserve > self.run_cap_usd + 1e-12:
                        raise BudgetExceededError(
                            f"Per-run spend cap breached: run_used=${run_row['run_usd']:.6f} + req=${cost_to_reserve:.6f} > run_cap=${self.run_cap_usd:.6f}"
                        )

                if int(run_row["run_calls"]) + max_calls > self.max_calls_per_run:
                    raise BudgetExceededError(
                        f"Per-run call cap breached: {run_row['run_calls']} + {max_calls} > {self.max_calls_per_run}"
                    )
                if int(run_row["run_in"]) + max_input_tokens > self.max_input_tokens_per_run:
                    raise BudgetExceededError(
                        f"Per-run input token cap breached: {run_row['run_in']} + {max_input_tokens} > {self.max_input_tokens_per_run}"
                    )
                if int(run_row["run_out"]) + max_output_tokens > self.max_output_tokens_per_run:
                    raise BudgetExceededError(
                        f"Per-run output token cap breached: {run_row['run_out']} + {max_output_tokens} > {self.max_output_tokens_per_run}"
                    )

                conn.execute(
                    """
                    INSERT INTO budget_reservations
                    (reservation_id, utc_day, run_id, worker_id, status,
                     reserved_usd, reserved_calls, reserved_input_tokens, reserved_output_tokens, created_utc)
                    VALUES (?, ?, ?, ?, 'reserved', ?, ?, ?, ?, ?)
                    """,
                    (res_id, day, run_id, worker_id, cost_to_reserve, max_calls, max_input_tokens, max_output_tokens, now_iso),
                )
                conn.execute("COMMIT")
                return res_id
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def reconcile(
        self,
        reservation_id: str,
        actual_usd: float,
        actual_calls: int,
        actual_input_tokens: int,
        actual_output_tokens: int,
    ) -> None:
        with self.store.connect() as conn:
            conn.execute(
                """
                UPDATE budget_reservations
                SET status = 'reconciled',
                    actual_usd = ?,
                    actual_calls = ?,
                    actual_input_tokens = ?,
                    actual_output_tokens = ?,
                    reconciled_utc = ?
                WHERE reservation_id = ?
                """,
                (actual_usd, actual_calls, actual_input_tokens, actual_output_tokens, utc_now_iso(), reservation_id),
            )

    def cancel_reservation(self, reservation_id: str) -> None:
        with self.store.connect() as conn:
            conn.execute(
                "UPDATE budget_reservations SET status = 'cancelled', reconciled_utc = ? WHERE reservation_id = ?",
                (utc_now_iso(), reservation_id),
            )

    def remaining_summary(self, run_id: Optional[str] = None) -> Dict[str, Any]:
        day = utc_day_str()
        with self.store.connect() as conn:
            day_row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd ELSE actual_usd END), 0.0) AS day_usd,
                    COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_calls ELSE actual_calls END), 0) AS day_calls
                FROM budget_reservations WHERE utc_day = ? AND status != 'cancelled'
                """,
                (day,),
            ).fetchone()
            summary: Dict[str, Any] = {
                "utc_day": day,
                "daily_cap_usd": self.daily_cap_usd,
                "used_day_usd": round(float(day_row["day_usd"]), 6),
                "remaining_day_usd": round(max(0.0, self.daily_cap_usd - float(day_row["day_usd"])), 6),
                "day_calls": int(day_row["day_calls"]),
            }
            if run_id:
                run_row = conn.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd ELSE actual_usd END), 0.0) AS run_usd,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_calls ELSE actual_calls END), 0) AS run_calls,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_input_tokens ELSE actual_input_tokens END), 0) AS run_in,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_output_tokens ELSE actual_output_tokens END), 0) AS run_out
                    FROM budget_reservations WHERE run_id = ? AND status != 'cancelled'
                    """,
                    (run_id,),
                ).fetchone()
                summary["run_id"] = run_id
                summary["run_used_usd"] = round(float(run_row["run_usd"]), 6)
                summary["run_remaining_calls"] = max(0, self.max_calls_per_run - int(run_row["run_calls"]))
                summary["run_remaining_input_tokens"] = max(0, self.max_input_tokens_per_run - int(run_row["run_in"]))
                summary["run_remaining_output_tokens"] = max(0, self.max_output_tokens_per_run - int(run_row["run_out"]))
            return summary
