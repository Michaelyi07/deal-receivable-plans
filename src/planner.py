"""Receivable-plan generation from snapshot payment nodes.

Verbatim rule: amount_fen is copied from the node only when the snapshot states
an integer fen amount. A missing amount (including a percentage-only node) is
written as status=amount_pending with amount_fen NULL and one finance todo.
This module never computes, scales, derives or infers any amount.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy.orm import Session

from .models import FinanceTodo, ReceivablePlan

_PERCENT_RE = re.compile(r"(?i)(percent|\b\d+\s*%|\b\d+\s*percent\b)")


def is_percentage_only(node: dict) -> bool:
    """A node whose amount is absent but which states a ratio in text.

    The snapshot expresses the term as a ratio rather than a fen amount; this
    order keeps its amount empty and performs no conversion. It is NOT the same
    as an amount-absent node with no stated basis (which raises a finance todo).
    """
    if node.get("amount_fen") is not None:
        return False
    return bool(_PERCENT_RE.search(str(node.get("trigger_text") or "")))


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
            # every amount-absent node (incl. percentage-only) gets one finance
            # todo: the criterion says amount-absent nodes generate a todo.
            # The reason text distinguishes a ratio-stated term; no amount is inferred.
            reason = (
                f"payment node {seq} amount is stated only as a ratio; "
                "no fen amount inferred, finance to confirm"
                if is_percentage_only(node)
                else f"payment node {seq} amount absent in snapshot; no inference performed"
            )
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
