# Verification record — deal records and receivable plans

All commands below were run on this machine; outputs are raw stdout.

## Environment and versions

```
$ python -c "import sys,sqlalchemy,alembic,psycopg2,pytest; print(sys.version.split()[0],'SA',sqlalchemy.__version__,'alembic',alembic.__version__,'psycopg2',psycopg2.__version__,'pytest',pytest.__version__)"
3.13.14 SA 2.1.9 alembic 1.20.1 psycopg2 2.9.13 (dt dec pq3 ext lo64) pytest 9.2.0

$ psql --version
psql (PostgreSQL) 16.9
```

OS: Windows (win32). Database: PostgreSQL 16.9, test database selected by
`KB_DATABASE_URL`, schema created by `alembic upgrade head` (revision `0001_deal_receivable`).
No SQLite fallback was used.

## Migration applied (real)

```
$ psql "$KB_PSQL_DSN" -c "SELECT version_num FROM alembic_version;"
     version_num
----------------------
 0001_deal_receivable
(1 row)
```

## Full test suite (real output)

```
$ python -m pytest -v --tb=no
============================= test session starts =============================
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.16.0
collecting ... collected 11 items

tests/test_deal_receivable.py::test_t0_schema_verbatim_fields PASSED     [  9%]
tests/test_deal_receivable.py::test_t1_new_deal_verbatim_amounts_and_plans PASSED [ 18%]
tests/test_deal_receivable.py::test_t2_missing_amount_node_pending_and_todo PASSED [ 27%]
tests/test_deal_receivable.py::test_t3_percentage_only_node_stays_empty_no_computation PASSED [ 36%]
tests/test_deal_receivable.py::test_t3b_no_ratio_computation_in_source PASSED [ 45%]
tests/test_deal_receivable.py::test_t4_acknowledged_sum_mismatch PASSED  [ 54%]
tests/test_deal_receivable.py::test_t5_renewal_previous_deal_id PASSED   [ 63%]
tests/test_deal_receivable.py::test_t6_supplement_adjustment_only_when_stated PASSED [ 72%]
tests/test_deal_receivable.py::test_t7_idempotent_replay_no_duplicate PASSED [ 81%]
tests/test_deal_receivable.py::test_t8_retry_backoff_dead_letter_and_independence PASSED [ 90%]
tests/test_deal_receivable.py::test_t8b_retry_success_on_second_attempt PASSED [100%]

============================= 11 passed in 13.44s =============================
```

## Acceptance criteria — gate-by-gate (real output)

```
$ python verify_gates.py
[PASS] AC1 4 fixture classes: counts + verbatim amounts
       3 passed in 3.92s
[PASS] AC2 amount-absent node -> amount_pending + todo
       1 passed in 3.16s
[PASS] AC3 no ratio computation; percentage-only stays empty
       2 passed in 3.47s
[PASS] AC4 replay produces no duplicate deal/plan/todo
       1 passed in 3.21s
[PASS] Extra acknowledged sum mismatch flagged not corrected
       1 passed in 3.28s
[PASS] Extra retry +1/+5/+30/+30 dead-letter + DOC-026 independence
       1 passed in 2.80s
[PASS] Extra success on second attempt
       1 passed in 3.02s
[PASS] Schema verbatim fields
       1 passed in 2.46s
============================================================
ALL GATES: PASS
```

## Notes on the assertions

- AC1: new-deal fixture asserts every deal field equal to the snapshot's verbatim fen values (1280000 / 1207547 / 600 bps) and three receivable_plan rows with seq 1..3 and exact amounts 384000 / 512000 / 384000, all `planned`.
- AC2: missing-amount fixture writes node 2 as `amount_pending` with `amount_fen` NULL and two finance todos (node 2 amount-absent, node 3 ratio-stated); each todo is queried from the database, not from the return value alone.
- AC3: node 3 states only a percentage; its stored `amount_fen` is NULL (not 384000, i.e. not 30% of the total). A source-level guard rejects any ratio-times-amount expression in `src/*.py`.
- AC4: the same event is consumed three times; the database holds exactly one deal, three plan rows, two todos and one idempotency claim.

## Offline self-contained fallback (additional, not a PG replacement)

```
$ python -m pytest sqlite_tests/ -q
...
6 passed in 1.56s
```

`sqlite_fallback.py` imports the SAME zero-dependency `deal_rules` as production
and applies the same verbatim-fen and idempotency rules on an in-memory SQLite
database with the standard library only. `test_zero_dependency.py` confirms no
SQLAlchemy is loaded and the fallback runs with SQLAlchemy imports blocked;
finance todos point to real plan rows (regression-guarded). The authoritative
PG16 suite above still verifies the real ON CONFLICT DO NOTHING index, UUID/Date
columns and the Alembic migration.
