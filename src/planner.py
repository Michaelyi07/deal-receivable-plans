"""Receivable-plan generation from snapshot payment nodes.

Verbatim rule: amount_fen is copied from the node only when the snapshot states
an integer fen amount. A missing amount (including a percentage-only node) is
written as status=amount_pending with amount_fen NULL and one finance todo.
This module never computes, scales, derives or infers any amount.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from deal_rules import is_percentage_only, todo_reason  # single source of truth

from .models import FinanceTodo, ReceivablePlan


def build_plan_rows(
    session: Session,
    *,
    deal_id,
    org_id,
    site_id,
    created_by,
    nodes: list[dict],
):
    """Create one ReceivablePlan per node; return (plans, todos_created)."""
    plans: list[ReceivablePlan] = []
    todos = 0
    for node in nodes:
        seq = int(node["seq"])
        stated = node.get("amount_fen", None)
        due = node.get("due_date", None)
        due_date = date.fromisoformat(due) if isinstance(due, str) and due else None
        if stated is None:
            # amount-absent OR percentage-only -> pending, never infer
            row = ReceivablePlan(
                id=None,
                org_id=org_id,
                site_id=site_id,
                created_by=created_by,
                deal_id=deal_id,
                seq=seq,
                name=node["name"],
                amount_fen=None,
                due_date=due_date,
                trigger_text=node.get("trigger_text", None),
                status="amount_pending",
            )
            session.add(row)
            session.flush()
            # every amount-absent node gets one todo; reason from shared rule
            reason = todo_reason(seq, node)
            session.add(FinanceTodo(
                id=None,
                org_id=org_id,
                site_id=site_id,
                created_by=created_by,
                plan_id=row.id,
                reason=reason,
                status="open",
            ))
            todos += 1
        else:
            # verbatim integer fen copy — no recomputation
            row = ReceivablePlan(
                id=None,
                org_id=org_id,
                site_id=site_id,
                created_by=created_by,
                deal_id=deal_id,
                seq=seq,
                name=node["name"],
                amount_fen=int(stated),
                due_date=due_date,
                trigger_text=node.get("trigger_text", None),
                status="planned",
            )
            session.add(row)
            session.flush()
        plans.append(row)
    return plans, todos
