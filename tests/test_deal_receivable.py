"""Acceptance tests — verbatim criterion -> mechanism-level assertion."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, text

from src.consumer import consume_event
from src.crm_stub import CrmDealApiStub
from src.models import Deal, FinanceTodo, IdempotencyClaim, ReceivablePlan, RetryState
from src.retry import BACKOFF_MINUTES, DEAD_LETTER_STATUS, MAX_ATTEMPTS, get_state, init_state, record_failure, record_success
from tests.constants import OLD_DEAL_ID


def test_t0_schema_verbatim_fields(engine):
    """Every order-named field exists in the real migrated tables."""
    expected = {
        "deal_record": {"id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at",
                        "member_enterprise", "contract_no", "amount_incl_tax_fen", "amount_excl_tax_fen",
                        "tax_rate_bps", "signing_date", "service_term", "source_contract_id",
                        "source_snapshot_id", "sum_mismatch_acknowledged", "previous_deal_id",
                        "idempotency_key", "deal_kind"},
        "receivable_plan": {"id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at",
                            "deal_id", "seq", "name", "amount_fen", "due_date", "trigger_text", "status"},
        "finance_todo": {"id", "plan_id", "reason", "status", "deleted_at"},
        "idempotency_claim": {"id", "contract_id", "snapshot_id", "deal_id", "event_id"},
        "retry_state": {"id", "event_id", "consumer_group", "attempt", "next_attempt_at", "status", "task_list_status"},
    }
    with engine.connect() as c:
        for table, cols in expected.items():
            got = {r[0] for r in c.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name=:t"
            ), {"t": table}).all()}
            assert cols <= got, f"{table} missing {cols - got}"


def test_t1_new_deal_verbatim_amounts_and_plans(db, fixtures):
    """AC1: new snapshot -> deal fields verbatim + 3 plans with correct amounts."""
    ev = fixtures["new"]
    r = consume_event(db, ev, crm=CrmDealApiStub())
    assert r.deal_id is not None and r.plan_count == 3 and r.todos_created == 0
    deal = db.get(Deal, r.deal_id)
    snap = ev["snapshot"]
    assert deal.member_enterprise == snap["member_enterprise"]
    assert deal.contract_no == snap["contract_no"]
    assert deal.amount_incl_tax_fen == snap["amount_incl_tax_fen"] == 1280000
    assert deal.amount_excl_tax_fen == snap["amount_excl_tax_fen"] == 1207547
    assert deal.tax_rate_bps == snap["tax_rate_bps"] == 600
    assert deal.signing_date.isoformat() == snap["signing_date"]
    assert deal.service_term == snap["service_term"]
    assert str(deal.source_contract_id) == ev["contract_id"]
    assert str(deal.source_snapshot_id) == ev["snapshot_id"]
    plans = db.scalars(select(ReceivablePlan).where(ReceivablePlan.deal_id == deal.id).order_by(ReceivablePlan.seq)).all()
    assert [p.seq for p in plans] == [1, 2, 3]
    assert [p.amount_fen for p in plans] == [384000, 512000, 384000]
    assert all(p.status == "planned" for p in plans)
    assert plans[1].trigger_text == "on delivery acceptance" and plans[1].due_date is None


def test_t2_missing_amount_node_pending_and_todo(db, fixtures):
    """AC2: amount-absent node -> amount_pending + NULL + exactly one finance todo."""
    ev = fixtures["missing_amount"]
    r = consume_event(db, ev, crm=CrmDealApiStub())
    assert r.todos_created == 2  # node 2 (absent) + node 3 (ratio-stated), each one todo
    pending = db.scalars(
        select(ReceivablePlan).where(ReceivablePlan.deal_id == r.deal_id, ReceivablePlan.seq == 2)
    ).one()
    assert pending.status == "amount_pending" and pending.amount_fen is None
    todo = db.scalar(select(FinanceTodo).where(FinanceTodo.plan_id == pending.id))
    assert todo is not None and todo.status == "open" and "absent" in todo.reason
    assert db.scalar(select(func.count()).select_from(FinanceTodo)) == 2


def test_t3_percentage_only_node_stays_empty_no_computation(db, fixtures):
    """AC3: percentage-only node amount stays NULL; no proportional computation anywhere."""
    ev = fixtures["missing_amount"]
    r = consume_event(db, ev, crm=CrmDealApiStub())
    p3 = db.scalars(
        select(ReceivablePlan).where(ReceivablePlan.deal_id == r.deal_id, ReceivablePlan.seq == 3)
    ).one()
    assert p3.amount_fen is None and p3.status == "amount_pending"
    assert "percent" in (p3.trigger_text or "")
    # 30% of 1280000 would be 384000; the stored value must NOT be that.
    assert p3.amount_fen != 384000
    # percentage-only keeps amount empty AND still raises one finance todo (AC2 literal)
    p3_todo = db.scalar(select(FinanceTodo).where(FinanceTodo.plan_id == p3.id))
    assert p3_todo is not None and "ratio" in p3_todo.reason


def test_t3b_no_ratio_computation_in_source():
    """审阅说明: no code path multiplies a total by a ratio to derive an amount."""
    from pathlib import Path
    import re
    src_dir = Path(__file__).resolve().parent.parent / "src"
    for p in src_dir.glob("*.py"):
        code = p.read_text(encoding="utf-8")
        # forbid arithmetic on amount fields with ratios
        assert not re.search(r"amount\w*\s*[*]\s*(rate|ratio|percent|0\.\d)", code, re.I), p.name
        assert not re.search(r"(rate|ratio|percent)\s*[*]\s*amount", code, re.I), p.name
        assert "tax_rate_bps /" not in code and "* amount_incl" not in code, p.name


def test_t4_acknowledged_sum_mismatch(db, fixtures):
    """snapshot flag sum_mismatch_acknowledged -> deal written flagged, not blocked, not corrected."""
    ev = fixtures["missing_amount"]
    r = consume_event(db, ev, crm=CrmDealApiStub())
    deal = db.get(Deal, r.deal_id)
    assert deal.sum_mismatch_acknowledged is True
    assert deal.amount_incl_tax_fen == 1280000  # unchanged, no auto-correction to node sum 300000


def test_t5_renewal_previous_deal_id(db, fixtures):
    ev = fixtures["renewal"]
    r = consume_event(db, ev, crm=CrmDealApiStub())
    deal = db.get(Deal, r.deal_id)
    assert deal.deal_kind == "renewal"
    assert str(deal.previous_deal_id) == str(OLD_DEAL_ID)
    # renewal plan rows must be generated from the renewal snapshot verbatim
    plans = db.scalars(select(ReceivablePlan).where(ReceivablePlan.deal_id == deal.id)).all()
    assert len(plans) == 1 and plans[0].seq == 1
    assert plans[0].amount_fen == 1300000 and plans[0].status == "planned"


def test_t6_supplement_adjustment_only_when_stated(db, fixtures):
    with_amt = fixtures["supplement_with_amount"]
    r1 = consume_event(db, with_amt, crm=CrmDealApiStub())
    assert r1.adjustment_deal_id is not None
    adj = db.get(Deal, r1.adjustment_deal_id)
    assert adj.deal_kind == "adjustment" and adj.amount_incl_tax_fen == 50000
    assert str(adj.previous_deal_id) == str(r1.deal_id)
    # supplement original deal still gets its own plan rows from the snapshot
    base_plans = db.scalars(select(ReceivablePlan).where(ReceivablePlan.deal_id == r1.deal_id)).all()
    assert len(base_plans) == 1 and base_plans[0].amount_fen == 1280000

    no_amt = fixtures["supplement_no_amount"]
    r2 = consume_event(db, no_amt, crm=CrmDealApiStub())
    assert r2.adjustment_deal_id is None and r2.skipped is True
    assert "no changed amount" in r2.skip_reason
    assert db.scalar(select(func.count()).select_from(Deal).where(Deal.deal_kind == "adjustment")) == 1


def test_t7_idempotent_replay_no_duplicate(db, fixtures):
    """AC4: same event delivered 3 times -> exactly one deal, no duplicate plans/todos."""
    ev = fixtures["missing_amount"]
    first = consume_event(db, ev, crm=CrmDealApiStub())
    for _ in range(2):
        again = consume_event(db, ev, crm=CrmDealApiStub())
        assert again.duplicate is True and again.deal_id == first.deal_id
    assert db.scalar(select(func.count()).select_from(Deal)) == 1
    assert db.scalar(select(func.count()).select_from(ReceivablePlan)) == 3
    assert db.scalar(select(func.count()).select_from(FinanceTodo)) == 2
    assert db.scalar(select(func.count()).select_from(IdempotencyClaim)) == 1


def test_t8_retry_backoff_dead_letter_and_independence(db, fixtures):
    """Independent retry: +1/+5/+30/+30, 5th dead-letter, other consumer unaffected."""
    event_id = uuid.UUID(fixtures["new"]["event_id"])
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    mine = init_state(db, event_id, "doc027_deal_receivable", now)
    other = init_state(db, event_id, "doc026_membership", now)
    db.commit()

    expected = [now]  # attempt 1 start
    t = now
    for i in range(4):
        record_failure(db, mine, t)
        expected.append(mine.next_attempt_at)
        t = mine.next_attempt_at
    db.commit()
    deltas = [(expected[i + 1] - expected[i]).total_seconds() / 60 for i in range(4)]
    assert deltas == [1.0, 5.0, 30.0, 30.0]
    assert mine.attempt == MAX_ATTEMPTS and mine.status == "pending"

    record_failure(db, mine, t)  # 5th failure -> dead letter
    db.commit()
    assert mine.status == "dead_letter" and mine.task_list_status == DEAD_LETTER_STATUS

    # the other consumer is untouched
    db.refresh(other)
    assert other.status == "pending" and other.attempt == 1 and other.task_list_status is None
    assert get_state(db, event_id, "doc026_membership").attempt == 1


def test_t8b_retry_success_on_second_attempt(db, fixtures):
    event_id = uuid.UUID(fixtures["new"]["event_id"])
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    state = init_state(db, event_id, "doc027_deal_receivable", now)
    record_failure(db, state, now)
    db.commit()
    assert state.attempt == 2 and state.next_attempt_at == now.replace(minute=1)
    record_success(db, state)
    db.commit()
    assert state.status == "success" and state.next_attempt_at is None
