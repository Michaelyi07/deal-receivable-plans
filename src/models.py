"""SQLAlchemy 2 models for deal records and receivable plans (PostgreSQL 16).

Unified business columns on every table: id(UUID), org_id, site_id, created_at,
created_by, updated_at, deleted_at (soft delete). Amount fields are integer fen.
All data is fictional test data.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class _BusinessMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Deal(_BusinessMixin, Base):
    """交易主记录 — one per contract confirmation / adjustment."""

    __tablename__ = "deal_record"

    member_enterprise: Mapped[str] = mapped_column(String(256), nullable=False)
    contract_no: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    amount_incl_tax_fen: Mapped[int | None] = mapped_column(Integer, nullable=True)   # 含税金额(分)
    amount_excl_tax_fen: Mapped[int | None] = mapped_column(Integer, nullable=True)   # 不含税金额(分)
    tax_rate_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)          # 税率(基点)
    signing_date: Mapped[date | None] = mapped_column(Date, nullable=True)            # 签约日期
    service_term: Mapped[str | None] = mapped_column(Text, nullable=True)             # 服务期限
    source_contract_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    source_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    deal_kind: Mapped[str] = mapped_column(String(24), nullable=False, default="new")  # new/renewal/adjustment
    previous_deal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    sum_mismatch_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)

    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_deal_idempotency_key"),
        Index("ix_deal_contract_no", "contract_no"),
    )


class ReceivablePlan(_BusinessMixin, Base):
    """应收计划 — one row per payment node."""

    __tablename__ = "receivable_plan"

    deal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    amount_fen: Mapped[int | None] = mapped_column(Integer, nullable=True)  # NULL when amount absent
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    trigger_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")  # planned / amount_pending

    __table_args__ = (
        UniqueConstraint("deal_id", "seq", name="uq_plan_deal_seq"),
    )


class FinanceTodo(_BusinessMixin, Base):
    """财务待办 — generated for amount_pending nodes (this order never infers amounts)."""

    __tablename__ = "finance_todo"

    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")


class IdempotencyClaim(_BusinessMixin, Base):
    """Dedup claim keyed on (contract_id, snapshot_id)."""

    __tablename__ = "idempotency_claim"

    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    deal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint("contract_id", "snapshot_id", name="uq_claim_contract_snapshot"),
    )


class RetryState(_BusinessMixin, Base):
    """Independent retry state per consumer group (DOC-027 vs DOC-026)."""

    __tablename__ = "retry_state"

    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    consumer_group: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")  # pending/success/dead_letter
    task_list_status: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        UniqueConstraint("event_id", "consumer_group", name="uq_retry_event_group"),
    )
