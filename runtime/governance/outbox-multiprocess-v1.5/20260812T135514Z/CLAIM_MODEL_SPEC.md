Suggested additions to GovernanceLedgerOutbox:

claimed_by
claimed_at
claim_expires_at
claim_token

Suggested statuses:

PENDING
CLAIMED
DELIVERED
FAILED_RETRYABLE

Claim invariant:

At most one active claim token may represent the current delivery ownership
for an outbox row.

Dispatcher flow:

1. select candidate;
2. atomically transition eligible row to CLAIMED;
3. verify ownership via claim_token;
4. deliver;
5. mark DELIVERED only if claim_token still matches.

Crash flow:

CLAIMED row remains recoverable after claim timeout.

A stale worker must not be able to mark a row delivered after ownership has
moved to another worker.
