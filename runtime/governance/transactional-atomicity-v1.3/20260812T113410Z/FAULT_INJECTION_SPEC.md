# V1.3 Fault Injection Requirements

Fault injection must be deterministic and disabled by default.

Recommended test-only mechanism:

PMS4U_FAULT_INJECTION=<fault-name>

Accepted test points:

AFTER_NONCE_FLUSH
AFTER_EVENT_FLUSH
AFTER_PROJECTION_FLUSH
AFTER_DB_COMMIT
BEFORE_LEDGER_APPEND

Production/default behavior:

PMS4U_FAULT_INJECTION unset
=> no injected failure.

Every pre-commit injected failure must execute db.rollback() or escape
through a transaction context that guarantees rollback.

The harness must use:

- isolated SQLite database;
- isolated authoritative test ledger;
- unique entity_id;
- unique nonce;
- unique request_id;
- cryptographically valid authority proof.

After each injected failure the harness must inspect the database directly.

Expected pre-commit result:

nonce_rows = 0
execution_events = 0
projection_rows/state_changes = 0

Expected normal-control result:

nonce_rows = 1
execution_events = 1
business_state_transitions = 1
