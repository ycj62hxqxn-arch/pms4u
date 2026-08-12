import json,os,sqlite3,subprocess,time,uuid
from pathlib import Path
ROOT=Path("/Users/alaaatia/pms4u"); GOV=ROOT/"governance-core"; PYTHON=ROOT/".venv/bin/python"; PROOF=Path(os.environ["PROOF_DIR"])
def E(db,ledger,ids=None):
    e=os.environ.copy(); e["DATABASE_URL"]=f"sqlite:///{db}"; e["AUTHORITATIVE_LEDGER_PATH"]=str(ledger); e["APP_ENV"]="test"
    if ids:e.update(ids)
    return e
def R(code,e,t=30): return subprocess.run([str(PYTHON),"-c",code],cwd=GOV,env=e,capture_output=True,text=True,timeout=t)
INIT=r'''import json,os,hashlib
from src.api.db_session import SessionLocal,init_db
from src.db.models import GovernanceLedgerOutbox
init_db();db=SessionLocal();p={"event_id":os.environ["EVENT_ID"],"correlation_id":"TRACE","entity_id":os.environ["ENTITY_ID"],"from_state":"INTAKE","to_state":"VERIFIED","actor_id":"v15","authority_level":"Level_2","authority_scope":"GENERAL_AUTHORIZATION","verdict":"EXECUTE","mutation_state":"COMMITTED","reason":"v15","reason_code":"ADMISSIBLE","evidence_id":"E","transition_id":"T","business_event_id":"B","workflow_id":"W","domain_object_id":os.environ["ENTITY_ID"],"amount":None,"currency":None,"counterparty_id":None,"consequence_domain":"trade_compliance"};j=json.dumps(p,sort_keys=True,separators=(",",":"));db.add(GovernanceLedgerOutbox(id=os.environ["OUTBOX_ID"],event_id=os.environ["EVENT_ID"],correlation_id="TRACE",entity_id=os.environ["ENTITY_ID"],transition_id="T",receipt_payload_json=j,receipt_hash=hashlib.sha256(j.encode()).hexdigest(),status="PENDING",attempt_count=0));db.commit();db.close()'''
WORK=r'''import json,os
from src.api.db_session import SessionLocal,init_db
from src.api.main import dispatch_pending_authoritative_outbox
init_db();db=SessionLocal()
try: print(json.dumps(dispatch_pending_authoritative_outbox(db,limit=1,worker_id=os.environ["WORKER_ID"],lease_seconds=int(os.environ.get("LEASE_SECONDS","30")))))
finally: db.close()'''
CLAIM=r'''import json,os
from src.api.db_session import SessionLocal,init_db
from src.api.main import claim_authoritative_outbox_row
init_db();db=SessionLocal()
try:
 r=claim_authoritative_outbox_row(db,os.environ["OUTBOX_ID"],os.environ["WORKER_ID"],lease_seconds=int(os.environ.get("LEASE_SECONDS","1")));print(json.dumps({"claimed":bool(r),"token":r.claim_token if r else None}))
finally: db.close()'''
FINAL=r'''import json,os
from src.api.db_session import SessionLocal,init_db
from src.api.main import finalize_authoritative_outbox_delivery
init_db();db=SessionLocal()
try: print(json.dumps({"finalized":finalize_authoritative_outbox_delivery(db,os.environ["OUTBOX_ID"],os.environ["CLAIM_TOKEN"])}))
finally: db.close()'''
TOK=r'''import json,os
from sqlalchemy import select
from src.api.db_session import SessionLocal,init_db
from src.db.models import GovernanceLedgerOutbox
from src.api.main import _dispatch_authoritative_outbox_row
init_db();db=SessionLocal()
try:
 row=db.execute(select(GovernanceLedgerOutbox).where(GovernanceLedgerOutbox.id==os.environ["OUTBOX_ID"])).scalar_one();r=_dispatch_authoritative_outbox_row(db,row,worker_id=os.environ["WORKER_ID"],claim_token=os.environ["CLAIM_TOKEN"],lease_seconds=30);print(json.dumps({"delivered":bool(r and r.status=="DELIVERED")}))
finally:db.close()'''
def mk(name):
    db=GOV/"runtime"/f"v15_{name}_{uuid.uuid4().hex}.db";led=GOV/"runtime/test-ledgers"/f"v15_{name}_{uuid.uuid4().hex}.jsonl";db.parent.mkdir(parents=True,exist_ok=True);led.parent.mkdir(parents=True,exist_ok=True);ids={"OUTBOX_ID":"O"+uuid.uuid4().hex,"EVENT_ID":"E"+uuid.uuid4().hex,"ENTITY_ID":"N"+uuid.uuid4().hex};q=R(INIT,E(db,led,ids));assert q.returncode==0,q.stderr;return db,led,ids
def st(db,oid):
    c=sqlite3.connect(db);r=c.execute("select status,claimed_by,claim_token from governance_ledger_outbox where id=?",(oid,)).fetchone();c.close();return {"status":r[0],"claimed_by":r[1],"claim_token":r[2]}
def lc(p,eid):
    if not p.exists():return 0
    n=0
    for l in p.read_text().splitlines():
        try:n+=json.loads(l).get("event_id")==eid
        except:pass
    return n
