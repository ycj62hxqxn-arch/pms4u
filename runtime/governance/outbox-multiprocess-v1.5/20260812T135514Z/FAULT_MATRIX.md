C2 CLAIM RACE
2 dispatcher processes compete for one PENDING row.

Expected:
one claim owner
one successful delivery
one ledger entry
final status DELIVERED

C8 CLAIM RACE
8 dispatcher processes compete for one PENDING row.

Expected:
one successful owner
one ledger entry

C32 CLAIM RACE
32 dispatcher processes compete for one PENDING row.

Expected:
one successful owner
one ledger entry

F0 CRASH AFTER CLAIM
worker A obtains CLAIMED
worker A terminates before append

Expected:
ledger=0
outbox remains recoverable

After expiry/recovery:
worker B claims
delivery succeeds
ledger=1
status=DELIVERED

F1 STALE CLAIM OWNER
worker A claim expires
worker B obtains new claim
worker A resumes

Expected:
worker A cannot finalize delivery using stale claim token

F2 AFTER LEDGER APPEND
worker crashes after ledger append before DELIVERED state

Expected:
recovery detects existing event_id
ledger remains exactly 1
row becomes DELIVERED

F3 REPEATED MULTI-PROCESS DISPATCH
multiple workers repeatedly scan a DELIVERED row

Expected:
no additional ledger line
no new claim

PROCESS RESTART:
CLAIMED/PENDING recovery survives a new dispatcher process.
