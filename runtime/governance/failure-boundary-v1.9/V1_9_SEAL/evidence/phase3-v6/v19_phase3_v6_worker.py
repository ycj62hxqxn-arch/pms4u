#!/usr/bin/env python3
import argparse, json, os, platform, time, uuid, multiprocessing as mp
import psycopg2
from psycopg2 import sql
from psycopg2 import OperationalError, InterfaceError

RETRYABLE = (OperationalError, InterfaceError)

def connect():
    return psycopg2.connect(
        os.environ["SUPABASE_SESSION_POOLER_URI"],
        sslmode="require",
        connect_timeout=12,
        keepalives=1,
        keepalives_idle=10,
        keepalives_interval=5,
        keepalives_count=3,
    )

def q(schema, table):
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))

def transport_record(schema, host, operation, attempt, error):
    payload = {
        "operation": operation,
        "attempt": attempt,
        "error_type": type(error).__name__,
        "error": str(error)[:700],
        "ts_epoch": time.time(),
    }
    # Best effort only; never recurse through resilient_mark here.
    try:
        c = connect()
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
                        (host, f"TRANSPORT_{operation}_{attempt}", json.dumps(payload))
                    )
        finally:
            try: c.close()
            except Exception: pass
    except Exception:
        pass

def resilient_call(schema, host, operation, fn, attempts=12, base_sleep=0.75):
    last = None
    for i in range(1, attempts + 1):
        c = None
        try:
            c = connect()
            result = fn(c)
            try: c.close()
            except Exception: pass
            if i > 1:
                try:
                    resilient_mark(schema, host, f"TRANSPORT_RECOVERED_{operation}", {"attempt": i}, attempts=3)
                except Exception:
                    pass
            return result
        except RETRYABLE as e:
            last = e
            try:
                if c is not None:
                    try: c.close()
                    except Exception: pass
            finally:
                transport_record(schema, host, operation, i, e)
            time.sleep(min(base_sleep * i, 5))
        except Exception:
            try:
                if c is not None: c.close()
            except Exception:
                pass
            raise
    raise RuntimeError(f"TRANSPORT_RETRY_EXHAUSTED:{operation}:{type(last).__name__}:{last}")

def resilient_mark(schema, host, kind, payload=None, attempts=12):
    def op(c):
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
    return resilient_call(schema, host, "MARK", op, attempts=attempts)

def get_mark(schema, host, kind):
    def op(c):
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT payload,created_at FROM {} WHERE host_id=%s AND kind=%s")
                    .format(q(schema,"marks")),
                    (host,kind)
                )
                return cur.fetchone()
    return resilient_call(schema, host, "GET_MARK", op)

def wait_mark(schema, host, kind, timeout):
    end = time.time() + timeout
    while time.time() < end:
        r = get_mark(schema, host, kind)
        if r:
            return r
        time.sleep(0.5)
    raise TimeoutError(f"timeout waiting for {host}/{kind}")

def state(schema, outbox, event, host):
    def op(c):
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
                row = cur.fetchone()
                cur.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE event_id=%s")
                    .format(q(schema,"ledger")),
                    (event,)
                )
                cnt = cur.fetchone()[0]
                return row, cnt
    return resilient_call(schema, host, "STATE", op)

# ---------- F4 ----------

def f4_github(a):
    host="github"
    owner=f"GITHUB-F4:{os.environ.get('GITHUB_RUN_ID','unknown')}"
    token="GHF4-"+uuid.uuid4().hex
    def claim(c):
        with c:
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
                return cur.fetchone()
    got = resilient_call(a.schema,host,"F4_GITHUB_CLAIM",claim)
    if not got: raise SystemExit("F4 GitHub claim failed")
    lease,server_now,remaining=got
    resilient_mark(a.schema,host,"F4_CLAIMED_BEFORE_DISCONNECT",{
        "owner":owner,"token":token,"lease_expires_at":lease.isoformat(),
        "server_now":server_now.isoformat(),"remaining_seconds":float(remaining),
        "disconnect_seconds":a.disconnect_seconds
    })
    print("F4_GITHUB_CLAIM_COMMITTED=PASS",flush=True)
    print("F4_GITHUB_CLIENT_DB_DISCONNECT_BEGIN=PASS",flush=True)
    time.sleep(a.disconnect_seconds)
    print("F4_GITHUB_CLIENT_DB_RECONNECT_BEGIN=PASS",flush=True)

    wait_mark(a.schema,"mac","F4_RECOVERY_DELIVERED",a.timeout)

    def stale_finalize(c):
        with c:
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
                return cur.fetchall()
    stale = resilient_call(a.schema,host,"F4_STALE_FINALIZE",stale_finalize)
    if stale: raise SystemExit("F4 stale reconnect finalize succeeded")
    row,cnt = state(a.schema,a.f4_outbox,a.f4_event,host)
    assert row[0]=="DELIVERED" and cnt==1
    resilient_mark(a.schema,host,"F4_RECONNECT_STALE_REJECTED",{"rowcount":0})
    print("F4_STALE_FINALIZE_AFTER_RECONNECT_ROWCOUNT=0",flush=True)
    print("F4_STALE_OWNER_AFTER_RECONNECT_FENCED=PASS",flush=True)

