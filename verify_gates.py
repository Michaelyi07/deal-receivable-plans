# -*- coding: utf-8 -*-
"""Per-acceptance-criterion verification gates (real PG16, focused pytest subsets)."""
from __future__ import annotations

import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PY = sys.executable
GATES = [
    ("AC1 4 fixture classes: counts + verbatim amounts", ["test_t1_new_deal_verbatim_amounts_and_plans",
                                                           "test_t5_renewal_previous_deal_id",
                                                           "test_t6_supplement_adjustment_only_when_stated"]),
    ("AC2 amount-absent node -> amount_pending + todo", ["test_t2_missing_amount_node_pending_and_todo"]),
    ("AC3 no ratio computation; percentage-only stays empty", ["test_t3_percentage_only_node_stays_empty_no_computation",
                                                               "test_t3b_no_ratio_computation_in_source"]),
    ("AC4 replay produces no duplicate deal/plan/todo", ["test_t7_idempotent_replay_no_duplicate"]),
    ("Extra acknowledged sum mismatch flagged not corrected", ["test_t4_acknowledged_sum_mismatch"]),
    ("Extra retry +1/+5/+30/+30 dead-letter + DOC-026 independence", ["test_t8_retry_backoff_dead_letter_and_independence"]),
    ("Extra success on second attempt", ["test_t8b_retry_success_on_second_attempt"]),
    ("Schema verbatim fields", ["test_t0_schema_verbatim_fields"]),
]


def main() -> None:
    ok_all = True
    for name, tests in GATES:
        nodeids = [f"tests/test_deal_receivable.py::{t}" for t in tests]
        r = subprocess.run([PY, "-m", "pytest", "-q", "--tb=short", *nodeids],
                           capture_output=True, text=True)
        lines = (r.stdout or "").strip().splitlines()
        summary = lines[-1] if lines else "(no output)"
        ok = r.returncode == 0
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {summary}")
    print("=" * 60)
    print("ALL GATES:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
