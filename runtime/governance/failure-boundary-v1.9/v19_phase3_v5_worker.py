#!/usr/bin/env python3
import argparse, json, os, platform, time, uuid, multiprocessing as mp
import psycopg2
from psycopg2 import sql

def db():
    return psycopg2.connect(os.environ["SUPABASE_SESSION_POOLER_URI"], sslmode="require", connect_timeout=15)

def q(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def mark(schema, host, kind, payload=None):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                INSERT INTO {}(host_id,kind,payload)
                VALUES(%s,%s,%s::jsonb)
                ON CONFLICT(host_id,kind)
                DO UPDATE SET payload=EXCLUDED.payload, created_at=now()
                """).format(q(schema,"marks")),
                (host,kind,json.dumps(payload or {}))
            )

def get_mark(schema, host, kind):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT payload,created_at FROM {} WHERE host_id=%s AND kind=%s")
                .format(q(schema,"marks")),
                (host,kind)
            )
            return cur.fetchone()

def wait_mark(schema, host, kind, timeout):
    end=time.time()+timeout
    while time.time()<end:
        r=get_mark(schema,host,kind)
        if r: return r
        time.sleep(0.5)
    raise TimeoutError(f"timeout waiting for {host}/{kind}")

def state(schema,outbox,event):
    with db() as c:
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

# ---------- F4 ----------

def f4_github(a):
    owner=f"GITHUB-F4:{os.environ.get('GITHUB_RUN_ID','unknown')}"
    token="GHF4-"+uuid.uuid4().hex
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                UPDATE {} SET status='CLAIMED',claim_owner=%s,claim_token=%s,
                  lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                WHERE outbox_id=%s AND status='PENDING'
                RETURNING lease_expires_at,now(),EXTRACT(EPOCH FROM (lease_expires_at-now()))
                """).format(q(a.schema,"outbox")),
                (owner,token,a.lease_seconds,a.f4_outbox)
            )
            got=cur.fetchone()
            if not got: raise SystemExit("F4 claim failed")
    lease,server_now,remaining=got
    mark(a.schema,"github","F4_CLAIMED_BEFORE_DISCONNECT",{
        "owner":owner,"token":token,"lease_expires_at":lease.isoformat(),
        "server_now":server_now.isoformat(),"remaining_seconds":float(remaining)
    })
    print("F4_GITHUB_CLAIM_COMMITTED=PASS",flush=True)
    time.sleep(a.disconnect_seconds)
    wait_mark(a.schema,"mac","F4_RECOVERY_DELIVERED",a.timeout)
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                WHERE outbox_id=%s AND status='CLAIMED'
                  AND claim_owner=%s AND claim_token=%s AND lease_expires_at>now()
                RETURNING outbox_id
                """).format(q(a.schema,"outbox")),
                (a.f4_outbox,owner,token)
            )
            stale=cur.fetchall()
    if stale: raise SystemExit("F4 stale reconnect finalize succeeded")
    row,cnt=state(a.schema,a.f4_outbox,a.f4_event)
    assert row[0]=="DELIVERED" and cnt==1
    mark(a.schema,"github","F4_RECONNECT_STALE_REJECTED",{"rowcount":0})
    print("F4_STALE_OWNER_AFTER_RECONNECT_FENCED=PASS",flush=True)

def f4_mac(a):
    wait_mark(a.schema,"github","F4_CLAIMED_BEFORE_DISCONNECT",a.timeout)
    row,cnt=state(a.schema,a.f4_outbox,a.f4_event)
    rem=float(row[6]); print("F4_LEASE_REMAINING_SECONDS =",round(rem,3),flush=True)
    if rem<a.min_early_window: raise SystemExit(73)
    assert row[0]=="CLAIMED" and cnt==0
    owner="MAC-F4:"+platform.node(); token="MACF4-"+uuid.uuid4().hex
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                UPDATE {} SET claim_owner=%s,claim_token=%s,
                  lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                RETURNING outbox_id
                """).format(q(a.schema,"outbox")),
                (owner,token,a.recovery_lease_seconds,a.f4_outbox)
            )
            early=cur.fetchall()
    if early: raise SystemExit("F4 early recovery succeeded")
    print("F4_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS",flush=True)
    end=time.time()+a.timeout
    while time.time()<end:
        with db() as c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                    UPDATE {} SET claim_owner=%s,claim_token=%s,
                      lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                    RETURNING outbox_id
                    """).format(q(a.schema,"outbox")),
                    (owner,token,a.recovery_lease_seconds,a.f4_outbox)
                )
                rows=cur.fetchall()
        if rows: break
        time.sleep(1)
    else: raise TimeoutError("F4 recovery timeout")
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                VALUES(%s,%s,%s,%s,%s::jsonb) RETURNING event_id""").format(q(a.schema,"ledger")),
                (a.f4_event,a.f4_outbox,owner,token,json.dumps({"fault":"F4"}))
            )
            assert cur.fetchone()
            cur.execute(
                sql.SQL("""UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                WHERE outbox_id=%s AND status='CLAIMED' AND claim_owner=%s AND claim_token=%s
                  AND lease_expires_at>now() RETURNING outbox_id""").format(q(a.schema,"outbox")),
                (a.f4_outbox,owner,token)
            )
            assert cur.fetchone()
    mark(a.schema,"mac","F4_RECOVERY_DELIVERED",{})
    wait_mark(a.schema,"github","F4_RECONNECT_STALE_REJECTED",a.timeout)
    print("F4_CROSS_HOST_CLIENT_DB_DISCONNECTION_RECOVERY=PASS",flush=True)

