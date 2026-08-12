Ledger delivery idempotency must be evidence-based.

Preferred approach:

Every authoritative receipt has a stable event_id / receipt identity.

Before append, dispatcher checks whether that event_id is already present
in the authoritative ledger.

If already present:
    mark outbox DELIVERED
    do not append duplicate line.

If absent:
    append exactly one canonical JSON line
    fsync if supported/required
    then mark outbox DELIVERED.

A crash between file append and marking DELIVERED must be recoverable:

on retry:
    detect existing event_id
    mark DELIVERED
    do not append again.

This converts the difficult failure window into an idempotent replay path.
