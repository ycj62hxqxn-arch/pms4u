#!/usr/bin/env python3
import argparse, json, os, platform, time, uuid
import multiprocessing as mp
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

def mark(schema, host, kind, payload=None):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {} (host_id,kind,payload)
                    VALUES (%s,%s,%s::jsonb)
                    ON CONFLICT(host_id,kind)
                    DO UPDATE SET payload=EXCLUDED.payload,created_at=now()
                """).format(q(schema,"marks")),
                (host,kind,json.dumps(payload or {})),
            )

def get_mark(schema, host, kind):
    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT payload,created_at FROM {} WHERE host_id=%s AND kind=%s")
                .format(q(schema,"marks")),
                (host,kind),
            )
            return cur.fetchone()

def wait_mark(schema, host, kind, timeout):
    end=time.time()+timeout
    while time.time()<end:
        r=get_mark(schema,host,kind)
        if r:
            return r
        time.sleep(0.5)
    raise TimeoutError(f"timeout waiting for {host}/{kind}")

def row_state(schema,outbox_id,event_id):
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
            cnt=cur.fetchone()[0]
    return row,cnt

# ---------------- F4 ----------------

def f4_github(args):
    owner=f"GITHUB-F4:{os.environ.get('GITHUB_RUN_ID','unknown')}"
    token="GHF4-"+uuid.uuid4().hex

    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='CLAIMED',claim_owner=%s,claim_token=%s,
                        lease_expires_at=now()+(%s*interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s AND status='PENDING'
                    RETURNING lease_expires_at,now(),
                              EXTRACT(EPOCH FROM (lease_expires_at-now()))
                """).format(q(args.schema,"outbox")),
                (owner,token,args.lease_seconds,args.f4_outbox),
            )
            got=cur.fetchone()
            if not got:
                raise SystemExit("F4 GitHub could not claim")

    lease,server_now,remaining=got
    mark(args.schema,"github","F4_CLAIMED_BEFORE_DISCONNECT",{
        "owner":owner,"token":token,
        "lease_expires_at":lease.isoformat(),
        "server_now":server_now.isoformat(),
        "remaining_seconds":float(remaining),
        "disconnect_seconds":args.disconnect_seconds,
    })
    print("F4_GITHUB_CLAIM_COMMITTED=PASS",flush=True)

    # Controlled client-side DB unavailability: no DB operations in this interval.
    print("F4_GITHUB_CLIENT_DB_DISCONNECT_BEGIN=PASS",flush=True)
    time.sleep(args.disconnect_seconds)
    print("F4_GITHUB_CLIENT_DB_RECONNECT_BEGIN=PASS",flush=True)

    # Mac should have recovered/delivered while this client was offline.
    wait_mark(args.schema,"mac","F4_RECOVERY_DELIVERED",args.timeout)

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
                (args.f4_outbox,owner,token),
            )
            stale=cur.fetchall()

    if stale:
        raise SystemExit("F4 stale reconnecting owner unexpectedly finalized")

    row,cnt=row_state(args.schema,args.f4_outbox,args.f4_event)
    assert row[0]=="DELIVERED" and cnt==1

    mark(args.schema,"github","F4_RECONNECT_STALE_REJECTED",{
        "stale_finalize_rowcount":0,
        "final_status":row[0],
        "ledger_count":cnt,
    })
    print("F4_STALE_FINALIZE_AFTER_RECONNECT_ROWCOUNT=0",flush=True)
    print("F4_STALE_OWNER_AFTER_RECONNECT_FENCED=PASS",flush=True)

