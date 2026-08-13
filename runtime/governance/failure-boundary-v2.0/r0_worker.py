#!/usr/bin/env python3
import argparse, json, os, time, uuid
import psycopg2
from psycopg2 import sql

def conn_from_env(name):
    return psycopg2.connect(
        os.environ[name],
        sslmode="require",
        connect_timeout=12,
        keepalives=1,
        keepalives_idle=10,
        keepalives_interval=5,
        keepalives_count=3,
    )

def q(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def mark(control_env, schema, host, kind, payload=None):
    c = conn_from_env(control_env)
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
                    (host,kind,json.dumps(payload or {}))
                )
    finally:
        c.close()

def get_mark(control_env, schema, host, kind):
    c = conn_from_env(control_env)
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT payload,created_at FROM {} WHERE host_id=%s AND kind=%s")
                    .format(q(schema,"marks")),
                    (host,kind)
                )
                return cur.fetchone()
    finally:
        c.close()

def wait_mark(control_env, schema, host, kind, timeout):
    end=time.time()+timeout
    while time.time()<end:
        r=get_mark(control_env,schema,host,kind)
        if r: return r
        time.sleep(0.5)
    raise TimeoutError(f"timeout waiting for {host}/{kind}")

def state(control_env, schema, outbox, event):
    c=conn_from_env(control_env)
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    SELECT status,claim_owner,claim_token,lease_expires_at,delivered_at,
                           now(),EXTRACT(EPOCH FROM (lease_expires_at-now()))
                    FROM {} WHERE outbox_id=%s
                    """).format(q(schema,"outbox")),
                    (outbox,)
                )
                row=cur.fetchone()
                cur.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE event_id=%s")
                    .format(q(schema,"ledger")),
                    (event,)
                )
                cnt=cur.fetchone()[0]
                return row,cnt
    finally:
        c.close()

def mac_subject_claim(a):
    owner="MAC-PARTITIONED-"+uuid.uuid4().hex[:12]
    token="MAC-TOKEN-"+uuid.uuid4().hex
    c=conn_from_env("SUBJECT_DATABASE_URL")
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    UPDATE {} SET status='CLAIMED',claim_owner=%s,claim_token=%s,
                      lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                    WHERE outbox_id=%s AND status='PENDING'
                    RETURNING claim_owner,claim_token,lease_expires_at,now(),
                              EXTRACT(EPOCH FROM (lease_expires_at-now()))
                    """).format(q(a.schema,"outbox")),
                    (owner,token,a.lease_seconds,a.outbox)
                )
                got=cur.fetchone()
                if not got:
                    raise SystemExit("MAC subject failed to claim")
    finally:
        c.close()

    owner,token,lease,now,remaining=got
    mark("CONTROL_DATABASE_URL",a.schema,"mac","R0_SUBJECT_CLAIMED",{
        "owner":owner,"token":token,
        "lease_expires_at":lease.isoformat(),
        "server_now":now.isoformat(),
        "remaining_seconds":float(remaining)
    })
    print("R0_MAC_SUBJECT_CLAIM_COMMITTED=PASS", flush=True)
    return owner,token

