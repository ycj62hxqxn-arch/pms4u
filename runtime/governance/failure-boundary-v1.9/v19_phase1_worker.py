#!/usr/bin/env python3
import argparse, json, os, platform, sys, time, uuid
from pathlib import Path
from urllib.parse import urlparse
import psycopg2
from psycopg2 import sql

def conn():
    return psycopg2.connect(
        os.environ["SUPABASE_SESSION_POOLER_URI"],
        sslmode="require",
        connect_timeout=15,
    )

def qname(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def mark(schema, host_id, kind, level="F0F1", payload=None):
    payload = payload or {}
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (host_id, kind, level, payload)
                    VALUES (%s,%s,%s,%s::jsonb)
                    ON CONFLICT (host_id,kind,level)
                    DO UPDATE SET payload=EXCLUDED.payload, created_at=now()
                """).format(qname(schema, "marks")),
                (host_id, kind, level, json.dumps(payload)),
            )

def get_mark(schema, host_id, kind, level="F0F1"):
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT payload, created_at FROM {} WHERE host_id=%s AND kind=%s AND level=%s")
                .format(qname(schema, "marks")),
                (host_id, kind, level),
            )
            r = cur.fetchone()
            return r

def wait_mark(schema, host_id, kind, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        r = get_mark(schema, host_id, kind)
        if r:
            return r
        time.sleep(1)
    raise TimeoutError(f"Timeout waiting for {host_id}/{kind}")

def read_state(schema, outbox_id, event_id):
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    SELECT status, claim_owner, claim_token,
                           lease_expires_at, delivered_at
                    FROM {}
                    WHERE outbox_id=%s
                """).format(qname(schema, "outbox")),
                (outbox_id,),
            )
            outbox = cur.fetchone()

            cur.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE event_id=%s")
                .format(qname(schema, "ledger")),
                (event_id,),
            )
            ledger_count = cur.fetchone()[0]
    return outbox, ledger_count

def github_claim_child(schema, outbox_id, owner, token, lease_seconds):
    c = conn()
    c.autocommit = False
    try:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='CLAIMED',
                        claim_owner=%s,
                        claim_token=%s,
                        lease_expires_at=now() + (%s * interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status='PENDING'
                    RETURNING outbox_id, claim_token, lease_expires_at
                """).format(qname(schema, "outbox")),
                (owner, token, lease_seconds, outbox_id),
            )
            row = cur.fetchone()
            if not row:
                c.rollback()
                os._exit(41)
        c.commit()
        # crash boundary: claim committed, no ledger append/finalize
        os._exit(99)
    finally:
        try:
            c.close()
        except Exception:
            pass

def github_mode(args):
    schema = args.schema
    owner = f"GITHUB:{os.environ.get('GITHUB_RUN_ID','unknown')}:{os.environ.get('GITHUB_RUN_ATTEMPT','1')}"
    token = "GH-" + uuid.uuid4().hex
    print("GITHUB_HOST_READY=PASS", flush=True)
    print("GITHUB_OWNER =", owner, flush=True)
    print("GITHUB_CLAIM_TOKEN =", token, flush=True)

    pid = os.fork()
    if pid == 0:
        github_claim_child(schema, args.outbox_id, owner, token, args.lease_seconds)

    _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    print("GITHUB_CRASH_CHILD_EXIT_CODE =", code, flush=True)
    if code != 99:
        raise SystemExit(f"Expected crash-child exit 99, got {code}")

    outbox, ledger_count = read_state(schema, args.outbox_id, args.event_id)
    if not outbox:
        raise SystemExit("Outbox row missing after claim")
    st, claim_owner, claim_token, lease_expires_at, delivered_at = outbox
    assert st == "CLAIMED", outbox
    assert claim_owner == owner, outbox
    assert claim_token == token, outbox
    assert ledger_count == 0, ledger_count
    assert delivered_at is None, delivered_at

    mark(schema, "github", "F0_CLAIMED_AND_CRASHED", payload={
        "owner": owner,
        "token": token,
        "child_exit_code": code,
        "lease_seconds": args.lease_seconds,
        "platform": platform.platform(),
        "runner_name": os.environ.get("RUNNER_NAME"),
        "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
    })
    print("F0_GITHUB_CLAIM_COMMITTED=PASS", flush=True)
    print("F0_GITHUB_CRASH_BEFORE_LEDGER_APPEND=PASS", flush=True)

    wait_mark(schema, "mac", "F0_RECOVERY_DELIVERED", timeout=args.timeout)

    # F1 stale-owner finalization attempt using the old token.
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='DELIVERED',
                        delivered_at=COALESCE(delivered_at, now()),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND claim_owner=%s
                      AND claim_token=%s
                      AND lease_expires_at > now()
                    RETURNING outbox_id
                """).format(qname(schema, "outbox")),
                (args.outbox_id, owner, token),
            )
            stale_rows = cur.fetchall()

    if stale_rows:
        raise SystemExit("F1 stale owner unexpectedly finalized the row")

    outbox, ledger_count = read_state(schema, args.outbox_id, args.event_id)
    st, claim_owner, claim_token, lease_expires_at, delivered_at = outbox
    assert st == "DELIVERED", outbox
    assert ledger_count == 1, ledger_count

    mark(schema, "github", "F1_STALE_OWNER_REJECTED", payload={
        "old_owner": owner,
        "old_token": token,
        "stale_finalize_rowcount": 0,
        "final_status": st,
        "ledger_count": ledger_count,
    })
    print("F1_STALE_FINALIZE_ROWCOUNT=0", flush=True)
    print("F1_CROSS_HOST_STALE_OWNER_FENCING=PASS", flush=True)

    mark(schema, "github", "DONE")
    print("GITHUB_PHASE1_DONE=PASS", flush=True)

