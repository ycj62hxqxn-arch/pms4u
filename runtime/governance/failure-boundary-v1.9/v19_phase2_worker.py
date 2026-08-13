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
    end = time.time() + timeout
    while time.time() < end:
        r = get_mark(schema, host_id, kind)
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
                """).format(q(schema, "outbox")),
                (outbox_id,),
            )
            outbox = cur.fetchone()

            cur.execute(
                sql.SQL("""
                    SELECT count(*),min(outbox_id),min(owner),min(claim_token)
                    FROM {} WHERE event_id=%s
                """).format(q(schema, "ledger")),
                (event_id,),
            )
            ledger = cur.fetchone()
    return outbox, ledger

def post_append_crash_child(args, owner, token):
    c = db()
    c.autocommit = False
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
                    WHERE outbox_id=%s
                      AND status='PENDING'
                    RETURNING outbox_id
                """).format(q(args.schema, "outbox")),
                (owner, token, args.lease_seconds, args.outbox_id),
            )
            if not cur.fetchone():
                c.rollback()
                os._exit(41)

            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (event_id,outbox_id,owner,claim_token,payload)
                    VALUES (%s,%s,%s,%s,%s::jsonb)
                    RETURNING event_id
                """).format(q(args.schema, "ledger")),
                (
                    args.event_id,
                    args.outbox_id,
                    owner,
                    token,
                    json.dumps({"phase":"V1.9","fault":"F2","source":"github"}),
                ),
            )
            if not cur.fetchone():
                c.rollback()
                os._exit(42)

        # Claim + append are durable together. Finalize is intentionally absent.
        c.commit()
        os._exit(98)
    finally:
        try:
            c.close()
        except Exception:
            pass

def github(args):
    owner = f"GITHUB:{os.environ.get('GITHUB_RUN_ID','unknown')}:{os.environ.get('GITHUB_RUN_ATTEMPT','1')}"
    token = "GH-" + uuid.uuid4().hex
    print("GITHUB_HOST_READY=PASS", flush=True)

    pid = os.fork()
    if pid == 0:
        post_append_crash_child(args, owner, token)

    _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    print("GITHUB_POST_APPEND_CRASH_CHILD_EXIT_CODE =", code, flush=True)
    if code != 98:
        raise SystemExit(f"expected post-append crash exit 98, got {code}")

    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    st, co, ct, lease, delivered, server_now, remaining = outbox
    count, ledger_outbox, ledger_owner, ledger_token = ledger

    assert st == "CLAIMED", outbox
    assert co == owner and ct == token, outbox
    assert delivered is None
    assert count == 1, ledger
    assert ledger_outbox == args.outbox_id
    assert ledger_owner == owner and ledger_token == token

    mark(args.schema, "github", "F2_APPENDED_AND_CRASHED", {
        "owner": owner,
        "token": token,
        "lease_expires_at": lease.isoformat(),
        "server_now": server_now.isoformat(),
        "remaining_seconds": float(remaining),
        "ledger_count": count,
        "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "runner_name": os.environ.get("RUNNER_NAME"),
    })

    print("F2_GITHUB_CLAIM_AND_APPEND_COMMITTED=PASS", flush=True)
    print("F2_GITHUB_CRASH_BEFORE_FINALIZE=PASS", flush=True)

    # Wait until Mac recovered and finalized.
    wait_mark(args.schema, "mac", "F2_RECOVERY_DELIVERED", args.timeout)

    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    assert outbox[0] == "DELIVERED"
    assert ledger[0] == 1

    # F3 replay: a delivered row must not be reacquired.
    replay_owner = owner + ":REPLAY"
    replay_token = "REPLAY-" + uuid.uuid4().hex

    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='CLAIMED',
                        claim_owner=%s,
                        claim_token=%s,
                        lease_expires_at=now()+(%s*interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s
                      AND status IN ('PENDING','CLAIMED')
                      AND (status='PENDING' OR lease_expires_at<=now())
                    RETURNING outbox_id
                """).format(q(args.schema, "outbox")),
                (replay_owner, replay_token, args.recovery_lease_seconds, args.outbox_id),
            )
            reacquire = cur.fetchall()

    if reacquire:
        raise SystemExit("F3 replay unexpectedly reacquired DELIVERED row")

    # F3 duplicate append must be idempotent.
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (event_id,outbox_id,owner,claim_token,payload)
                    VALUES (%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING
                    RETURNING event_id
                """).format(q(args.schema, "ledger")),
                (
                    args.event_id,
                    args.outbox_id,
                    replay_owner,
                    replay_token,
                    json.dumps({"phase":"V1.9","fault":"F3","source":"github-replay"}),
                ),
            )
            duplicate = cur.fetchall()

    if duplicate:
        raise SystemExit("F3 duplicate event_id append unexpectedly inserted")

    # Old/stale finalization also must not mutate delivered state.
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s
                      AND status='CLAIMED'
                      AND claim_owner=%s
                      AND claim_token=%s
                      AND lease_expires_at>now()
                    RETURNING outbox_id
                """).format(q(args.schema, "outbox")),
                (args.outbox_id, owner, token),
            )
            stale_finalize = cur.fetchall()

    if stale_finalize:
        raise SystemExit("F3 stale finalize unexpectedly mutated row")

    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    assert outbox[0] == "DELIVERED"
    assert ledger[0] == 1

    mark(args.schema, "github", "F3_REPLAY_REJECTED", {
        "reacquire_rowcount": 0,
        "duplicate_append_rowcount": 0,
        "stale_finalize_rowcount": 0,
        "final_status": outbox[0],
        "ledger_count": ledger[0],
    })

    print("F3_REACQUIRE_ROWCOUNT=0", flush=True)
    print("F3_DUPLICATE_APPEND_ROWCOUNT=0", flush=True)
    print("F3_STALE_FINALIZE_ROWCOUNT=0", flush=True)
    print("F3_CROSS_HOST_REPLAY_PROTECTION=PASS", flush=True)
    print("GITHUB_PHASE2_DONE=PASS", flush=True)

