Suggested model:

GovernanceLedgerOutbox

id
event_id
correlation_id
entity_id
transition_id
receipt_payload_json
receipt_hash
status
attempt_count
last_error
created_at
delivered_at

Constraints:

- outbox id primary key
- event_id unique
- receipt_hash unique or strongly constrained where appropriate
- status enum-like values:
    PENDING
    DELIVERED
    FAILED_RETRYABLE

Important:

The outbox row must be inserted in the same SQL transaction as the
execution event and projection mutation.

The external JSONL append must NOT occur before that DB transaction commits.
