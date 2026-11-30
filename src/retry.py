"""Retry machinery with a frozen-clock-friendly scheduler.

Schedule: initial delivery + 4 retries = 5 attempts; gaps 1 / 5 / 30 / 30 minutes.
After the 5th failure the attempt dead-letters with task-list status 写入失败.
Retry state is keyed on (event_id, consumer_group) so a failing consumer never
affects another consumer (e.g. a separate membership consumer on the same contract).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RetryState

BACKOFF_MINUTES = [1, 5, 30, 30]
MAX_ATTEMPTS = 1 + len(BACKOFF_MINUTES)  # 5
DEAD_LETTER_STATUS = "写入失败"


def init_state(session: Session, event_id: uuid.UUID, consumer_group: str, now: datetime | None = None) -> RetryState:
    now = now or datetime.now(timezone.utc)
    state = RetryState(
        id=uuid.uuid4(), org_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
        site_id=uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"),
        created_by=uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc"),
        event_id=event_id, consumer_group=consumer_group, attempt=1,
        next_attempt_at=None, status="pending", task_list_status=None,
    )
    session.add(state)
    session.flush()
    return state


def record_failure(session: Session, state: RetryState, now: datetime) -> RetryState:
    """Advance one failed attempt; schedule next or dead-letter."""
    if state.attempt >= MAX_ATTEMPTS:
        state.status = "dead_letter"
        state.task_list_status = DEAD_LETTER_STATUS
        state.next_attempt_at = None
    else:
        gap = BACKOFF_MINUTES[state.attempt - 1]
        state.attempt += 1
        state.next_attempt_at = now + timedelta(minutes=gap)
        state.status = "pending"
    session.flush()
    return state


def record_success(session: Session, state: RetryState) -> RetryState:
    state.status = "success"
    state.task_list_status = None
    state.next_attempt_at = None
    session.flush()
    return state


def get_state(session: Session, event_id: uuid.UUID, consumer_group: str) -> RetryState | None:
    return session.scalar(
        select(RetryState).where(
            RetryState.event_id == event_id,
            RetryState.consumer_group == consumer_group,
            RetryState.deleted_at.is_(None),
        )
    )