def mac_stale_finalize(a, owner, token):
    c=conn_from_env("SUBJECT_DATABASE_URL")
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED'
                      AND claim_owner=%s AND claim_token=%s AND lease_expires_at>now()
                    RETURNING outbox_id
                    """).format(q(a.schema,"outbox")),
                    (a.outbox,owner,token)
                )
                rows=cur.fetchall()
    finally:
        c.close()

    if rows:
        raise SystemExit("stale partitioned owner unexpectedly finalized")
    print("R0_STALE_FINALIZE_ROWCOUNT=0", flush=True)
    print("R0_STALE_PARTITIONED_OWNER_FENCED_AFTER_HEAL=PASS", flush=True)

def github_recover(a):
    print("GITHUB_R0_READY=PASS", flush=True)
    wait_mark("CONTROL_DATABASE_URL",a.schema,"mac","R0_SUBJECT_CLAIMED",a.timeout)

    row,cnt=state("CONTROL_DATABASE_URL",a.schema,a.outbox,a.event)
    remaining=float(row[6])
    print("R0_GITHUB_LEASE_REMAINING_SECONDS =",round(remaining,3),flush=True)
    if remaining < a.min_early_window:
        print("HARNESS_TIMING_INVALID=YES",flush=True)
        raise SystemExit(73)
    if row[0]!="CLAIMED" or cnt!=0:
        raise SystemExit("unexpected initial state")

    owner="GITHUB-RECOVER-"+uuid.uuid4().hex[:12]
    token="GITHUB-REC-TOKEN-"+uuid.uuid4().hex

    c=conn_from_env("CONTROL_DATABASE_URL")
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    UPDATE {} SET claim_owner=%s,claim_token=%s,
                      lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                    RETURNING outbox_id
                    """).format(q(a.schema,"outbox")),
                    (owner,token,a.recovery_lease_seconds,a.outbox)
                )
                early=cur.fetchall()
    finally:
        c.close()

    if early:
        raise SystemExit("recovery succeeded before lease expiry")
    print("R0_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS",flush=True)

    end=time.time()+a.timeout
    recovered=False
    while time.time()<end:
        c=conn_from_env("CONTROL_DATABASE_URL")
        try:
            with c:
                with c.cursor() as cur:
                    cur.execute(
                        sql.SQL("""
                        UPDATE {} SET claim_owner=%s,claim_token=%s,
                          lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                        WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                        RETURNING outbox_id
                        """).format(q(a.schema,"outbox")),
                        (owner,token,a.recovery_lease_seconds,a.outbox)
                    )
                    rows=cur.fetchall()
        finally:
            c.close()

        if rows:
            recovered=True
            break
        time.sleep(1)

    if not recovered:
        raise TimeoutError("GitHub recovery timeout")

    c=conn_from_env("CONTROL_DATABASE_URL")
    try:
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                    VALUES(%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING RETURNING event_id""").format(q(a.schema,"ledger")),
                    (a.event,a.outbox,owner,token,json.dumps({"phase":"V2.0","fault":"R0_PROXY_PATH_PARTITION"}))
                )
                ins=cur.fetchall()
                if len(ins)!=1:
                    raise SystemExit("expected one ledger insert")
                cur.execute(
                    sql.SQL("""UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED'
                      AND claim_owner=%s AND claim_token=%s AND lease_expires_at>now()
                    RETURNING outbox_id""").format(q(a.schema,"outbox")),
                    (a.outbox,owner,token)
                )
                fin=cur.fetchall()
                if len(fin)!=1:
                    raise SystemExit("expected one finalize")
    finally:
        c.close()

    row,cnt=state("CONTROL_DATABASE_URL",a.schema,a.outbox,a.event)
    if row[0]!="DELIVERED" or cnt!=1:
        raise SystemExit("final invariant invalid")

    mark("CONTROL_DATABASE_URL",a.schema,"github","R0_RECOVERY_DELIVERED",{
        "status":row[0],"ledger_count":cnt,"owner":owner
    })
    print("R0_HEALTHY_HOST_RECOVERY_AFTER_LEASE_EXPIRY=PASS",flush=True)
    print("R0_SINGLE_DELIVERY_AFTER_PATH_PARTITION=PASS",flush=True)
    print("R0_TEST_LEDGER_EXACTLY_ONCE=PASS",flush=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--mode",choices=["mac-claim","mac-stale-finalize","github-recover"],required=True)
    ap.add_argument("--schema",required=True)
    ap.add_argument("--outbox",required=True)
    ap.add_argument("--event",required=True)
    ap.add_argument("--lease-seconds",type=int,default=45)
    ap.add_argument("--recovery-lease-seconds",type=int,default=45)
    ap.add_argument("--min-early-window",type=int,default=15)
    ap.add_argument("--timeout",type=int,default=420)
    ap.add_argument("--owner")
    ap.add_argument("--token")
    a=ap.parse_args()

    if a.mode=="mac-claim":
        owner,token=mac_subject_claim(a)
        print("R0_MAC_OWNER="+owner,flush=True)
        print("R0_MAC_TOKEN="+token,flush=True)
    elif a.mode=="mac-stale-finalize":
        if not a.owner or not a.token:
            raise SystemExit("--owner/--token required")
        mac_stale_finalize(a,a.owner,a.token)
    else:
        github_recover(a)

if __name__=="__main__":
    main()