def mac_mode(args):
    schema = args.schema
    print("MAC_HOST_READY=PASS", flush=True)
    wait_mark(schema, "github", "F0_CLAIMED_AND_CRASHED", timeout=args.timeout)
    gh = get_mark(schema, "github", "F0_CLAIMED_AND_CRASHED")[0]
    old_owner = gh["owner"]
    old_token = gh["token"]
    print("GITHUB_F0_CRASH_OBSERVED=PASS", flush=True)

    outbox, ledger_count = read_state(schema, args.outbox_id, args.event_id)
    st, owner, token, lease_expires_at, delivered_at = outbox
    assert st == "CLAIMED", outbox
    assert owner == old_owner, outbox
    assert token == old_token, outbox
    assert ledger_count == 0, ledger_count

    # Prove recovery cannot happen while lease is live.
    recovery_owner = "MAC:" + platform.node()
    recovery_token = "MAC-" + uuid.uuid4().hex
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET claim_owner=%s,
                        claim_token=%s,
                        lease_expires_at=now() + (%s * interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND lease_expires_at <= now()
                    RETURNING outbox_id
                """).format(qname(schema, "outbox")),
                (recovery_owner, recovery_token, args.recovery_lease_seconds, args.outbox_id),
            )
            early = cur.fetchall()
    if early:
        raise SystemExit("Recovery was possible before lease expiry")
    print("F0_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS", flush=True)

    # Wait until expired, then recover atomically.
    deadline = time.time() + args.timeout
    recovered = False
    while time.time() < deadline:
        with conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                        UPDATE {}
                        SET claim_owner=%s,
                            claim_token=%s,
                            lease_expires_at=now() + (%s * interval '1 second'),
                            updated_at=now()
                        WHERE outbox_id=%s
                          AND status='CLAIMED'
                          AND lease_expires_at <= now()
                        RETURNING outbox_id
                    """).format(qname(schema, "outbox")),
                    (recovery_owner, recovery_token, args.recovery_lease_seconds, args.outbox_id),
                )
                rows = cur.fetchall()
        if rows:
            recovered = True
            break
        time.sleep(1)

    if not recovered:
        raise TimeoutError("Mac could not recover expired GitHub claim")

    print("F0_EXPIRED_CLAIM_RECOVERY=PASS", flush=True)

    # Append exactly once under the recovered token, then finalize only if still owner.
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (event_id, outbox_id, owner, claim_token, payload)
                    SELECT %s, %s, %s, %s, %s::jsonb
                    WHERE EXISTS (
                        SELECT 1 FROM {}
                        WHERE outbox_id=%s
                          AND status='CLAIMED'
                          AND claim_owner=%s
                          AND claim_token=%s
                          AND lease_expires_at > now()
                    )
                    ON CONFLICT (event_id) DO NOTHING
                    RETURNING event_id
                """).format(qname(schema, "ledger"), qname(schema, "outbox")),
                (
                    args.event_id, args.outbox_id, recovery_owner, recovery_token,
                    json.dumps({"phase":"V1.9","fault":"F0","source":"mac-recovery"}),
                    args.outbox_id, recovery_owner, recovery_token
                ),
            )
            inserted = cur.fetchall()
            if len(inserted) != 1:
                raise SystemExit(f"Expected exactly one ledger insert, got {len(inserted)}")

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
                      AND lease_expires_at > now()
                    RETURNING outbox_id
                """).format(qname(schema, "outbox")),
                (args.outbox_id, recovery_owner, recovery_token),
            )
            finalized = cur.fetchall()
            if len(finalized) != 1:
                raise SystemExit(f"Expected exactly one finalize, got {len(finalized)}")

    outbox, ledger_count = read_state(schema, args.outbox_id, args.event_id)
    st, owner, token, lease_expires_at, delivered_at = outbox
    assert st == "DELIVERED", outbox
    assert owner == recovery_owner, outbox
    assert token == recovery_token, outbox
    assert delivered_at is not None
    assert ledger_count == 1

    mark(schema, "mac", "F0_RECOVERY_DELIVERED", payload={
        "recovery_owner": recovery_owner,
        "recovery_token": recovery_token,
        "final_status": st,
        "ledger_count": ledger_count,
    })
    print("F0_CROSS_HOST_CLAIM_OWNER_CRASH_RECOVERY=PASS", flush=True)
    print("SINGLE_DELIVERY_AFTER_RECOVERY=PASS", flush=True)
    print("TEST_LEDGER_EXACTLY_ONCE=PASS", flush=True)

    wait_mark(schema, "github", "F1_STALE_OWNER_REJECTED", timeout=args.timeout)
    print("GITHUB_F1_STALE_REJECTION_OBSERVED=PASS", flush=True)

    # Final invariant verification.
    outbox, ledger_count = read_state(schema, args.outbox_id, args.event_id)
    st, owner, token, lease_expires_at, delivered_at = outbox
    assert st == "DELIVERED", outbox
    assert ledger_count == 1

    print("F1_CROSS_HOST_STALE_OWNER_FENCING=PASS", flush=True)
    print("PHASE1_F0_F1_FINAL_INVARIANT=PASS", flush=True)

    mark(schema, "mac", "DONE")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["mac","github"], required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--outbox-id", required=True)
    ap.add_argument("--event-id", required=True)
    ap.add_argument("--lease-seconds", type=int, default=8)
    ap.add_argument("--recovery-lease-seconds", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()
    if args.mode == "github":
        github_mode(args)
    else:
        mac_mode(args)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

