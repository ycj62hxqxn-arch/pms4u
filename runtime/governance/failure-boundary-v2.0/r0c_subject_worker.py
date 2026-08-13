#!/usr/bin/env python3
import argparse, json, os, time, uuid
import psycopg2
from psycopg2 import sql

def db():
    return psycopg2.connect(
        os.environ["DATABASE_URL"],
        sslmode="require",
        connect_timeout=12,
        keepalives=1,
        keepalives_idle=10,
        keepalives_interval=5,
        keepalives_count=3,
    )

def q(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def claim(a):
    owner = "DOCKER-SUBJECT-" + uuid.uuid4().hex[:12]
    token = "DOCKER-TOKEN-" + uuid.uuid4().hex

    c = db()
    try:
        with c:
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
                    RETURNING claim_owner,claim_token,lease_expires_at,now(),
                              EXTRACT(EPOCH FROM (lease_expires_at-now()))
                    """).format(q(a.schema,"outbox")),
                    (owner, token, a.lease_seconds, a.outbox),
                )
                row = cur.fetchone()
                if not row:
                    raise SystemExit("subject claim failed")
    finally:
        c.close()

    owner, token, lease, server_now, remaining = row
    print("R0C_SUBJECT_CLAIM_COMMITTED=PASS")
    print("R0C_SUBJECT_OWNER=" + owner)
    print("R0C_SUBJECT_TOKEN=" + token)
    print("R0C_LEASE_EXPIRES_AT=" + lease.isoformat())
    print("R0C_SERVER_NOW=" + server_now.isoformat())
    print("R0C_LEASE_REMAINING_SECONDS=" + str(float(remaining)))

def stale_finalize(a):
    if not a.owner or not a.token:
        raise SystemExit("--owner and --token required")

    c = db()
    try:
        with c:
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
                    """).format(q(a.schema,"outbox")),
                    (a.outbox, a.owner, a.token),
                )
                rows = cur.fetchall()
    finally:
        c.close()

    print("R0C_STALE_FINALIZE_ROWCOUNT=" + str(len(rows)))
    if rows:
        raise SystemExit("stale owner unexpectedly finalized")
    print("R0C_STALE_OWNER_FENCED_AFTER_NETWORK_HEAL=PASS")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["claim","stale-finalize"], required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--outbox", required=True)
    ap.add_argument("--lease-seconds", type=int, default=90)
    ap.add_argument("--owner")
    ap.add_argument("--token")
    a = ap.parse_args()

    if a.mode == "claim":
        claim(a)
    else:
        stale_finalize(a)

if __name__ == "__main__":
    main()

