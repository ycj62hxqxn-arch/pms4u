# PMS4U V1.5 — Multi-Process Outbox Claiming

## Problem

Current outbox rows have states such as:

PENDING
FAILED_RETRYABLE
DELIVERED

Multiple independent dispatcher processes may query the same PENDING row
before either process marks it delivered.

Idempotency can prevent duplicate ledger append, but that does not by itself
establish exclusive processing ownership.

## Target

A dispatcher must first atomically claim a row.

Suggested lifecycle:

PENDING
  ↓
CLAIMED
  ↓
DELIVERED

or:

FAILED_RETRYABLE
  ↓
CLAIMED
  ↓
DELIVERED

Claim metadata should include:

claimed_by
claimed_at
claim_expires_at
claim_token

## Required property

Only one competing dispatcher may successfully obtain the active claim for
one outbox row at a time.

## Recovery

If a process dies after CLAIMED but before delivery:

claim expires
or
explicit recovery releases/reclaims it.

## Important database distinction

PostgreSQL may support row locking / FOR UPDATE SKIP LOCKED.

SQLite has different locking semantics.

The implementation must not claim a PostgreSQL locking guarantee based on
SQLite-only evidence.

V1.5 proof must therefore state which backend was tested.