def f4_mac(a):
    host="mac"
    wait_mark(a.schema,"github","F4_CLAIMED_BEFORE_DISCONNECT",a.timeout)
    row,cnt=state(a.schema,a.f4_outbox,a.f4_event,host)
    rem=float(row[6])
    print("F4_LEASE_REMAINING_SECONDS =",round(rem,3),flush=True)
    if rem<a.min_early_window:
        print("HARNESS_TIMING_INVALID=YES",flush=True)
        raise SystemExit(73)
    assert row[0]=="CLAIMED" and cnt==0
    owner="MAC-F4:"+platform.node()
    token="MACF4-"+uuid.uuid4().hex

    def early(c):
        with c:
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
                return cur.fetchall()
    if resilient_call(a.schema,host,"F4_EARLY_RECOVERY",early):
        raise SystemExit("F4 early recovery succeeded")
    print("F4_NO_RECOVERY_BEFORE_LEASE_EXPIRY=PASS",flush=True)

    end=time.time()+a.timeout
    recovered=False
    while time.time()<end:
        try:
            def recover(c):
                with c:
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
                        return cur.fetchall()
            rows = resilient_call(a.schema,host,"F4_RECOVERY_LOOP",recover)
            if rows:
                recovered=True
                break
        except RuntimeError as e:
            if str(e).startswith("TRANSPORT_RETRY_EXHAUSTED"):
                raise
            raise
        time.sleep(1)
    if not recovered: raise TimeoutError("F4 recovery timeout")
    print("F4_EXPIRED_CLAIM_RECOVERY=PASS",flush=True)

    def deliver(c):
        with c:
            with c.cursor() as cur:
                cur.execute(
                    sql.SQL("""INSERT INTO {}(event_id,outbox_id,owner,claim_token,payload)
                    VALUES(%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT(event_id) DO NOTHING RETURNING event_id""").format(q(a.schema,"ledger")),
                    (a.f4_event,a.f4_outbox,owner,token,json.dumps({"fault":"F4","version":"V6"}))
                )
                ins=cur.fetchall()
                if len(ins)!=1: raise RuntimeError("F4 expected one ledger insert")
                cur.execute(
                    sql.SQL("""UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED' AND claim_owner=%s AND claim_token=%s
                      AND lease_expires_at>now() RETURNING outbox_id""").format(q(a.schema,"outbox")),
                    (a.f4_outbox,owner,token)
                )
                fin=cur.fetchall()
                if len(fin)!=1: raise RuntimeError("F4 expected one finalize")
    resilient_call(a.schema,host,"F4_DELIVER",deliver)
    row,cnt=state(a.schema,a.f4_outbox,a.f4_event,host)
    assert row[0]=="DELIVERED" and cnt==1
    resilient_mark(a.schema,host,"F4_RECOVERY_DELIVERED",{"ledger_count":cnt})
    print("F4_CROSS_HOST_CLIENT_DB_DISCONNECTION_RECOVERY=PASS",flush=True)
    wait_mark(a.schema,"github","F4_RECONNECT_STALE_REJECTED",a.timeout)
    print("F4_TRANSPORT_RESILIENT_FINAL_INVARIANT=PASS",flush=True)

# ---------- F5 ----------

def claim_child(schema,outbox,lease,host,idx):
    owner=f"{host}-CLAIM-{idx}-{os.getpid()}"
    token=f"{host}-C-{idx}-{uuid.uuid4().hex}"
    c=None
    try:
        c=connect(); c.autocommit=False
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
        if won: os._exit(97)
    except RETRYABLE:
        os._exit(74)
    finally:
        try:
            if c is not None: c.close()
        except Exception: pass

