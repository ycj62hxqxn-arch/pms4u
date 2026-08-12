PMS4U V1.3 DATABASE TRANSACTION TARGET

CURRENT:

nonce
  -> DB FLUSH

execution event
  -> DB COMMIT #1

authoritative JSONL receipt
  -> FILE WRITE

projection
  -> DB COMMIT #2


TARGET FOR DATABASE_TRANSACTIONAL_ATOMICITY:

BEGIN DATABASE TRANSACTION

  nonce
    -> FLUSH

  execution event
    -> FLUSH

  projection
    -> FLUSH

  COMMIT DATABASE ONCE

END DATABASE TRANSACTION


Then, separately:

  authoritative JSONL append


Required database invariant:

nonce + execution event + projection
must commit together or rollback together.


Important:

The external JSONL ledger remains outside the SQLite transaction.

Therefore successful V1.3 database testing may establish:

DATABASE_TRANSACTIONAL_ATOMICITY=PASS

while still correctly retaining:

DATABASE_TO_LEDGER_ATOMICITY=UNVERIFIED
MULTI_PROCESS_ATOMICITY=UNVERIFIED
DISTRIBUTED_ATOMICITY=UNVERIFIED
