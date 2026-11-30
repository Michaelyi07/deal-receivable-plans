"""Pure receivable-plan rules — zero dependencies (standard library only).

Single source of truth shared by the production planner (src/planner.py) and the
offline SQLite fallback (sqlite_fallback.py). No SQLAlchemy, no session, no I/O.
"""
from __future__ import annotations

import re

_PERCENT_RE = re.compile(r"(?i)(percent|\b\d+\s*%|\b\d+\s*percent\b)")


def is_percentage_only(node: dict) -> bool:
    """Amount absent but a ratio is stated in text (no fen conversion allowed)."""
    if node.get("amount_fen") is not None:
        return False
    return bool(_PERCENT_RE.search(str(node.get("trigger_text") or "")))


def plan_status(amount_fen) -> str:
    """Verbatim amount -> planned; absent -> amount_pending."""
    return "planned" if amount_fen is not None else "amount_pending"


def todo_reason(seq: int, node: dict) -> str:
    """One todo for every amount-absent node; reason distinguishes the two bases."""
    if is_percentage_only(node):
        return f"payment node {seq} amount is stated only as a ratio; no fen amount inferred, finance to confirm"
    return f"payment node {seq} amount absent in snapshot; no inference performed"