def mac(args):
    print("MAC_HOST_READY=PASS", flush=True)
    wait_mark(args.schema, "github", "F2_APPENDED_AND_CRASHED", args.timeout)

    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    st, old_owner, old_token, lease, delivered, server_now, remaining = outbox
    count, ledger_outbox, ledger_owner, ledger_token = ledger

    assert st == "CLAIMED"
    assert delivered is None
    assert count == 1
    assert ledger_outbox == args.outbox_id
    assert ledger_owner == old_owner
    assert ledger_token == old_token

    remaining = float(remaining)
    print("F2_LEASE_REMAINING_SECONDS =", round(remaining, 3), flush=True)
    if remaining < args.min_early_window:
        print("HARNESS_TIMING_INVALID=YES", flush=True)
        print("REASON=INSUFFICIENT_LIVE_LEASE_WINDOW_FOR_F2_EARLY_RECOVERY_ASSERTION", flush=True)
        raise SystemExit(73)

    recovery_owner = "MAC:" + platform.node()
    recovery_token = "MAC-" + uuid.uuid4().hex

    # Must not recover while original lease is live.
    with db() as c:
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
                """).format(q(args.schema, "outbox")),
                (recovery_owner, recovery_token, args.recovery_lease_seconds, args.outbox_id),
            )
            early = cur.fetchall()

    if early:
        raise SystemExit("true invariant failure: F2 recovery succeeded while DB lease was live")

    print("F2_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS", flush=True)

    # Wait for expiry then atomically recover.
    end = time.time() + args.timeout
    recovered = False
    while time.time() < end:
        with db() as c:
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
                    """).format(q(args.schema, "outbox")),
                    (recovery_owner, recovery_token, args.recovery_lease_seconds, args.outbox_id),
                )
                rows = cur.fetchall()
        if rows:
            recovered = True
            break
        time.sleep(1)

    if not recovered:
        raise TimeoutError("Mac could not recover F2 claim after lease expiry")

    print("F2_EXPIRED_CLAIM_RECOVERY=PASS", flush=True)

    # Existing event must be verified before idempotent replay/finalize.
    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    assert outbox[0] == "CLAIMED"
    assert outbox[1] == recovery_owner and outbox[2] == recovery_token
    assert float(outbox[6]) > 0
    assert ledger[0] == 1
    assert ledger[1] == args.outbox_id
    assert ledger[2] == old_owner
    assert ledger[3] == old_token

    # Recovery path attempts the same event_id; must insert zero rows.
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (event_id,outbox_id,owner,claim_token,payload)
                    VALUES (%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING
                    RETURNING event_id
                """).format(q(args.schema, "ledger")),
                (
                    args.event_id,
                    args.outbox_id,
                    recovery_owner,
                    recovery_token,
                    json.dumps({"phase":"V1.9","fault":"F2","source":"mac-recovery-replay"}),
                ),
            )
            replay_insert = cur.fetchall()

    if replay_insert:
        raise SystemExit("F2 recovery duplicate event unexpectedly inserted")

    print("F2_RECOVERY_DUPLICATE_APPEND_ROWCOUNT=0", flush=True)
    print("POST_APPEND_LEDGER_IDEMPOTENCY=PASS", flush=True)

    # Finalize under the recovered live claim.
    with db() as c:
        with c.cursor() as cur:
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
                """).format(q(args.schema, "outbox")),
                (args.outbox_id, recovery_owner, recovery_token),
            )
            finalized = cur.fetchall()

    if len(finalized) != 1:
        raise SystemExit(f"expected exactly one recovered finalize, got {len(finalized)}")

    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    assert outbox[0] == "DELIVERED"
    assert ledger[0] == 1

    mark(args.schema, "mac", "F2_RECOVERY_DELIVERED", {
        "recovery_owner": recovery_owner,
        "recovery_token": recovery_token,
        "final_status": outbox[0],
        "ledger_count": ledger[0],
        "duplicate_append_rowcount": 0,
    })

    print("F2_CROSS_HOST_POST_APPEND_RECOVERY=PASS", flush=True)
    print("SINGLE_DELIVERY_AFTER_POST_APPEND_RECOVERY=PASS", flush=True)
    print("TEST_LEDGER_EXACTLY_ONCE=PASS", flush=True)

    # Wait for GitHub's F3 replay proof.
    wait_mark(args.schema, "github", "F3_REPLAY_REJECTED", args.timeout)

    outbox, ledger = state(args.schema, args.outbox_id, args.event_id)
    assert outbox[0] == "DELIVERED"
    assert ledger[0] == 1

    print("F3_CROSS_HOST_REPLAY_PROTECTION=PASS", flush=True)
    print("PHASE2_F2_F3_FINAL_INVARIANT=PASS", flush=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["mac","github"], required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--outbox-id", required=True)
    ap.add_argument("--event-id", required=True)
    ap.add_argument("--lease-seconds", type=int, default=45)
    ap.add_argument("--recovery-lease-seconds", type=int, default=45)
    ap.add_argument("--min-early-window", type=int, default=15)
    ap.add_argument("--timeout", type=int, default=360)
    args = ap.parse_args()
    github(args) if args.mode == "github" else mac(args)

if __name__ == "__main__":
    main()

