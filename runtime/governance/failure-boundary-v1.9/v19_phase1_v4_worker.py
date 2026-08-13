#!/usr/bin/env python3
import argparse, json, os, platform, time, uuid
import psycopg2
from psycopg2 import sql

def db():
    return psycopg2.connect(
        os.environ["SUPABASE_SESSION_POOLER_URI"],
        sslmode="require",
        connect_timeout=15,
    )

def q(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def mark(schema, host_id, kind, payload=None):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (host_id,kind,payload)
                    VALUES (%s,%s,%s::jsonb)
                    ON CONFLICT (host_id,kind)
                    DO UPDATE SET payload=EXCLUDED.payload, created_at=now()
                """).format(q(schema, "marks")),
                (host_id, kind, json.dumps(payload or {})),
            )

def get_mark(schema, host_id, kind):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT payload,created_at FROM {} WHERE host_id=%s AND kind=%s")
                .format(q(schema, "marks")),
                (host_id, kind),
            )
            return cur.fetchone()

def wait_mark(schema, host_id, kind, timeout):
    end=time.time()+timeout
    while time.time()<end:
        r=get_mark(schema,host_id,kind)
        if r:
            return r
        time.sleep(1)
    raise TimeoutError(f"timeout waiting for {host_id}/{kind}")

def state(schema, outbox_id, event_id):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    SELECT status,claim_owner,claim_token,lease_expires_at,
                           delivered_at,now(),
                           EXTRACT(EPOCH FROM (lease_expires_at-now()))
                    FROM {} WHERE outbox_id=%s
                """).format(q(schema,"outbox")),
                (outbox_id,),
            )
            row=cur.fetchone()
            cur.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE event_id=%s")
                .format(q(schema,"ledger")),
                (event_id,),
            )
            count=cur.fetchone()[0]
    return row,count

def claim_child(args, owner, token):
    c=db()
    c.autocommit=False
    try:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='CLAIMED',
                        claim_owner=%s,
                        claim_token=%s,
                        lease_expires_at=now()+(%s*interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s AND status='PENDING'
                    RETURNING outbox_id
                """).format(q(args.schema,"outbox")),
                (owner,token,args.lease_seconds,args.outbox_id),
            )
            if not cur.fetchone():
                c.rollback()
                os._exit(41)
        c.commit()
        os._exit(99)
    finally:
        try: c.close()
        except Exception: pass

def github(args):
    owner=f"GITHUB:{os.environ.get('GITHUB_RUN_ID','unknown')}:{os.environ.get('GITHUB_RUN_ATTEMPT','1')}"
    token="GH-"+uuid.uuid4().hex
    print("GITHUB_HOST_READY=PASS",flush=True)

    pid=os.fork()
    if pid==0:
        claim_child(args,owner,token)
    _,status=os.waitpid(pid,0)
    code=os.waitstatus_to_exitcode(status)
    print("GITHUB_CRASH_CHILD_EXIT_CODE =",code,flush=True)
    if code!=99:
        raise SystemExit(f"expected crash exit 99, got {code}")

    row,count=state(args.schema,args.outbox_id,args.event_id)
    st,co,ct,lease,delivered,server_now,remaining=row
    assert st=="CLAIMED" and co==owner and ct==token
    assert count==0 and delivered is None

    mark(args.schema,"github","F0_CLAIMED_AND_CRASHED",{
        "owner":owner,
        "token":token,
        "lease_expires_at":lease.isoformat(),
        "server_now":server_now.isoformat(),
        "remaining_seconds":float(remaining),
        "runner_name":os.environ.get("RUNNER_NAME"),
        "github_run_id":os.environ.get("GITHUB_RUN_ID"),
    })
    print("F0_GITHUB_CLAIM_COMMITTED=PASS",flush=True)
    print("F0_GITHUB_CRASH_BEFORE_LEDGER_APPEND=PASS",flush=True)

    # Strong F1: wait until Mac owns recovery claim, but has NOT finalized.
    wait_mark(args.schema,"mac","F0_RECOVERY_OWNED",args.timeout)

    row,count=state(args.schema,args.outbox_id,args.event_id)
    st,current_owner,current_token,lease,delivered,server_now,remaining=row
    assert st=="CLAIMED", row
    assert current_owner != owner
    assert current_token != token
    assert float(remaining) > 0
    assert count==0
    assert delivered is None
    print("F1_ACTIVE_RECOVERY_OWNER_OBSERVED=PASS",flush=True)

    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND claim_owner=%s
                      AND claim_token=%s
                      AND lease_expires_at>now()
                    RETURNING outbox_id
                """).format(q(args.schema,"outbox")),
                (args.outbox_id,owner,token),
            )
            stale=cur.fetchall()

    if stale:
        raise SystemExit("stale GitHub owner finalized active Mac recovery claim")

    row,count=state(args.schema,args.outbox_id,args.event_id)
    assert row[0]=="CLAIMED"
    assert row[1]==current_owner
    assert row[2]==current_token
    assert count==0

    mark(args.schema,"github","F1_STALE_OWNER_REJECTED",{
        "old_owner":owner,
        "old_token":token,
        "current_owner":current_owner,
        "stale_finalize_rowcount":0,
        "status_at_rejection":row[0],
        "ledger_count_at_rejection":count,
    })
    print("F1_STALE_FINALIZE_ROWCOUNT=0",flush=True)
    print("F1_CROSS_HOST_STALE_OWNER_FENCING=PASS",flush=True)

    wait_mark(args.schema,"mac","F0_RECOVERY_DELIVERED",args.timeout)
    row,count=state(args.schema,args.outbox_id,args.event_id)
    assert row[0]=="DELIVERED" and count==1
    print("GITHUB_FINAL_DELIVERY_OBSERVED=PASS",flush=True)
    print("GITHUB_PHASE1_DONE=PASS",flush=True)

