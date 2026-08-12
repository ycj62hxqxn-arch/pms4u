CONTROL
Expected:
DB execution committed
outbox DELIVERED
ledger contains exactly one receipt

F0 BEFORE_OUTBOX_INSERT
Expected:
entire DB transaction rollback
no nonce
no event
no projection
no outbox
no ledger

F1 AFTER_OUTBOX_FLUSH_BEFORE_DB_COMMIT
Expected:
entire DB transaction rollback
no durable outbox
no execution mutation

F2 AFTER_DB_COMMIT_BEFORE_DISPATCH
Expected:
DB execution committed
outbox=PENDING
ledger=0

Recovery:
dispatcher run
outbox=DELIVERED
ledger=1

F3 AFTER_LEDGER_APPEND_BEFORE_OUTBOX_DELIVERED
Expected initial:
ledger=1
outbox=PENDING

Recovery:
dispatcher detects existing event_id
no duplicate append
outbox=DELIVERED
ledger remains 1

F4 REPEATED_DISPATCH
Expected:
ledger remains exactly 1
outbox remains DELIVERED

F5 PROCESS RESTART
Expected:
pending rows are discoverable and deliverable after runtime restart.
