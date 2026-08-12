# Atomicity Analysis

## Observed execution order from source

The V1.1 execution path in `governance-core/src/api/main.py` performs the following sequence:

1. Parse `authority_target` from `requested_transition`.
2. Parse `authority_issued_at` and `authority_expires_at`.
3. Enforce freshness checks:
   - `expires_at > issued_at`
   - not yet valid
   - not expired
4. Build the canonical signed authority message.
5. Resolve signer via `registry.get_signer(...)`.
6. Verify signer existence / active status.
7. Verify detached authority signature.
8. Verify signer scope via `registry.is_authorized(...)`.
9. Build and `db.add(...)` the `AuthorityNonce` row.
10. `db.flush()` the nonce row before business execution.
11. Fetch the current projection state.
12. Enforce the state graph and scope policy.
13. Create the execution event via `EventSourcedLedger.append_event(...)`.
14. Append the authoritative JSONL receipt via `_append_authoritative_receipt(...)`.
15. Apply the projection mutation via `ProjectionRebuilder.apply_committed_event(...)`.
16. Return HTTP success.

## Transaction boundaries actually present

The source does **not** show a single enclosing atomic transaction that covers:

- nonce consumption,
- execution event creation,
- authoritative ledger append,
- and projection mutation.

Instead:

- `AuthorityNonce` is added and flushed on the active SQLAlchemy session.
- `EventSourcedLedger.append_event(...)` performs its own `db.commit()`.
- `ProjectionRebuilder.apply_committed_event(...)` performs another `db.commit()`.
- `_append_authoritative_receipt(...)` writes the authoritative JSONL ledger file outside the database.

## Atomicity conclusion

A partial-state failure is architecturally possible.

Examples:

- nonce row flushed/committed, then file append or projection mutation fails;
- event committed, then later projection commit fails;
- authoritative JSONL append succeeds, while a later database operation fails.

Therefore, the proof can establish **single-winner concurrent execution**, but it must **not** claim full transactional atomicity across DB + file + projection side effects.