def run_claim_children(a,host):
    ps=[]
    for i in range(a.contenders):
        p=mp.Process(target=claim_child,args=(a.schema,a.f5_outbox,a.lease_seconds,host,i))
        p.start(); ps.append(p)
    for p in ps: p.join()
    return [p.exitcode for p in ps]

def recovery_child(schema,outbox,event,lease,host,idx):
    owner=f"{host}-REC-{idx}-{os.getpid()}"
    token=f"{host}-R-{idx}-{uuid.uuid4().hex}"
    c=None
    try:
        c=connect(); c.autocommit=False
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
                    (event,outbox,owner,token,json.dumps({"fault":"F5","version":"V6","winner":host}))
                )
                if len(cur.fetchall())!=1: raise RuntimeError("F5 ledger insert failed")
                cur.execute(
                    sql.SQL("""UPDATE {} SET status='DELIVERED',delivered_at=now(),updated_at=now()
                    WHERE outbox_id=%s AND status='CLAIMED' AND claim_owner=%s AND claim_token=%s
                      AND lease_expires_at>now() RETURNING outbox_id""").format(q(schema,"outbox")),
                    (outbox,owner,token)
                )
                if len(cur.fetchall())!=1: raise RuntimeError("F5 finalize failed")
                cur.execute(
                    sql.SQL("""INSERT INTO {}(host_id,kind,payload)
                    VALUES(%s,'F5_DURABLE_RECOVERY_WINNER',%s::jsonb)
                    ON CONFLICT(host_id,kind) DO UPDATE SET payload=EXCLUDED.payload,created_at=now()
                    """).format(q(schema,"marks")),
                    (host.lower(),json.dumps({"owner":owner,"token":token,"idx":idx}))
                )
        c.commit()
    except RETRYABLE:
        try:
            if c is not None: c.rollback()
        except Exception: pass
        os._exit(74)
    finally:
        try:
            if c is not None: c.close()
        except Exception: pass

def run_recovery_children(a,host):
    ps=[]
    for i in range(a.contenders):
        p=mp.Process(target=recovery_child,args=(a.schema,a.f5_outbox,a.f5_event,a.recovery_lease_seconds,host,i))
        p.start(); ps.append(p)
    for p in ps: p.join()
    return [p.exitcode for p in ps]