# ---------- F5 ----------

def claim_child(schema,outbox,lease,host,idx,diag):
    owner=f"{host}-CLAIM-{idx}-{os.getpid()}"
    token=f"{host}-C-{idx}-{uuid.uuid4().hex}"
    c=db(); c.autocommit=False
    try:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                UPDATE {} SET status='CLAIMED',claim_owner=%s,claim_token=%s,
                  lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                WHERE outbox_id=%s AND status='PENDING' RETURNING outbox_id
                """).format(q(schema,"outbox")),
                (owner,token,lease,outbox)
            )
            won=bool(cur.fetchone())
        c.commit()
        if won:
            # diagnostic queue is non-authoritative
            try:
                diag.put_nowait({"won":1,"owner":owner,"idx":idx})
            except Exception:
                pass
            os._exit(97)
        else:
            try: diag.put_nowait({"won":0,"idx":idx})
            except Exception: pass
    finally:
        try: c.close()
        except Exception: pass

def run_claim_children(a,host):
    diag=mp.Queue(); ps=[]
    for i in range(a.contenders):
        p=mp.Process(target=claim_child,args=(a.schema,a.f5_outbox,a.lease_seconds,host,i,diag))
        p.start(); ps.append(p)
    for p in ps: p.join()
    results=[]
    end=time.time()+2
    while time.time()<end:
        try: results.append(diag.get_nowait())
        except Exception: break
    return [p.exitcode for p in ps],results

def recovery_child(schema,outbox,event,lease,host,idx,diag):
    owner=f"{host}-REC-{idx}-{os.getpid()}"
    token=f"{host}-R-{idx}-{uuid.uuid4().hex}"
    c=db(); c.autocommit=False
    try:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                UPDATE {} SET claim_owner=%s,claim_token=%s,
                  lease_expires_at=now()+(%s*interval '1 second'),updated_at=now()
                WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                RETURNING outbox_id
                """).format(q(schema,"outbox")),
                (owner,token,lease,outbox)
            )
            won=bool(cur.fetchone())
            if won:
                cur.execute(
                    sql.SQL("""INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                    VALUES(%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING RETURNING event_id""").format(q(schema,"ledger")),
                    (event,outbox,owner,token,json.dumps({"fault":"F5","winner":host}))
                )
                if len(cur.fetchall())!=1: raise RuntimeError("ledger insert failed")
                cur.execute(
                    sql.SQL("""UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED' AND claim_owner=%s AND claim_token=%s
                      AND lease_expires_at>now() RETURNING outbox_id""").format(q(schema,"outbox")),
                    (outbox,owner,token)
                )
                if len(cur.fetchall())!=1: raise RuntimeError("finalize failed")
                # durable recovery winner evidence in same transaction
                cur.execute(
                    sql.SQL("""INSERT INTO {}(host_id,kind,payload)
                    VALUES(%s,%s,%s::jsonb)
                    ON CONFLICT(host_id,kind) DO UPDATE SET payload=EXCLUDED.payload,created_at=now()
                    """).format(q(schema,"marks")),
                    (host.lower(),"F5_DURABLE_RECOVERY_WINNER",
                     json.dumps({"owner":owner,"token":token,"idx":idx}))
                )
        c.commit()
        try: diag.put_nowait({"won":1 if won else 0,"idx":idx})
        except Exception: pass
    finally:
        try: c.close()
        except Exception: pass