def f4_mac(args):
    wait_mark(args.schema,"github","F4_CLAIMED_BEFORE_DISCONNECT",args.timeout)
    row,cnt=row_state(args.schema,args.f4_outbox,args.f4_event)
    remaining=float(row[6])
    print("F4_LEASE_REMAINING_SECONDS =",round(remaining,3),flush=True)
    if remaining<args.min_early_window:
        print("HARNESS_TIMING_INVALID=YES",flush=True)
        raise SystemExit(73)
    assert row[0]=="CLAIMED" and cnt==0

    owner="MAC-F4:"+platform.node()
    token="MACF4-"+uuid.uuid4().hex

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
                (owner,token,args.recovery_lease_seconds,args.f4_outbox),
            )
            early=cur.fetchall()
    if early:
        raise SystemExit("F4 recovery succeeded while lease live")
    print("F4_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS",flush=True)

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
                    (owner,token,args.recovery_lease_seconds,args.f4_outbox),
                )
                rows=cur.fetchall()
        if rows:
            recovered=True
            break
        time.sleep(1)
    if not recovered:
        raise TimeoutError("F4 Mac recovery timeout")
    print("F4_EXPIRED_CLAIM_RECOVERY=PASS",flush=True)

    with db() as c:
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                    VALUES(%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING
                    RETURNING event_id
                """).format(q(args.schema,"ledger")),
                (args.f4_event,args.f4_outbox,owner,token,
                 json.dumps({"phase":"V1.9","fault":"F4"})),
            )
            ins=cur.fetchall()
            if len(ins)!=1:
                raise SystemExit("F4 expected one ledger insert")
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED'
                      AND claim_owner=%s AND claim_token=%s
                      AND lease_expires_at>now()
                    RETURNING outbox_id
                """).format(q(args.schema,"outbox")),
                (args.f4_outbox,owner,token),
            )
            fin=cur.fetchall()
            if len(fin)!=1:
                raise SystemExit("F4 expected one finalize")

    row,cnt=row_state(args.schema,args.f4_outbox,args.f4_event)
    assert row[0]=="DELIVERED" and cnt==1
    mark(args.schema,"mac","F4_RECOVERY_DELIVERED",{"final_status":row[0],"ledger_count":cnt})
    print("F4_CROSS_HOST_CLIENT_DB_DISCONNECTION_RECOVERY=PASS",flush=True)
    wait_mark(args.schema,"github","F4_RECONNECT_STALE_REJECTED",args.timeout)
    print("F4_FINAL_INVARIANT=PASS",flush=True)

# ---------------- F5 ----------------

def claim_contender(schema,outbox_id,lease_seconds,host,idx,queue):
    owner=f"{host}-CLAIM-{idx}-{os.getpid()}"
    token=f"{host}-C-{idx}-{uuid.uuid4().hex}"
    try:
        c=db(); c.autocommit=False
        with c.cursor() as cur:
            cur.execute(
                sql.SQL("""
                    UPDATE {}
                    SET status='CLAIMED',claim_owner=%s,claim_token=%s,
                        lease_expires_at=now()+(%s*interval '1 second'),
                        updated_at=now()
                    WHERE outbox_id=%s AND status='PENDING'
                    RETURNING outbox_id
                """).format(q(schema,"outbox")),
                (owner,token,lease_seconds,outbox_id),
            )
            won=bool(cur.fetchone())
        c.commit(); c.close()
        if won:
            queue.put({"won":1,"owner":owner,"token":token,"idx":idx})
            # winner terminates immediately after durable claim commit
            os._exit(97)
        queue.put({"won":0,"idx":idx})
    except BaseException as e:
        queue.put({"won":0,"idx":idx,"error":repr(e)})
        raise

def run_claim_contenders(args,host):
    procs=[]; queue=mp.Queue()
    for i in range(args.contenders):
        p=mp.Process(target=claim_contender,args=(
            args.schema,args.f5_outbox,args.lease_seconds,host,i,queue
        ))
        p.start(); procs.append(p)
    for p in procs:
        p.join()
    results=[]
    deadline=time.time()+5
    while len(results)<args.contenders and time.time()<deadline:
        try: results.append(queue.get(timeout=0.2))
        except Exception: pass
    winners=[r for r in results if r.get("won")==1]
    return results,winners,[p.exitcode for p in procs]

