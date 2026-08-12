# PMS4U Transactional Atomicity V1.3

## Claim under test

For one authorized execution request, the durable state changes that
constitute execution must behave atomically.

The proof MUST distinguish the database transaction from the external
authoritative ledger sink.

## Required database invariants

For a deliberately failed execution:

- no permanently consumed authority nonce;
- no surviving execution event;
- no surviving projection mutation.

For a successful execution:

- exactly one nonce consumption;
- exactly one execution event;
- exactly one projection transition.

## Fault points

F0 — before nonce persistence

F1 — after nonce persistence / flush, before execution-event persistence

F2 — after execution-event persistence / flush, before projection persistence

F3 — after projection persistence / flush, before database commit

F4 — immediately after database commit but before any external ledger append

F5 — external ledger append failure after database commit

## Required interpretation

F0-F3 are database rollback tests.

If F0-F3 leave no durable nonce/event/projection mutation, database
transactional atomicity may be established for the tested execution path.

F4-F5 test a different boundary.

A JSONL/file ledger cannot participate in the SQLite transaction merely
because it is called from the same request handler.

Therefore:

DATABASE_TRANSACTIONAL_ATOMICITY
and
DATABASE_TO_LEDGER_ATOMICITY

must be reported separately.

## Forbidden overclaim

Do NOT report:

DISTRIBUTED_ATOMICITY=PASS
MULTI_PROCESS_ATOMICITY=PASS

from this test alone.

Do NOT report DATABASE_TO_LEDGER_ATOMICITY=PASS unless the architecture
actually supplies a recoverable atomic handoff, such as a transactional
outbox or equivalent mechanism.
