#!/usr/bin/env python3
import argparse, json, os, time, uuid
import psycopg2
from psycopg2 import sql

def db():
    return psycopg2.connect(
        os.environ["CONTROL_DATABASE_URL"],
        sslmode="require",
        connect_timeout=12,
        keepalives=1,
        keepalives_idle=10,
        keepalives_interval=5,
        keepalives_count=3,
    )

def q(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def mark(schema, host, kind, payload=None):
    c=db()
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    INSERT INTO {}(host_id,kind,payload)
                    VALUES(%s,%s,%s::jsonb)
                    ON CONFLICT(host_id,kind)
                    DO UPDATE SET payload=EXCLUDED.payload,created_at=now()
                    """).format(q(schema,"marks")),
                    (host,kind,json.dumps(payload or {})),
                )
    finally:
        c.close()

def get_mark(schema, host, kind):
    c=db()
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT payload,created_at FROM {} WHERE host_id=%s AND kind=%s")
                    .format(q(schema,"marks")),
                    (host,kind),
                )
                return cur.fetchone()
    finally:
        c.close()

def wait_mark(schema, host, kind, timeout):
    end=time.time()+timeout
    while time.time()<end:
        r=get_mark(schema,host,kind)
        if r:
            return r
        time.sleep(0.5)
    raise TimeoutError(f"timeout waiting for {host}/{kind}")

def state(a):
    c=db()
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    SELECT status,claim_owner,claim_token,lease_expires_at,delivered_at,
                           now(),EXTRACT(EPOCH FROM (lease_expires_at-now()))
                    FROM {} WHERE outbox_id=%s
                    """).format(q(a.schema,"outbox")),
                    (a.outbox,),
                )
                row=cur.fetchone()
                cur.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE event_id=%s")
                    .format(q(a.schema,"ledger")),
                    (a.event,),
                )
                cnt=cur.fetchone()[0]
                return row,cnt
    finally:
        c.close()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--schema",required=True)
    ap.add_argument("--outbox",required=True)
    ap.add_argument("--event",required=True)
    ap.add_argument("--recovery-lease-seconds",type=int,default=60)
    ap.add_argument("--min-early-window",type=int,default=20)
    ap.add_argument("--timeout",type=int,default=600)
    a=ap.parse_args()

    print("GITHUB_R0C_READY=PASS",flush=True)
    wait_mark(a.schema,"mac","R0C_CONTAINER_PARTITIONED",a.timeout)

    row,cnt=state(a)
    remaining=float(row[6])
    print("R0C_GITHUB_LEASE_REMAINING_SECONDS =",round(remaining,3),flush=True)

    if remaining < a.min_early_window:
        print("HARNESS_TIMING_INVALID=YES",flush=True)
        raise SystemExit(73)

    if row[0]!="CLAIMED" or cnt!=0:
        raise SystemExit("unexpected initial state")

    owner="GITHUB-R0C-RECOVER-"+uuid.uuid4().hex[:12]
    token="GITHUB-R0C-TOKEN-"+uuid.uuid4().hex

    c=db()
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    UPDATE {}
                    SET claim_owner=%s,
                        claim_token=%s,
                        lease_expires_at=now()+(%s*interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND lease_expires_at<=now()
                    RETURNING outbox_id
                    """).format(q(a.schema,"outbox")),
                    (owner,token,a.recovery_lease_seconds,a.outbox),
                )
                early=cur.fetchall()
    finally:
        c.close()

    if early:
        raise SystemExit("recovery succeeded before lease expiry")
    print("R0C_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS",flush=True)

    recovered=False
    end=time.time()+a.timeout
    while time.time()<end:
        c=db()
        try:
            with c:
                with c.cursor() as cur:
                    cur.execute(
                        sql.SQL("""
                        UPDATE {}
                        SET claim_owner=%s,
                            claim_token=%s,
                            lease_expires_at=now()+(%s*interval '1 second'),
                            updated_at=now()
                        WHERE outbox_id=%s
                          AND status='CLAIMED'
                          AND lease_expires_at<=now()
                        RETURNING outbox_id
                        """).format(q(a.schema,"outbox")),
                        (owner,token,a.recovery_lease_seconds,a.outbox),
                    )
                    rows=cur.fetchall()
        finally:
            c.close()

        if rows:
            recovered=True
            break
        time.sleep(1)

    if not recovered:
        raise TimeoutError("R0C GitHub recovery timeout")

    c=db()
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                    VALUES(%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING
                    RETURNING event_id
                    """).format(q(a.schema,"ledger")),
                    (
                        a.event,a.outbox,owner,token,
                        json.dumps({"phase":"V2.0","fault":"R0C_DOCKER_NETWORK_PARTITION"}),
                    ),
                )
                ins=cur.fetchall()
                if len(ins)!=1:
                    raise SystemExit("expected one ledger insert")

                cur.execute(
                    sql.SQL("""
                    UPDATE {}
                    SET status='DELIVERED',
                        delivered_at=now(),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND claim_owner=%s
                      AND claim_token=%s
                      AND lease_expires_at>now()
                    RETURNING outbox_id
                    """).format(q(a.schema,"outbox")),
                    (a.outbox,owner,token),
                )
                fin=cur.fetchall()
                if len(fin)!=1:
                    raise SystemExit("expected one finalize")
    finally:
        c.close()

    row,cnt=state(a)
    if row[0]!="DELIVERED" or cnt!=1:
        raise SystemExit("final invariant invalid")

    mark(a.schema,"github","R0C_RECOVERY_DELIVERED",{
        "status":row[0],"ledger_count":cnt,"owner":owner
    })

    print("R0C_HEALTHY_HOST_RECOVERY_AFTER_LEASE_EXPIRY=PASS",flush=True)
    print("R0C_SINGLE_DELIVERY_AFTER_CONTAINER_PARTITION=PASS",flush=True)
    print("R0C_TEST_LEDGER_EXACTLY_ONCE=PASS",flush=True)

if __name__=="__main__":
    main()