def mac(args):
    print("MAC_HOST_READY=PASS",flush=True)
    wait_mark(args.schema,"github","F0_CLAIMED_AND_CRASHED",args.timeout)

    row,count=state(args.schema,args.outbox_id,args.event_id)
    st,old_owner,old_token,lease,delivered,server_now,remaining=row
    assert st=="CLAIMED" and count==0 and delivered is None
    remaining=float(remaining)
    print("F0_LEASE_REMAINING_SECONDS =",round(remaining,3),flush=True)

    if remaining < args.min_early_window:
        print("HARNESS_TIMING_INVALID=YES",flush=True)
        print("REASON=INSUFFICIENT_LIVE_LEASE_WINDOW_FOR_EARLY_RECOVERY_ASSERTION",flush=True)
        raise SystemExit(73)

    recovery_owner="MAC:"+platform.node()
    recovery_token="MAC-"+uuid.uuid4().hex

    # Early recovery must fail while DB server says lease is live.
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET claim_owner=%s,claim_token=%s,
                        lease_expires_at=now()+(%s*interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND lease_expires_at<=now()
                    RETURNING outbox_id
                """).format(q(args.schema,"outbox")),
                (recovery_owner,recovery_token,args.recovery_lease_seconds,args.outbox_id),
            )
            early=cur.fetchall()
    if early:
        raise SystemExit("true invariant failure: recovery succeeded while DB lease was live")
    print("F0_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS",flush=True)

    # Recover only after PostgreSQL considers lease expired.
    end=time.time()+args.timeout
    recovered=False
    while time.time()<end:
        with db() as c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                        UPDATE {}
                        SET claim_owner=%s,claim_token=%s,
                            lease_expires_at=now()+(%s*interval '1 second'),
                            updated_at=now()
                        WHERE outbox_id=%s
                          AND status='CLAIMED'
                          AND lease_expires_at<=now()
                        RETURNING outbox_id
                    """).format(q(args.schema,"outbox")),
                    (recovery_owner,recovery_token,args.recovery_lease_seconds,args.outbox_id),
                )
                rows=cur.fetchall()
        if rows:
            recovered=True
            break
        time.sleep(1)
    if not recovered:
        raise TimeoutError("Mac could not recover after lease expiry")

    row,count=state(args.schema,args.outbox_id,args.event_id)
    assert row[0]=="CLAIMED"
    assert row[1]==recovery_owner and row[2]==recovery_token
    assert float(row[6]) > 0
    assert count==0

    mark(args.schema,"mac","F0_RECOVERY_OWNED",{
        "recovery_owner":recovery_owner,
        "recovery_token":recovery_token,
        "lease_expires_at":row[3].isoformat(),
        "server_now":row[5].isoformat(),
        "remaining_seconds":float(row[6]),
    })
    print("F0_EXPIRED_CLAIM_RECOVERY=PASS",flush=True)

    # Do not append/finalize until stale GitHub owner has been fenced.
    wait_mark(args.schema,"github","F1_STALE_OWNER_REJECTED",args.timeout)
    print("F1_STALE_OWNER_REJECTION_OBSERVED=PASS",flush=True)

    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (event_id,outbox_id,owner,claim_token,payload)
                    SELECT %s,%s,%s,%s,%s::jsonb
                    WHERE EXISTS (
                      SELECT 1 FROM {}
                      WHERE outbox_id=%s
                        AND status='CLAIMED'
                        AND claim_owner=%s
                        AND claim_token=%s
                        AND lease_expires_at>now()
                    )
                    ON CONFLICT(event_id) DO NOTHING
                    RETURNING event_id
                """).format(q(args.schema,"ledger"),q(args.schema,"outbox")),
                (args.event_id,args.outbox_id,recovery_owner,recovery_token,
                 json.dumps({"phase":"V1.9","faults":["F0","F1"]}),
                 args.outbox_id,recovery_owner,recovery_token),
            )
            ins=cur.fetchall()
            if len(ins)!=1:
                raise SystemExit(f"expected one ledger insert, got {len(ins)}")

            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND claim_owner=%s
                      AND claim_token=%s
                      AND lease_expires_at>now()
                    RETURNING outbox_id
                """).format(q(args.schema,"outbox")),
                (args.outbox_id,recovery_owner,recovery_token),
            )
            fin=cur.fetchall()
            if len(fin)!=1:
                raise SystemExit(f"expected one finalize, got {len(fin)}")

    row,count=state(args.schema,args.outbox_id,args.event_id)
    assert row[0]=="DELIVERED" and count==1
    mark(args.schema,"mac","F0_RECOVERY_DELIVERED",{
        "final_status":row[0],"ledger_count":count,
        "recovery_owner":recovery_owner,
    })
    print("F0_CROSS_HOST_CLAIM_OWNER_CRASH_RECOVERY=PASS",flush=True)
    print("F1_CROSS_HOST_STALE_OWNER_FENCING=PASS",flush=True)
    print("SINGLE_DELIVERY_AFTER_RECOVERY=PASS",flush=True)
    print("TEST_LEDGER_EXACTLY_ONCE=PASS",flush=True)
    print("PHASE1_F0_F1_FINAL_INVARIANT=PASS",flush=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--mode",choices=["mac","github"],required=True)
    ap.add_argument("--schema",required=True)
    ap.add_argument("--outbox-id",required=True)
    ap.add_argument("--event-id",required=True)
    ap.add_argument("--lease-seconds",type=int,default=45)
    ap.add_argument("--recovery-lease-seconds",type=int,default=45)
    ap.add_argument("--min-early-window",type=int,default=15)
    ap.add_argument("--timeout",type=int,default=360)
    args=ap.parse_args()
    github(args) if args.mode=="github" else mac(args)

if __name__=="__main__":
    main()

