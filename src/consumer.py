"""doc.contract.confirmed event consumer.

Creates a deal record and receivable plans from snapshot values verbatim (integer
fen, no recomputation). Handles four snapshot classes: new / renewal / supplement
/ missing-amount. Idempotent on (contract_id, snapshot_id) via a unique claim and
ON CONFLICT DO NOTHING. Independent consumer state from any other consumer.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .crm_stub import CrmDealApiStub
from .models import Deal, IdempotencyClaim
from .planner import build_plan_rows

CONSUMER_GROUP = "doc027_deal_receivable"


@dataclass
class ConsumeResult:
    deal_id: uuid.UUID | None
    plan_count: int
    todos_created: int
    adjustment_deal_id: uuid.UUID | None
    skipped: bool
    skip_reason: str | None = None
    duplicate: bool = False


def _ide_key(contract_id: uuid.UUID, snapshot_id: uuid.UUID, kind: str) -> str:
    return f"{contract_id}|{snapshot_id}|{kind}"


def _create_deal(
    session: Session,
    crm: CrmDealApiStub,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    created_by: uuid.UUID,
    snap: dict,
    contract_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    kind: str,
    previous_deal_id: uuid.UUID | None,
    idempotency_key: str,
    amount_override: int | None = None,
) -> Deal:
    """Write a deal with every amount copied verbatim from the snapshot."""
    crm_payload = {
        "contract_no": snap["contract_no"],
        "amount_incl_tax_fen": snap.get("amount_incl_tax_fen"),
        "amount_excl_tax_fen": snap.get("amount_excl_tax_fen"),
        "tax_rate_bps": snap.get("tax_rate_bps"),
        "deal_kind": kind,
    }
    crm.create_deal(crm_payload)  # stub: real S2-CRM call replaces it

    # supplement adjustment uses the verbatim stated changed amount (if any)
    incl = amount_override if amount_override is not None else snap.get("amount_incl_tax_fen")
    deal = Deal(
        id=uuid.uuid4(),
        org_id=org_id,
        site_id=site_id,
        created_by=created_by,
        member_enterprise=snap["member_enterprise"],
        contract_no=snap["contract_no"],
        amount_incl_tax_fen=int(incl) if incl is not None else None,
        amount_excl_tax_fen=int(snap["amount_excl_tax_fen"]) if snap.get("amount_excl_tax_fen") is not None else None,
        tax_rate_bps=int(snap["tax_rate_bps"]) if snap.get("tax_rate_bps") is not None else None,
        signing_date=None,  # set by caller from snapshot string
        service_term=snap.get("service_term"),
        source_contract_id=contract_id,
        source_snapshot_id=snapshot_id,
        deal_kind=kind,
        previous_deal_id=previous_deal_id,
        sum_mismatch_acknowledged=bool(snap.get("sum_mismatch_acknowledged", False)),
        idempotency_key=idempotency_key,
    )
    from datetime import date
    sd = snap.get("signing_date")
    if isinstance(sd, str) and sd:
        deal.signing_date = date.fromisoformat(sd)
    session.add(deal)
    session.flush()
    return deal


def consume_event(
    session: Session,
    event: dict,
    crm: CrmDealApiStub | None = None,
) -> ConsumeResult:
    """Consume one doc.contract.confirmed event.

    `event` keys: event_id, contract_id, snapshot_id, snapshot (dict),
    contract_kind in {new, renewal, supplement}.
    """
    crm = crm or CrmDealApiStub()
    event_id = uuid.UUID(event["event_id"])
    contract_id = uuid.UUID(event["contract_id"])
    snapshot_id = uuid.UUID(event["snapshot_id"])
    snap = event["snapshot"]
    kind = event.get("contract_kind", "new")

    # ---- idempotency claim: (contract_id, snapshot_id) unique, ON CONFLICT DO NOTHING ----
    claim_key = _ide_key(contract_id, snapshot_id, "primary")
    existing_claim = session.scalar(
        select(IdempotencyClaim).where(
            IdempotencyClaim.contract_id == contract_id,
            IdempotencyClaim.snapshot_id == snapshot_id,
            IdempotencyClaim.deleted_at.is_(None),
        )
    )
    if existing_claim is not None:
        return ConsumeResult(
            deal_id=existing_claim.deal_id, plan_count=0, todos_created=0,
            adjustment_deal_id=None, skipped=False, duplicate=True,
        )

    org_id = uuid.UUID(event["org_id"])
    site_id = uuid.UUID(event["site_id"])
    created_by = uuid.UUID(event["created_by"])

    previous_deal_id = None
    if kind == "renewal":
        prev_raw = event.get("previous_deal_id")
        if prev_raw:
            previous_deal_id = uuid.UUID(prev_raw)

    deal = _create_deal(
        session, crm, org_id=org_id, site_id=site_id, created_by=created_by,
        snap=snap, contract_id=contract_id, snapshot_id=snapshot_id,
        kind=kind, previous_deal_id=previous_deal_id, idempotency_key=claim_key,
    )

    plans, todos = build_plan_rows(
        session, deal_id=deal.id, org_id=org_id, site_id=site_id,
        created_by=created_by, nodes=snap.get("payment_nodes", []),
    )

    # claim inserted with ON CONFLICT DO NOTHING semantics (unique index)
    stmt = pg_insert(IdempotencyClaim).values(
        id=uuid.uuid4(), org_id=org_id, site_id=site_id, created_by=created_by,
        contract_id=contract_id, snapshot_id=snapshot_id, deal_id=deal.id,
        event_id=event_id,
    ).on_conflict_do_nothing(index_elements=["contract_id", "snapshot_id"])
    session.execute(stmt)
    session.flush()

    # ---- supplement: adjustment only when the snapshot states a changed amount ----
    adjustment_id = None
    skipped = False
    skip_reason = None
    if kind == "supplement":
        changed = snap.get("adjustment_amount_fen", None)
        if changed is None:
            skipped = True
            skip_reason = "snapshot states no changed amount; no adjustment generated"
        else:
            adj_deal = _create_deal(
                session, crm, org_id=org_id, site_id=site_id, created_by=created_by,
                snap=snap, contract_id=contract_id, snapshot_id=snapshot_id,
                kind="adjustment", previous_deal_id=deal.id,
                idempotency_key=_ide_key(contract_id, snapshot_id, "adjustment"),
                amount_override=int(changed),
            )
            adjustment_id = adj_deal.id

    session.commit()
    return ConsumeResult(
        deal_id=deal.id, plan_count=len(plans), todos_created=todos,
        adjustment_deal_id=adjustment_id, skipped=skipped, skip_reason=skip_reason,
    )