def race(n):
    db,led,ids=mk("C"+str(n));ps=[]
    for i in range(n):
        e=E(db,led,ids);e["WORKER_ID"]=f"C{n}-{i}";e["LEASE_SECONDS"]="30";ps.append(subprocess.Popen([str(PYTHON),"-c",WORK],cwd=GOV,env=e,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
    outs=[p.communicate(timeout=40) for p in ps];d=sum('"delivered": 1' in o for o,er in outs);s=st(db,ids["OUTBOX_ID"]);l=lc(led,ids["EVENT_ID"]);return {"n":n,"delivered":d,"ledger":l,"state":s,"pass":d==1 and l==1 and s["status"]=="DELIVERED"}
def f0():
    db,led,ids=mk("F0");e=E(db,led,ids);e["WORKER_ID"]="A";e["LEASE_SECONDS"]="1";e["PMS4U_FAULT_INJECTION"]="AFTER_OUTBOX_CLAIM_BEFORE_LEDGER_APPEND";R(WORK,e);a=st(db,ids["OUTBOX_ID"]);al=lc(led,ids["EVENT_ID"]);time.sleep(1.2);b=E(db,led,ids);b["WORKER_ID"]="B";b["LEASE_SECONDS"]="30";R(WORK,b);z=st(db,ids["OUTBOX_ID"]);zl=lc(led,ids["EVENT_ID"]);return {"pass":a["status"]=="CLAIMED" and al==0 and z["status"]=="DELIVERED" and zl==1}
def f1():
    db,led,ids=mk("F1");a=E(db,led,ids);a["WORKER_ID"]="A";a["LEASE_SECONDS"]="1";ta=json.loads(R(CLAIM,a).stdout.splitlines()[-1])["token"];time.sleep(1.2);b=E(db,led,ids);b["WORKER_ID"]="B";b["LEASE_SECONDS"]="30";tb=json.loads(R(CLAIM,b).stdout.splitlines()[-1])["token"];x=E(db,led,ids);x["CLAIM_TOKEN"]=ta;bad=json.loads(R(FINAL,x).stdout.splitlines()[-1])["finalized"];y=E(db,led,ids);y["WORKER_ID"]="B";y["CLAIM_TOKEN"]=tb;R(TOK,y);return {"pass":bad is False and st(db,ids["OUTBOX_ID"])["status"]=="DELIVERED" and lc(led,ids["EVENT_ID"])==1}
def f2():
    db,led,ids=mk("F2");a=E(db,led,ids);a["WORKER_ID"]="A";a["LEASE_SECONDS"]="1";a["PMS4U_FAULT_INJECTION"]="AFTER_LEDGER_APPEND_BEFORE_OUTBOX_DELIVERED";R(WORK,a);s=st(db,ids["OUTBOX_ID"]);l=lc(led,ids["EVENT_ID"]);time.sleep(1.2);b=E(db,led,ids);b["WORKER_ID"]="B";b["LEASE_SECONDS"]="30";R(WORK,b);return {"pass":s["status"]=="CLAIMED" and l==1 and st(db,ids["OUTBOX_ID"])["status"]=="DELIVERED" and lc(led,ids["EVENT_ID"])==1}
def replay(n):
    db,led,ids=mk("R"+str(n));p=E(db,led,ids);p["WORKER_ID"]="prime";R(WORK,p);before=lc(led,ids["EVENT_ID"]);ps=[]
    for i in range(n):
        e=E(db,led,ids);e["WORKER_ID"]=f"R{n}-{i}";ps.append(subprocess.Popen([str(PYTHON),"-c",WORK],cwd=GOV,env=e,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
    [p.communicate(timeout=40) for p in ps];return {"n":n,"pass":before==1 and lc(led,ids["EVENT_ID"])==1 and st(db,ids["OUTBOX_ID"])["status"]=="DELIVERED"}
cs=[race(n) for n in (2,8,32)];a=f0();b=f1();c=f2();rs=[replay(n) for n in (2,8,32)]
v={"TEST_DATABASE_BACKEND":"SQLite","C2_SINGLE_CLAIM_OWNER":"PASS" if cs[0]["pass"] else "FAIL","C8_SINGLE_CLAIM_OWNER":"PASS" if cs[1]["pass"] else "FAIL","C32_SINGLE_CLAIM_OWNER":"PASS" if cs[2]["pass"] else "FAIL","SINGLE_DELIVERY_UNDER_MULTI_DISPATCHER":"PASS" if all(x["pass"] for x in cs) else "FAIL","CLAIM_TIMEOUT_RECOVERY":"PASS" if a["pass"] else "FAIL","STALE_CLAIM_PROTECTION":"PASS" if b["pass"] else "FAIL","POST_APPEND_RECOVERY_IDEMPOTENT":"PASS" if c["pass"] else "FAIL","DELIVERED_REPLAY_PROTECTION":"PASS" if all(x["pass"] for x in rs) else "FAIL","POSTGRES_MULTI_PROCESS_CLAIMING":"UNVERIFIED","MULTI_HOST_ATOMICITY":"UNVERIFIED","DISTRIBUTED_ATOMICITY":"UNVERIFIED"}
v["V1_5_MULTI_PROCESS_OUTBOX"]="PASS" if all(x=="PASS" for k,x in v.items() if k not in ("TEST_DATABASE_BACKEND","POSTGRES_MULTI_PROCESS_CLAIMING","MULTI_HOST_ATOMICITY","DISTRIBUTED_ATOMICITY")) else "FAIL"
(PROOF/"results.json").write_text(json.dumps({"concurrency":cs,"f0":a,"f1":b,"f2":c,"replays":rs},indent=2));(PROOF/"verdict.json").write_text(json.dumps(v,indent=2));print(json.dumps(v,indent=2));raise SystemExit(0 if v["V1_5_MULTI_PROCESS_OUTBOX"]=="PASS" else 1)