def f5(a,host,is_mac):
    resilient_mark(a.schema,host,"F5_CLAIM_READY",{"contenders":a.contenders})
    if is_mac:
        wait_mark(a.schema,"github","F5_CLAIM_READY",a.timeout)
        resilient_mark(a.schema,"coord","F5_GO_CLAIM",{})
    else:
        wait_mark(a.schema,"mac","F5_CLAIM_READY",a.timeout)
    wait_mark(a.schema,"coord","F5_GO_CLAIM",a.timeout)

    exits=run_claim_children(a,host.upper())
    resilient_mark(a.schema,host,"F5_CLAIM_CHILD_EXITS",{"exitcodes":exits})
    print(f"F5_{host.upper()}_EXIT97_COUNT =",sum(1 for x in exits if x==97),flush=True)
    print(f"F5_{host.upper()}_TRANSPORT_CHILD_EXIT74_COUNT =",sum(1 for x in exits if x==74),flush=True)

    if is_mac:
        gh=wait_mark(a.schema,"github","F5_CLAIM_CHILD_EXITS",a.timeout)[0]
        me=get_mark(a.schema,"mac","F5_CLAIM_CHILD_EXITS")[0]
        all_exits=list(gh["exitcodes"])+list(me["exitcodes"])
        exit97=sum(1 for x in all_exits if x==97)
        row,cnt=state(a.schema,a.f5_outbox,a.f5_event,"mac")
        if row[0]!="CLAIMED" or cnt!=0:
            raise SystemExit("F5 durable initial state invalid")
        owner=row[1]
        owner_host="github" if owner.startswith("GITHUB-CLAIM-") else ("mac" if owner.startswith("MAC-CLAIM-") else "unknown")
        expected_host="github" if any(x==97 for x in gh["exitcodes"]) else ("mac" if any(x==97 for x in me["exitcodes"]) else "none")
        print("F5_DURABLE_INITIAL_OWNER =",owner,flush=True)
        print("F5_TOTAL_EXIT97 =",exit97,flush=True)
        if exit97!=1: raise SystemExit(f"expected exactly one exit97, got {exit97}")
        if owner_host!=expected_host: raise SystemExit(f"durable owner host {owner_host} != exit97 host {expected_host}")
        rem=float(row[6])
        if rem<a.min_early_window:
            print("HARNESS_TIMING_INVALID=YES",flush=True)
            raise SystemExit(73)
        print("F5_DURABLE_SINGLE_INITIAL_CLAIM_WINNER=PASS",flush=True)
        print("F5_WINNER_TERMINATION_EXIT97_CORRELATED=PASS",flush=True)

        def early(c):
            with c:
                with c.cursor() as cur:
                    cur.execute(
                        sql.SQL("""UPDATE {} SET claim_owner='EARLY',claim_token='EARLY'
                        WHERE outbox_id=%s AND status='CLAIMED' AND lease_expires_at<=now()
                        RETURNING outbox_id""").format(q(a.schema,"outbox")),
                        (a.f5_outbox,)
                    )
                    return cur.fetchall()
        if resilient_call(a.schema,"mac","F5_EARLY_RECOVERY",early):
            raise SystemExit("F5 early recovery succeeded")
        print("F5_NO_RECOVERY_BEFORE_WINNER_LEASE_EXPIRY=PASS",flush=True)

        end=time.time()+a.timeout
        while time.time()<end:
            row,_=state(a.schema,a.f5_outbox,a.f5_event,"mac")
            if float(row[6])<=0: break
            time.sleep(1)
        else: raise TimeoutError("F5 lease expiry timeout")
        resilient_mark(a.schema,"coord","F5_GO_RECOVERY",{})

    wait_mark(a.schema,"coord","F5_GO_RECOVERY",a.timeout)
    rexits=run_recovery_children(a,host.upper())
    resilient_mark(a.schema,host,"F5_RECOVERY_CHILD_EXITS",{"exitcodes":rexits})
    print(f"F5_{host.upper()}_RECOVERY_TRANSPORT_EXIT74_COUNT =",sum(1 for x in rexits if x==74),flush=True)

    if is_mac:
        wait_mark(a.schema,"github","F5_RECOVERY_CHILD_EXITS",a.timeout)
        row,cnt=state(a.schema,a.f5_outbox,a.f5_event,"mac")
        assert row[0]=="DELIVERED" and cnt==1
        gm=get_mark(a.schema,"github","F5_DURABLE_RECOVERY_WINNER")
        mm=get_mark(a.schema,"mac","F5_DURABLE_RECOVERY_WINNER")
        winners=int(gm is not None)+int(mm is not None)
        print("F5_DURABLE_RECOVERY_WINNER_COUNT =",winners,flush=True)
        if winners!=1: raise SystemExit(f"expected one durable recovery winner, got {winners}")
        print("F5_DURABLE_SINGLE_RECOVERY_WINNER=PASS",flush=True)
        print("F5_WINNER_TERMINATION_RECOVERY=PASS",flush=True)
        print("F5_SINGLE_DELIVERY_AFTER_WINNER_TERMINATION=PASS",flush=True)
        print("F5_TEST_LEDGER_EXACTLY_ONCE=PASS",flush=True)
        resilient_mark(a.schema,"mac","F5_FINAL_PASS",{"status":row[0],"ledger_count":cnt})
    else:
        wait_mark(a.schema,"mac","F5_FINAL_PASS",a.timeout)
        row,cnt=state(a.schema,a.f5_outbox,a.f5_event,"github")
        assert row[0]=="DELIVERED" and cnt==1
        print("GITHUB_F5_FINAL_PASS_OBSERVED=PASS",flush=True)

def github(a):
    print("GITHUB_HOST_READY=PASS",flush=True)
    f4_github(a)
    print("F4_GITHUB_COMPLETE=PASS",flush=True)
    f5(a,"github",False)
    print("GITHUB_PHASE3_V6_DONE=PASS",flush=True)

def mac(a):
    print("MAC_HOST_READY=PASS",flush=True)
    f4_mac(a)
    print("F4_MAC_COMPLETE=PASS",flush=True)
    f5(a,"mac",True)
    print("PHASE3_V6_FINAL_INVARIANT=PASS",flush=True)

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
    ap.add_argument("--timeout",type=int,default=480)
    a=ap.parse_args()
    try:
        github(a) if a.mode=="github" else mac(a)
    except RuntimeError as e:
        if str(e).startswith("TRANSPORT_RETRY_EXHAUSTED"):
            print("TRANSPORT_RETRY_EXHAUSTED=YES",flush=True)
            print(str(e),flush=True)
            raise SystemExit(75)
        raise

if __name__=="__main__":
    main()

