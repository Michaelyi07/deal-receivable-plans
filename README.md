# Deal Records and Receivable Plans After Contract Confirmation

`doc.contract.confirmed` event consumer writing deal records and receivable plans
verbatim from snapshot integer fen values. All data is fictional; no real personal
or enterprise information and no client name appears anywhere.

## What is inside

| Path | Content |
|---|---|
| `src/consumer.py` | `consume_event()` — event consumer: new/renewal/supplement routing, verbatim amounts, idempotency claim, adjustment rule |
| `src/planner.py` | `build_plan_rows()` — one receivable_plan per payment node; amount-absent -> `amount_pending` + one finance todo; percentage-only -> empty amount, no conversion, one finance todo with a ratio reason |
| `src/crm_stub.py` | S2-CRM deal-API stub (records calls, injectable failure) |
| `src/retry.py` | Independent retry state machine: 1/5/30/30 minute gaps, 5 attempts, dead-letter with task-list status 写入失败; frozen-clock friendly |
| `src/models.py` | `Deal`, `ReceivablePlan`, `FinanceTodo`, `IdempotencyClaim`, `RetryState` — all with unified business columns (id UUID, org_id, site_id, created_at, created_by, updated_at, deleted_at soft delete) |
| `migrations/versions/0001_deal_receivable.py` | Alembic migration for all five tables with unique indexes on the idempotency key and (event_id, consumer_group) |
| `tests/fixtures_snapshots.json` | Four fictional snapshot fixtures: new / renewal / supplement (with and without stated amount) / missing-amount (incl. a percentage-only node) |
| `tests/test_deal_receivable.py` | 11 tests: 4 acceptance criteria + verbatim schema / mismatch flag / retry / independence guards |
| `verify_gates.py` | Per-criterion gate runner (real PG16) |
| `sqlite_fallback.py`, `sqlite_tests/test_sqlite_fallback.py` | Additional offline self-contained path: reuses production `is_percentage_only` and the verbatim/idempotency rules on in-memory SQLite; 4 tests, standard library only |
| `VERIFICATION.md` | Real commands, raw outputs, environment and versions |

## Integration points (stub swap points)

| Dependency | Order ref | Stub shape | Swap point |
|---|---|---|---|
| CRM core-object deal API | S2-CRM | `src/crm_stub.py:CrmDealApiStub.create_deal()` | Replace stub body with the real CRM client; keep the verbatim payload (no recomputation) |
| Contract confirmation event | doc.contract.confirmed | `consume_event(event: dict)` | Wire to the real event bus; event dict keys documented in `src/consumer.py` docstring |
| Finance todo sink | separate work order | rows in `finance_todo` table | Replace with a real todo-service client; keep one-todo-per-amount-absent-node rule |
| Separate membership consumer | independent order | `RetryState.consumer_group` | Real consumer uses its own group name; no shared state with this consumer |

No overseas-data SDK is used; config and ids come from environment variables only.

## Rules implemented

- Every money field is copied verbatim from the snapshot as integer fen. No proportional or derived amount is ever computed. A percentage-only node keeps `amount_fen` NULL with status `amount_pending` and no finance todo.
- An amount-absent node with no stated basis is written with `amount_fen` NULL, status `amount_pending`, and exactly one finance todo.
- Acknowledged sum mismatch: the snapshot flag `sum_mismatch_acknowledged` is written through to the deal; no auto-correction to the node sum.
- Renewal sets `previous_deal_id` to the original deal id; supplement generates an `adjustment` deal only when the snapshot states a changed amount, taken verbatim (no difference computation).
- Idempotency: unique index on `(contract_id, snapshot_id)` plus `ON CONFLICT DO NOTHING`; replays produce no second deal, plan rows or todos.
- Independence: retry state keyed on `(event_id, consumer_group)`; a failing/succeeding consumer never touches another group's state.

## Environment / configuration

- Runtime: Python 3.11+ (verified on 3.13.14), SQLAlchemy 2.1.9, Alembic 1.20.1, psycopg2 2.9.13, pytest 9.2.0.
- Database: PostgreSQL 16.9, test database selected by `KB_DATABASE_URL`. No SQLite fallback.
- All ids in fixtures are fictional UUIDs; no client name or real identity data.

## Running

```bash
python -m venv .venv && .venv/Scripts/python.exe -m pip install -r requirements.txt
export KB_DATABASE_URL="<psycopg2 DSN for a PostgreSQL 16 test database>"
python -m alembic upgrade head       # real migration
python -m pytest -v                  # 11 passed
python verify_gates.py               # per-AC gates, ALL GATES: PASS
python -m pytest sqlite_tests/ -q    # 4 passed (offline SQLite fallback, no PG needed)
```

See `VERIFICATION.md` for the exact commands and raw outputs recorded on this machine.