def recovery_contender(schema,outbox_id,event_id,lease_seconds,host,idx,queue):
    owner=f"{host}-REC-{idx}-{os.getpid()}"
    token=f"{host}-R-{idx}-{uuid.uuid4().hex}"
    try:
        c=db(); c.autocommit=False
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
                """).format(q(schema,"outbox")),
                (owner,token,lease_seconds,outbox_id),
            )
            won=bool(cur.fetchone())
            if won:
                cur.execute(
                    sql.SQL("""
                        INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                        VALUES(%s,%s,%s,%s,%s::jsonb)
                        ON CONFLICT(event_id) DO NOTHING
                        RETURNING event_id
                    """).format(q(schema,"ledger")),
                    (event_id,outbox_id,owner,token,
                     json.dumps({"phase":"V1.9","fault":"F5","winner":host})),
                )
                inserted=cur.fetchall()
                if len(inserted)!=1:
                    raise RuntimeError("F5 recovery winner failed unique ledger insert")
                cur.execute(
                    sql.SQL("""
                        UPDATE {}
                        SET status='DELIVERED',delivered_at=now(),updated_at=now()
                        WHERE outbox_id=%s AND status='CLAIMED'
                          AND claim_owner=%s AND claim_token=%s
                          AND lease_expires_at>now()
                        RETURNING outbox_id
                    """).format(q(schema,"outbox")),
                    (outbox_id,owner,token),
                )
                fin=cur.fetchall()
                if len(fin)!=1:
                    raise RuntimeError("F5 recovery winner failed finalize")
        c.commit(); c.close()
        queue.put({"won":1 if won else 0,"owner":owner if won else None,"idx":idx})
    except BaseException as e:
        queue.put({"won":0,"idx":idx,"error":repr(e)})
        raise

def run_recovery_contenders(args,host):
    procs=[]; queue=mp.Queue()
    for i in range(args.contenders):
        p=mp.Process(target=recovery_contender,args=(
            args.schema,args.f5_outbox,args.f5_event,
            args.recovery_lease_seconds,host,i,queue
        ))
        p.start(); procs.append(p)
    for p in procs:
        p.join()
    results=[]
    deadline=time.time()+5
    while len(results)<args.contenders and time.time()<deadline:
        try: results.append(queue.get(timeout=0.2))
        except Exception: pass
    winners=[r for r in results if r.get("won")==1]
    return results,winners,[p.exitcode for p in procs]

def f5_host(args,host,is_mac):
    mark(args.schema,host,"F5_CLAIM_READY",{"contenders":args.contenders})
    if is_mac:
        wait_mark(args.schema,"github","F5_CLAIM_READY",args.timeout)
        mark(args.schema,"coord","F5_GO_CLAIM",{})
    else:
        wait_mark(args.schema,"mac","F5_CLAIM_READY",args.timeout)
    wait_mark(args.schema,"coord","F5_GO_CLAIM",args.timeout)

    results,winners,exitcodes=run_claim_contenders(args,host.upper())
    mark(args.schema,host,"F5_CLAIM_RESULTS",{
        "winner_count":len(winners),"winners":winners,"exitcodes":exitcodes,
        "result_count":len(results)
    })
    print(f"F5_{host.upper()}_INITIAL_WINNERS =",len(winners),flush=True)

    # Mac validates the cross-host initial contention and waits for lease expiry.
    if is_mac:
        gh=wait_mark(args.schema,"github","F5_CLAIM_RESULTS",args.timeout)[0]
        me=get_mark(args.schema,"mac","F5_CLAIM_RESULTS")[0]
        total=int(gh["winner_count"])+int(me["winner_count"])
        print("F5_TOTAL_INITIAL_CLAIM_WINNERS =",total,flush=True)
        if total!=1:
            raise SystemExit(f"F5 expected exactly one initial claim winner, got {total}")

        row,cnt=row_state(args.schema,args.f5_outbox,args.f5_event)
        assert row[0]=="CLAIMED" and cnt==0
        remaining=float(row[6])
        print("F5_WINNING_CLAIM_LEASE_REMAINING_SECONDS =",round(remaining,3),flush=True)
        if remaining<args.min_early_window:
            print("HARNESS_TIMING_INVALID=YES",flush=True)
            raise SystemExit(73)
        print("F5_CROSS_HOST_SINGLE_INITIAL_CLAIM_WINNER=PASS",flush=True)

        # Early recovery probe must fail.
        probe_owner="MAC-F5-EARLY-PROBE"
        probe_token="PROBE-"+uuid.uuid4().hex
        with db() as c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""
                        UPDATE {}
                        SET claim_owner=%s,claim_token=%s,
                            lease_expires_at=now()+(%s*interval '1 second')
                        WHERE outbox_id=%s AND status='CLAIMED'
                          AND lease_expires_at<=now()
                        RETURNING outbox_id
                    """).format(q(args.schema,"outbox")),
                    (probe_owner,probe_token,args.recovery_lease_seconds,args.f5_outbox),
                )
                early=cur.fetchall()
        if early:
            raise SystemExit("F5 early recovery succeeded while winner lease live")
        print("F5_NO_RECOVERY_BEFORE_WINNER_LEASE_EXPIRY=PASS",flush=True)

        # Wait for DB-server expiry.
        end=time.time()+args.timeout
        while time.time()<end:
            row,_=row_state(args.schema,args.f5_outbox,args.f5_event)
            if float(row[6])<=0:
                break
            time.sleep(1)
        else:
            raise TimeoutError("F5 winning lease did not expire")
        mark(args.schema,"coord","F5_GO_RECOVERY",{})

    wait_mark(args.schema,"coord","F5_GO_RECOVERY",args.timeout)
    rresults,rwinners,rexitcodes=run_recovery_contenders(args,host.upper())
    mark(args.schema,host,"F5_RECOVERY_RESULTS",{
        "winner_count":len(rwinners),"winners":rwinners,"exitcodes":rexitcodes,
        "result_count":len(rresults)
    })
    print(f"F5_{host.upper()}_RECOVERY_WINNERS =",len(rwinners),flush=True)

    if is_mac:
        gh=wait_mark(args.schema,"github","F5_RECOVERY_RESULTS",args.timeout)[0]
        me=get_mark(args.schema,"mac","F5_RECOVERY_RESULTS")[0]
        total=int(gh["winner_count"])+int(me["winner_count"])
        print("F5_TOTAL_RECOVERY_WINNERS =",total,flush=True)
        if total!=1:
            raise SystemExit(f"F5 expected exactly one recovery winner, got {total}")
        row,cnt=row_state(args.schema,args.f5_outbox,args.f5_event)
        assert row[0]=="DELIVERED" and cnt==1
        print("F5_CROSS_HOST_SINGLE_RECOVERY_WINNER=PASS",flush=True)
        print("F5_WINNER_TERMINATION_RECOVERY=PASS",flush=True)
        print("F5_SINGLE_DELIVERY_AFTER_WINNER_TERMINATION=PASS",flush=True)
        print("F5_TEST_LEDGER_EXACTLY_ONCE=PASS",flush=True)
        mark(args.schema,"mac","F5_FINAL_PASS",{"ledger_count":cnt,"status":row[0]})
    else:
        wait_mark(args.schema,"mac","F5_FINAL_PASS",args.timeout)
        row,cnt=row_state(args.schema,args.f5_outbox,args.f5_event)
        assert row[0]=="DELIVERED" and cnt==1
        print("GITHUB_F5_FINAL_PASS_OBSERVED=PASS",flush=True)

