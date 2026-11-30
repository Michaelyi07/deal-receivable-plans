"""create deal_record, receivable_plan, finance_todo, idempotency_claim, retry_state

Revision ID: 0001_deal_receivable
Revises:
Create Date: 2026-11-30
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0001_deal_receivable"
down_revision = None
branch_labels = None
depends_on = None


def _business_cols():
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "deal_record",
        *_business_cols(),
        sa.Column("member_enterprise", sa.String(256), nullable=False),
        sa.Column("contract_no", sa.String(64), nullable=False),
        sa.Column("amount_incl_tax_fen", sa.Integer, nullable=True),
        sa.Column("amount_excl_tax_fen", sa.Integer, nullable=True),
        sa.Column("tax_rate_bps", sa.Integer, nullable=True),
        sa.Column("signing_date", sa.Date, nullable=True),
        sa.Column("service_term", sa.Text, nullable=True),
        sa.Column("source_contract_id", UUID(as_uuid=True), nullable=True),
        sa.Column("source_snapshot_id", UUID(as_uuid=True), nullable=True),
        sa.Column("deal_kind", sa.String(24), nullable=False, server_default="new"),
        sa.Column("previous_deal_id", UUID(as_uuid=True), nullable=True),
        sa.Column("sum_mismatch_acknowledged", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("idempotency_key", sa.String(96), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_deal_idempotency_key"),
    )
    op.create_index("ix_deal_contract_no", "deal_record", ["contract_no"])
    op.create_index("ix_deal_record_org_id", "deal_record", ["org_id"])
    op.create_index("ix_deal_record_site_id", "deal_record", ["site_id"])

    op.create_table(
        "receivable_plan",
        *_business_cols(),
        sa.Column("deal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("amount_fen", sa.Integer, nullable=True),
        sa.Column("due_date", sa.Date, nullable=True),
        sa.Column("trigger_text", sa.Text, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.UniqueConstraint("deal_id", "seq", name="uq_plan_deal_seq"),
    )
    op.create_index("ix_receivable_plan_deal_id", "receivable_plan", ["deal_id"])
    op.create_index("ix_receivable_plan_org_id", "receivable_plan", ["org_id"])
    op.create_index("ix_receivable_plan_site_id", "receivable_plan", ["site_id"])

    op.create_table(
        "finance_todo",
        *_business_cols(),
        sa.Column("plan_id", UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
    )
    op.create_index("ix_finance_todo_plan_id", "finance_todo", ["plan_id"])
    op.create_index("ix_finance_todo_org_id", "finance_todo", ["org_id"])
    op.create_index("ix_finance_todo_site_id", "finance_todo", ["site_id"])

    op.create_table(
        "idempotency_claim",
        *_business_cols(),
        sa.Column("contract_id", UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot_id", UUID(as_uuid=True), nullable=False),
        sa.Column("deal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("event_id", UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint("contract_id", "snapshot_id", name="uq_claim_contract_snapshot"),
    )
    op.create_index("ix_idempotency_claim_event_id", "idempotency_claim", ["event_id"])
    op.create_index("ix_idempotency_claim_org_id", "idempotency_claim", ["org_id"])
    op.create_index("ix_idempotency_claim_site_id", "idempotency_claim", ["site_id"])

    op.create_table(
        "retry_state",
        *_business_cols(),
        sa.Column("event_id", UUID(as_uuid=True), nullable=False),
        sa.Column("consumer_group", sa.String(32), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("task_list_status", sa.String(40), nullable=True),
        sa.UniqueConstraint("event_id", "consumer_group", name="uq_retry_event_group"),
    )
    op.create_index("ix_retry_state_event_id", "retry_state", ["event_id"])
    op.create_index("ix_retry_state_org_id", "retry_state", ["org_id"])
    op.create_index("ix_retry_state_site_id", "retry_state", ["site_id"])


def downgrade() -> None:
    for t in ("retry_state", "idempotency_claim", "finance_todo", "receivable_plan", "deal_record"):
        op.drop_table(t)
