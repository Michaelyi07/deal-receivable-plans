"""Offline, self-contained reproducibility tests (SQLite fallback).

Reuse the production predicate (is_percentage_only) and apply the same verbatim
and idempotency rules. The PG16 suite remains the authoritative verification.
"""
from __future__ import annotations

import json
from pathlib import Path

from sqlite_fallback import SQLiteDealStore

FIX = json.loads(
    (Path(__file__).resolve().parent.parent / "tests" / "fixtures_snapshots.json").read_text(encoding="utf-8")
)


def test_sq1_new_deal_verbatim_and_plans():
    s = SQLiteDealStore()
    r = s.consume(FIX["new"])
    assert r["plan_count"] == 3 and r["todos_created"] == 0
    row = s.conn.execute("SELECT * FROM deal_record WHERE id=?", (r["deal_id"],)).fetchone()
    assert row["amount_incl_tax_fen"] == 1280000
    assert row["amount_excl_tax_fen"] == 1207547
    assert row["tax_rate_bps"] == 600
    plans = s.conn.execute("SELECT * FROM receivable_plan WHERE deal_id=? ORDER BY seq", (r["deal_id"],)).fetchall()
    assert [p["amount_fen"] for p in plans] == [384000, 512000, 384000]
    assert all(p["status"] == "planned" for p in plans)


def test_sq2_missing_and_percentage_only_nodes():
    s = SQLiteDealStore()
    r = s.consume(FIX["missing_amount"])
    assert r["todos_created"] == 2
    p3 = s.conn.execute("SELECT * FROM receivable_plan WHERE deal_id=? AND seq=3", (r["deal_id"],)).fetchone()
    assert p3["amount_fen"] is None and p3["status"] == "amount_pending"
    todo3 = s.conn.execute("SELECT * FROM finance_todo WHERE reason LIKE '%ratio%'").fetchone()
    assert todo3 is not None  # production predicate distinguished the ratio-stated node
    # every todo must point to a real receivable_plan row (regression guard)
    plan_ids = {row['id'] for row in s.conn.execute('SELECT id FROM receivable_plan').fetchall()}
    todos = s.conn.execute('SELECT plan_id FROM finance_todo').fetchall()
    assert len(todos) == 2 and all(t['plan_id'] in plan_ids for t in todos)


def test_sq3_renewal_supplement_mismatch():
    s = SQLiteDealStore()
    rn = s.consume(FIX["renewal"])
    row = s.conn.execute("SELECT * FROM deal_record WHERE id=?", (rn["deal_id"],)).fetchone()
    assert row["previous_deal_id"] == FIX["renewal"]["previous_deal_id"]
    su = s.consume(FIX["supplement_with_amount"])
    adj = s.conn.execute("SELECT * FROM deal_record WHERE id=?", (su["adjustment_deal_id"],)).fetchone()
    assert adj["amount_incl_tax_fen"] == 50000  # verbatim, no difference computation
    s2 = SQLiteDealStore()
    r2 = s2.consume(FIX["missing_amount"])
    d2 = s2.conn.execute("SELECT * FROM deal_record WHERE id=?", (r2["deal_id"],)).fetchone()
    assert d2["sum_mismatch_acknowledged"] == 1 and d2["amount_incl_tax_fen"] == 1280000


def test_sq4_replay_idempotent():
    s = SQLiteDealStore()
    first = s.consume(FIX["new"])
    for _ in range(2):
        again = s.consume(FIX["new"])
        assert again["duplicate"] is True
    assert s.count("deal_record") == 1 and s.count("receivable_plan") == 3
    assert s.count("idempotency_claim") == 1