def github(args):
    print("GITHUB_HOST_READY=PASS",flush=True)
    f4_github(args)
    print("F4_GITHUB_COMPLETE=PASS",flush=True)
    f5_host(args,"github",False)
    print("GITHUB_PHASE3_DONE=PASS",flush=True)

def mac(args):
    print("MAC_HOST_READY=PASS",flush=True)
    f4_mac(args)
    print("F4_MAC_COMPLETE=PASS",flush=True)
    f5_host(args,"mac",True)
    print("PHASE3_F4_F5_FINAL_INVARIANT=PASS",flush=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--mode",choices=["mac","github"],required=True)
    ap.add_argument("--schema",required=True)
    ap.add_argument("--f4-outbox",required=True)
    ap.add_argument("--f4-event",required=True)
    ap.add_argument("--f5-outbox",required=True)
    ap.add_argument("--f5-event",required=True)
    ap.add_argument("--lease-seconds",type=int,default=45)
    ap.add_argument("--recovery-lease-seconds",type=int,default=45)
    ap.add_argument("--min-early-window",type=int,default=15)
    ap.add_argument("--disconnect-seconds",type=int,default=55)
    ap.add_argument("--contenders",type=int,default=8)
    ap.add_argument("--timeout",type=int,default=420)
    args=ap.parse_args()
    github(args) if args.mode=="github" else mac(args)

if __name__=="__main__":
    main()

