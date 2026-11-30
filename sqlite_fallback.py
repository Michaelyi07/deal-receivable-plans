"""Self-contained SQLite fallback for offline reproducibility.

The authoritative verification environment is PostgreSQL 16 (the task brief fixes
PG16; the platform standard requires the named environment to be exercised). This
fallback is an ADDITIONAL offline path: it reuses the production rule predicate
(is_percentage_only from src/planner) and applies the same verbatim-fen and
idempotency rules on an in-memory SQLite database using only the standard library.

SQLite is intentionally NOT used to replace the PG suite: the real ON CONFLICT DO
NOTHING index, UUID/JSONB column types and the Alembic migration are exercised
only in tests/test_deal_receivable.py on PostgreSQL 16.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date

from src.planner import is_percentage_only  # production predicate, reused verbatim


class SQLiteDealStore:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE deal_record (
                id TEXT PRIMARY KEY, contract_no TEXT, member_enterprise TEXT,
                amount_incl_tax_fen INTEGER, amount_excl_tax_fen INTEGER,
                tax_rate_bps INTEGER, signing_date TEXT, service_term TEXT,
                source_contract_id TEXT, source_snapshot_id TEXT,
                deal_kind TEXT, previous_deal_id TEXT,
                sum_mismatch_acknowledged INTEGER, idempotency_key TEXT UNIQUE);
            CREATE TABLE receivable_plan (
                id TEXT PRIMARY KEY, deal_id TEXT, seq INTEGER, name TEXT,
                amount_fen INTEGER, due_date TEXT, trigger_text TEXT, status TEXT,
                UNIQUE(deal_id, seq));
            CREATE TABLE finance_todo (
                id TEXT PRIMARY KEY, plan_id TEXT, reason TEXT, status TEXT);
            CREATE TABLE idempotency_claim (
                id TEXT PRIMARY KEY, contract_id TEXT, snapshot_id TEXT,
                deal_id TEXT, UNIQUE(contract_id, snapshot_id));
            """
        )
        self.conn.commit()

    def consume(self, event: dict) -> dict:
        """Verbatim-fen deal + plans + todos, idempotent on (contract_id, snapshot_id)."""
        contract_id = event["contract_id"]
        snapshot_id = event["snapshot_id"]
        snap = event["snapshot"]
        kind = event.get("contract_kind", "new")

        claim = self.conn.execute(
            "INSERT OR IGNORE INTO idempotency_claim (id,contract_id,snapshot_id,deal_id) VALUES (?,?,?,?)",
            (str(uuid.uuid4()), contract_id, snapshot_id, ""),
        )
        if claim.rowcount == 0:  # unique constraint fired -> duplicate
            existing = self.conn.execute(
                "SELECT deal_id FROM idempotency_claim WHERE contract_id=? AND snapshot_id=?",
                (contract_id, snapshot_id),
            ).fetchone()
            return {"duplicate": True, "deal_id": existing["deal_id"], "plan_count": 0, "todos_created": 0}

        deal_id = str(uuid.uuid4())
        # amount fields: verbatim integer copy, never computed
        incl = snap.get("amount_incl_tax_fen")
        excl = snap.get("amount_excl_tax_fen")
        self.conn.execute(
            "INSERT INTO deal_record (id,contract_no,member_enterprise,amount_incl_tax_fen,"
            "amount_excl_tax_fen,tax_rate_bps,signing_date,service_term,source_contract_id,"
            "source_snapshot_id,deal_kind,previous_deal_id,sum_mismatch_acknowledged,idempotency_key) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (deal_id, snap["contract_no"], snap["member_enterprise"],
             int(incl) if incl is not None else None, int(excl) if excl is not None else None,
             int(snap["tax_rate_bps"]) if snap.get("tax_rate_bps") is not None else None,
             snap.get("signing_date"), snap.get("service_term"), contract_id, snapshot_id,
             kind, event.get("previous_deal_id"),
             1 if snap.get("sum_mismatch_acknowledged") else 0, f"{contract_id}|{snapshot_id}|primary"),
        )
        self.conn.execute(
            "UPDATE idempotency_claim SET deal_id=? WHERE contract_id=? AND snapshot_id=?",
            (deal_id, contract_id, snapshot_id),
        )

        todos = 0
        nodes = snap.get("payment_nodes", [])
        for node in nodes:
            stated = node.get("amount_fen")
            due = node.get("due_date")
            is_pending = stated is None
            self.conn.execute(
                "INSERT INTO receivable_plan (id,deal_id,seq,name,amount_fen,due_date,trigger_text,status) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), deal_id, node["seq"], node["name"],
                 int(stated) if stated is not None else None, due, node.get("trigger_text"),
                 "amount_pending" if is_pending else "planned"),
            )
            if is_pending:
                reason = (
                    f"payment node {node['seq']} amount is stated only as a ratio; no fen amount inferred"
                    if is_percentage_only(node)  # production predicate reused
                    else f"payment node {node['seq']} amount absent; no inference performed"
                )
                self.conn.execute(
                    "INSERT INTO finance_todo (id,plan_id,reason,status) VALUES (?,?,?,?)",
                    (str(uuid.uuid4()), str(uuid.uuid4()), reason, "open"),
                )
                todos += 1

        adjustment_id = None
        skipped = False
        if kind == "supplement":
            changed = snap.get("adjustment_amount_fen")
            if changed is None:
                skipped = True
            else:
                adjustment_id = str(uuid.uuid4())
                self.conn.execute(
                    "INSERT INTO deal_record (id,contract_no,member_enterprise,amount_incl_tax_fen,"
                    "amount_excl_tax_fen,tax_rate_bps,deal_kind,previous_deal_id,idempotency_key) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (adjustment_id, snap["contract_no"], snap["member_enterprise"],
                     int(changed), None, None, "adjustment", deal_id, f"{contract_id}|{snapshot_id}|adjustment"),
                )
        self.conn.commit()
        return {"duplicate": False, "deal_id": deal_id, "plan_count": len(nodes),
                "todos_created": todos, "adjustment_deal_id": adjustment_id, "skipped": skipped}

    def count(self, table: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
