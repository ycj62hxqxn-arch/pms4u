Minimal source changes required for Phase 2B:

1. EventSourcedLedger.append_event

Current:
    db.add(event)
    db.commit()

Target:
    append_event(..., commit=True)

When commit=True:
    existing behavior remains.

When commit=False:
    db.add(event)
    db.flush()

This preserves other callers while allowing the execution endpoint
to own the transaction.


2. ProjectionRebuilder.apply_committed_event

Current path reaches _upsert_projection(), which commits internally.

Target:

    apply_committed_event(..., commit=True)
    _upsert_projection(..., commit=True)

When commit=False:
    projection mutations FLUSH but do not COMMIT.

Existing rebuild/admin paths retain commit=True.


3. process_execution_request

For consequential execution:

    nonce flush
    fault AFTER_NONCE_FLUSH

    event append(commit=False)
    fault AFTER_EVENT_FLUSH

    projection apply(commit=False)
    fault AFTER_PROJECTION_FLUSH

    db.commit()

Only one DB commit is permitted in this successful execution path.


4. Controlled fault injection

Test-only environment:

PMS4U_FAULT_INJECTION

points:

BEFORE_NONCE_PERSIST
AFTER_NONCE_FLUSH
AFTER_EVENT_FLUSH
AFTER_PROJECTION_FLUSH
AFTER_DB_COMMIT
BEFORE_LEDGER_APPEND

Fault injection MUST be inert unless APP_ENV=test.


5. Pre-commit exception handling

For failures before db.commit():

    db.rollback()

Required persistent result:

nonce=0
event=0
projection=0


6. External authoritative ledger

Move successful EXECUTE JSONL append to AFTER database commit.

This improves truthful state ordering but DOES NOT create cross-resource
atomicity.

If JSONL append fails after DB commit:

database state may remain committed.

That result must be classified:

DATABASE_TRANSACTIONAL_ATOMICITY unaffected

DATABASE_TO_LEDGER_ATOMICITY=FAIL/UNVERIFIED
depending on recovery mechanism.