def run_recovery_children(a,host):
    diag=mp.Queue(); ps=[]
    for i in range(a.contenders):
        p=mp.Process(target=recovery_child,args=(a.schema,a.f5_outbox,a.f5_event,a.recovery_lease_seconds,host,i,diag))
        p.start(); ps.append(p)
    for p in ps: p.join()
    return [p.exitcode for p in ps]

def f5(a,host,is_mac):
    mark(a.schema,host,"F5_CLAIM_READY",{"contenders":a.contenders})
    if is_mac:
        wait_mark(a.schema,"github","F5_CLAIM_READY",a.timeout)
        mark(a.schema,"coord","F5_GO_CLAIM",{})
    else:
        wait_mark(a.schema,"mac","F5_CLAIM_READY",a.timeout)
    wait_mark(a.schema,"coord","F5_GO_CLAIM",a.timeout)

    exits,diag=run_claim_children(a,host.upper())
    mark(a.schema,host,"F5_CLAIM_CHILD_EXITS",{"exitcodes":exits,"diagnostic_queue":diag})
    print(f"F5_{host.upper()}_EXIT97_COUNT =",sum(1 for x in exits if x==97),flush=True)

    if is_mac:
        gh=wait_mark(a.schema,"github","F5_CLAIM_CHILD_EXITS",a.timeout)[0]
        me=get_mark(a.schema,"mac","F5_CLAIM_CHILD_EXITS")[0]
        all_exits=list(gh["exitcodes"])+list(me["exitcodes"])
        exit97=sum(1 for x in all_exits if x==97)
        row,cnt=state(a.schema,a.f5_outbox,a.f5_event)
        if row[0]!="CLAIMED" or cnt!=0:
            raise SystemExit("F5 durable state not CLAIMED/ledger0 after initial race")
        owner=row[1]
        owner_host="github" if owner.startswith("GITHUB-CLAIM-") else ("mac" if owner.startswith("MAC-CLAIM-") else "unknown")
        print("F5_DURABLE_INITIAL_OWNER =",owner,flush=True)
        print("F5_TOTAL_EXIT97 =",exit97,flush=True)
        if exit97!=1: raise SystemExit(f"expected exactly one exit97, got {exit97}")
        expected_host="github" if any(x==97 for x in gh["exitcodes"]) else "mac"
        if owner_host!=expected_host:
            raise SystemExit(f"durable owner host {owner_host} != exit97 host {expected_host}")
        rem=float(row[6])
        if rem<a.min_early_window: raise SystemExit(73)
        print("F5_DURABLE_SINGLE_INITIAL_CLAIM_WINNER=PASS",flush=True)
        print("F5_WINNER_TERMINATION_EXIT97_CORRELATED=PASS",flush=True)

        # no early recovery
        with db() as c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""UPDATE {} SET claim_owner='EARLY',claim_token='EARLY'
                    WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                    RETURNING outbox_id""").format(q(a.schema,"outbox")),
                    (a.f5_outbox,)
                )
                if cur.fetchall(): raise SystemExit("F5 early recovery succeeded")
        print("F5_NO_RECOVERY_BEFORE_WINNER_LEASE_EXPIRY=PASS",flush=True)

        end=time.time()+a.timeout
        while time.time()<end:
            row,_=state(a.schema,a.f5_outbox,a.f5_event)
            if float(row[6])<=0: break
            time.sleep(1)
        else: raise TimeoutError("F5 lease expiry timeout")
        mark(a.schema,"coord","F5_GO_RECOVERY",{})

    wait_mark(a.schema,"coord","F5_GO_RECOVERY",a.timeout)
    rexits=run_recovery_children(a,host.upper())
    mark(a.schema,host,"F5_RECOVERY_CHILD_EXITS",{"exitcodes":rexits})

    if is_mac:
        wait_mark(a.schema,"github","F5_RECOVERY_CHILD_EXITS",a.timeout)
        row,cnt=state(a.schema,a.f5_outbox,a.f5_event)
        assert row[0]=="DELIVERED" and cnt==1
        gm=get_mark(a.schema,"github","F5_DURABLE_RECOVERY_WINNER")
        mm=get_mark(a.schema,"mac","F5_DURABLE_RECOVERY_WINNER")
        durable_winners=int(gm is not None)+int(mm is not None)
        print("F5_DURABLE_RECOVERY_WINNER_COUNT =",durable_winners,flush=True)
        if durable_winners!=1:
            raise SystemExit(f"expected one durable recovery winner, got {durable_winners}")
        print("F5_DURABLE_SINGLE_RECOVERY_WINNER=PASS",flush=True)
        print("F5_WINNER_TERMINATION_RECOVERY=PASS",flush=True)
        print("F5_SINGLE_DELIVERY_AFTER_WINNER_TERMINATION=PASS",flush=True)
        print("F5_TEST_LEDGER_EXACTLY_ONCE=PASS",flush=True)
        mark(a.schema,"mac","F5_FINAL_PASS",{"status":row[0],"ledger_count":cnt})
    else:
        wait_mark(a.schema,"mac","F5_FINAL_PASS",a.timeout)
        print("GITHUB_F5_FINAL_PASS_OBSERVED=PASS",flush=True)

def github(a):
    print("GITHUB_HOST_READY=PASS",flush=True)
    f4_github(a)
    print("F4_GITHUB_COMPLETE=PASS",flush=True)
    f5(a,"github",False)
    print("GITHUB_PHASE3_V5_DONE=PASS",flush=True)

def mac(a):
    print("MAC_HOST_READY=PASS",flush=True)
    f4_mac(a)
    print("F4_MAC_COMPLETE=PASS",flush=True)
    f5(a,"mac",True)
    print("PHASE3_V5_F4_F5_FINAL_INVARIANT=PASS",flush=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--mode",choices=["mac","github"],required=True)
    ap.add_argument("--schema",required=True)
    ap.add_argument("--f4-outbox",required=True); ap.add_argument("--f4-event",required=True)
    ap.add_argument("--f5-outbox",required=True); ap.add_argument("--f5-event",required=True)
    ap.add_argument("--lease-seconds",type=int,default=45)
    ap.add_argument("--recovery-lease-seconds",type=int,default=45)
    ap.add_argument("--min-early-window",type=int,default=15)
    ap.add_argument("--disconnect-seconds",type=int,default=55)
    ap.add_argument("--contenders",type=int,default=8)
    ap.add_argument("--timeout",type=int,default=420)
    a=ap.parse_args()
    github(a) if a.mode=="github" else mac(a)

if __name__=="__main__":
    main()

