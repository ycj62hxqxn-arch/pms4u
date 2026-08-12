# PMS4U V1.4 — Transactional Outbox Target

## Current V1.3

BEGIN DATABASE TRANSACTION

  authority nonce
  execution event
  projection mutation

COMMIT DATABASE

then

  append authoritative JSONL receipt

Failure after DB commit can leave:

DATABASE = committed
JSONL = missing

## V1.4 Target

BEGIN DATABASE TRANSACTION

  authority nonce
  execution event
  projection mutation
  outbox receipt row

COMMIT DATABASE

then

  outbox dispatcher:
      read pending outbox row
      append authoritative JSONL receipt
      mark outbox row delivered

## Required properties

1. Execution database state and outbox intent commit atomically.

2. If process crashes after DB commit but before JSONL append:
   pending outbox row survives.

3. Dispatcher can retry delivery.

4. Delivery is idempotent.

5. A retry must not duplicate authoritative ledger entries.

6. Outbox row records enough immutable payload to reproduce the intended
   authoritative receipt exactly.

## Claim boundary

Potential V1.4 claims after proof:

DB_TO_LEDGER_HANDOFF_RECOVERABLE=PASS
OUTBOX_INTENT_ATOMIC_WITH_EXECUTION=PASS
LEDGER_DELIVERY_RETRYABLE=PASS
LEDGER_DELIVERY_IDEMPOTENT=PASS

Still NOT implied:

DISTRIBUTED_ATOMICITY=PASS

A transactional outbox provides recoverable handoff, not a two-resource
atomic commit.
