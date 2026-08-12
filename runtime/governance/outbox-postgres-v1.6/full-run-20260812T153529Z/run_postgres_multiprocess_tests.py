import json, os, subprocess, time, uuid
from pathlib import Path
ROOT=Path("/Users/alaaatia/pms4u"); GOV=ROOT/"governance-core"; PY=ROOT/".venv/bin/python"
PROOF=Path(os.environ["PROOF_DIR"]); DBURL=os.environ["DATABASE_URL"]; LEDGER_DIR=Path(os.environ["TEST_LEDGER_DIR"]); LEDGER_DIR.mkdir(parents=True,exist_ok=True)

WORKER=r"""
import json,os
from src.api.db_session import SessionLocal,init_db
from src.api.main import dispatch_pending_authoritative_outbox
init_db(); db=SessionLocal()
try:
 r=dispatch_pending_authoritative_outbox(db,limit=1,worker_id=os.environ["WORKER_ID"],lease_seconds=int(os.environ.get("LEASE_SECONDS","30")))
 print(json.dumps(r,sort_keys=True))
finally: db.close()
"""
INIT=r"""
import json,os,hashlib
from src.api.db_session import SessionLocal,init_db
from src.db.models import GovernanceLedgerOutbox
init_db(); db=SessionLocal()
p={"event_id":os.environ["EVENT_ID"],"correlation_id":"TRACE-V16","entity_id":os.environ["ENTITY_ID"],"from_state":"INTAKE","to_state":"VERIFIED","actor_id":"v1.6-postgres-harness","authority_level":"Level_2","authority_scope":"GENERAL_AUTHORIZATION","verdict":"EXECUTE","mutation_state":"COMMITTED","reason":"V1.6 PostgreSQL proof","reason_code":"ADMISSIBLE","evidence_id":"EVID-V16","transition_id":"TRX-V16","business_event_id":"BE-V16","workflow_id":"WF-V16","domain_object_id":os.environ["ENTITY_ID"],"amount":None,"currency":None,"counterparty_id":None,"consequence_domain":"trade_compliance"}
pj=json.dumps(p,sort_keys=True,separators=(",",":"))
row=GovernanceLedgerOutbox(id=os.environ["OUTBOX_ID"],event_id=os.environ["EVENT_ID"],correlation_id="TRACE-V16",entity_id=os.environ["ENTITY_ID"],transition_id="TRX-V16",receipt_payload_json=pj,receipt_hash=hashlib.sha256(pj.encode()).hexdigest(),status="PENDING",attempt_count=0)
db.add(row); db.commit(); db.close(); print("INIT=PASS")
"""
CLAIM=r"""
import json,os
from src.api.db_session import SessionLocal,init_db
from src.api.main import claim_authoritative_outbox_row
init_db(); db=SessionLocal()
try:
 row=claim_authoritative_outbox_row(db,os.environ["OUTBOX_ID"],os.environ["WORKER_ID"],lease_seconds=int(os.environ.get("LEASE_SECONDS","1")))
 print(json.dumps({"claimed":bool(row),"token":row.claim_token if row else None,"status":row.status if row else None}))
finally: db.close()
"""
FINALIZE=r"""
import json,os
from src.api.db_session import SessionLocal,init_db
from src.api.main import finalize_authoritative_outbox_delivery
init_db(); db=SessionLocal()
try: print(json.dumps({"finalized":finalize_authoritative_outbox_delivery(db,os.environ["OUTBOX_ID"],os.environ["CLAIM_TOKEN"])}))
finally: db.close()
"""
TOKEN_DISPATCH=r"""
import json,os
from sqlalchemy import select
from src.api.db_session import SessionLocal,init_db
from src.api.main import _dispatch_authoritative_outbox_row
from src.db.models import GovernanceLedgerOutbox
init_db(); db=SessionLocal()
try:
 row=db.execute(select(GovernanceLedgerOutbox).where(GovernanceLedgerOutbox.id==os.environ["OUTBOX_ID"])).scalar_one()
 r=_dispatch_authoritative_outbox_row(db,row,worker_id=os.environ["WORKER_ID"],claim_token=os.environ["CLAIM_TOKEN"],lease_seconds=int(os.environ.get("LEASE_SECONDS","30")))
 print(json.dumps({"delivered":bool(r and r.status=="DELIVERED")}))
finally: db.close()
"""
def run(code,env,t=90):
 return subprocess.run([str(PY),"-c",code],cwd=GOV,env=env,capture_output=True,text=True,timeout=t)
def init_case(name):
 ledger=LEDGER_DIR/f"{name}-{uuid.uuid4().hex}.jsonl"; env=os.environ.copy(); env["DATABASE_URL"]=DBURL; env["AUTHORITATIVE_LEDGER_PATH"]=str(ledger); env["APP_ENV"]="test"
 ids={"OUTBOX_ID":f"OUTBOX-{name}-{uuid.uuid4().hex}","EVENT_ID":f"EVENT-{name}-{uuid.uuid4().hex}","ENTITY_ID":f"ENTITY-{name}-{uuid.uuid4().hex}"}; env.update(ids)
 r=run(INIT,env); 
 if r.returncode: raise RuntimeError(r.stderr)
 return env,ledger,ids
def ledger_count(p,eid):
 if not p.exists(): return 0
 n=0
 for line in p.read_text().splitlines():
  try:
   if str(json.loads(line).get("event_id"))==eid:n+=1
  except: pass
 return n
def inspect(env,oid):
 code=r"""
import json,os
from sqlalchemy import select
from src.api.db_session import SessionLocal,init_db
from src.db.models import GovernanceLedgerOutbox
init_db(); db=SessionLocal()
try:
 r=db.execute(select(GovernanceLedgerOutbox).where(GovernanceLedgerOutbox.id==os.environ["OUTBOX_ID"])).scalar_one_or_none()
 print(json.dumps(None if not r else {"status":r.status,"claimed_by":r.claimed_by,"claim_token":r.claim_token,"claim_expires_at":r.claim_expires_at.isoformat() if r.claim_expires_at else None,"delivered_at":r.delivered_at.isoformat() if r.delivered_at else None}))
finally: db.close()
"""
 e=env.copy(); e["OUTBOX_ID"]=oid; r=run(code,e); 
 if r.returncode: raise RuntimeError(r.stderr)
 return json.loads(r.stdout.strip().splitlines()[-1])
def race(level):
 env,ledger,ids=init_case(f"C{level}"); barrier=PROOF/f"barrier-{level}-{uuid.uuid4().hex}"; ps=[]
 for i in range(level):
  e=env.copy(); e["WORKER_ID"]=f"PG-C{level}-W{i}"; e["LEASE_SECONDS"]="30"
  code=f"import os,time\np={str(barrier)!r}\nwhile not os.path.exists(p): time.sleep(0.01)\n"+WORKER
  ps.append(subprocess.Popen([str(PY),"-c",code],cwd=GOV,env=e,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
 barrier.touch(); outs=[]
 for p in ps:
  o,e=p.communicate(timeout=120); outs.append({"rc":p.returncode,"stdout":o,"stderr":e})
 delivered=0
 for w in outs:
  if w["rc"]==0:
   try:
    if json.loads(w["stdout"].strip().splitlines()[-1]).get("delivered")==1: delivered+=1
   except: pass
 lc=ledger_count(ledger,ids["EVENT_ID"]); state=inspect(env,ids["OUTBOX_ID"]); ok=delivered==1 and lc==1 and state["status"]=="DELIVERED"
 return {"level":level,"delivered_workers":delivered,"ledger_count":lc,"state":state,"pass":ok}
def f0():
 env,ledger,ids=init_case("F0"); env["WORKER_ID"]="PG-F0-A"; env["LEASE_SECONDS"]="1"; env["PMS4U_FAULT_INJECTION"]="AFTER_OUTBOX_CLAIM_BEFORE_LEDGER_APPEND"; a=run(WORKER,env)
 initial=inspect(env,ids["OUTBOX_ID"]); il=ledger_count(ledger,ids["EVENT_ID"]); time.sleep(1.25)
 e=env.copy(); e.pop("PMS4U_FAULT_INJECTION",None); e["WORKER_ID"]="PG-F0-B"; e["LEASE_SECONDS"]="30"; b=run(WORKER,e); final=inspect(e,ids["OUTBOX_ID"]); fl=ledger_count(ledger,ids["EVENT_ID"])
 return {"pass":initial["status"]=="CLAIMED" and il==0 and final["status"]=="DELIVERED" and fl==1,"initial":initial,"final":final,"initial_ledger":il,"final_ledger":fl}
def f1():
 env,ledger,ids=init_case("F1"); aenv=env.copy(); aenv["WORKER_ID"]="PG-F1-A"; aenv["LEASE_SECONDS"]="1"; a=json.loads(run(CLAIM,aenv).stdout.strip().splitlines()[-1]); time.sleep(1.25)
 benv=env.copy(); benv["WORKER_ID"]="PG-F1-B"; benv["LEASE_SECONDS"]="30"; b=json.loads(run(CLAIM,benv).stdout.strip().splitlines()[-1])
 se=env.copy(); se["CLAIM_TOKEN"]=a["token"]; stale=json.loads(run(FINALIZE,se).stdout.strip().splitlines()[-1])
 de=env.copy(); de["WORKER_ID"]="PG-F1-B"; de["CLAIM_TOKEN"]=b["token"]; de["LEASE_SECONDS"]="30"; dr=run(TOKEN_DISPATCH,de); state=inspect(de,ids["OUTBOX_ID"]); lc=ledger_count(ledger,ids["EVENT_ID"])
 return {"pass":stale["finalized"] is False and dr.returncode==0 and state["status"]=="DELIVERED" and lc==1,"stale":stale,"state":state,"ledger_count":lc}
def f2():
 env,ledger,ids=init_case("F2"); env["WORKER_ID"]="PG-F2-A"; env["LEASE_SECONDS"]="1"; env["PMS4U_FAULT_INJECTION"]="AFTER_LEDGER_APPEND_BEFORE_OUTBOX_DELIVERED"; run(WORKER,env)
 initial=inspect(env,ids["OUTBOX_ID"]); il=ledger_count(ledger,ids["EVENT_ID"]); time.sleep(1.25)
 e=env.copy(); e.pop("PMS4U_FAULT_INJECTION",None); e["WORKER_ID"]="PG-F2-B"; e["LEASE_SECONDS"]="30"; run(WORKER,e); final=inspect(e,ids["OUTBOX_ID"]); fl=ledger_count(ledger,ids["EVENT_ID"])
 return {"pass":initial["status"]=="CLAIMED" and il==1 and final["status"]=="DELIVERED" and fl==1,"initial":initial,"final":final,"initial_ledger":il,"final_ledger":fl}
def replay(level):
 env,ledger,ids=init_case(f"R{level}"); e=env.copy(); e["WORKER_ID"]="prime"; e["LEASE_SECONDS"]="30"; run(WORKER,e); before=ledger_count(ledger,ids["EVENT_ID"]); ps=[]
 for i in range(level):
  ee=env.copy(); ee["WORKER_ID"]=f"R{level}-{i}"; ee["LEASE_SECONDS"]="30"; ps.append(subprocess.Popen([str(PY),"-c",WORKER],cwd=GOV,env=ee,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
 for p in ps:p.communicate(timeout=120)
 after=ledger_count(ledger,ids["EVENT_ID"]); state=inspect(env,ids["OUTBOX_ID"]); return {"level":level,"pass":before==1 and after==1 and state["status"]=="DELIVERED","before":before,"after":after,"state":state}
def main():
 c=[race(n) for n in (2,8,32)]; a=f0(); b=f1(); d=f2(); r=[replay(n) for n in (2,8,32)]
 v={"TEST_DATABASE_BACKEND":"PostgreSQL","POSTGRES_C2_SINGLE_CLAIM_OWNER":"PASS" if c[0]["pass"] else "FAIL","POSTGRES_C8_SINGLE_CLAIM_OWNER":"PASS" if c[1]["pass"] else "FAIL","POSTGRES_C32_SINGLE_CLAIM_OWNER":"PASS" if c[2]["pass"] else "FAIL","POSTGRES_SINGLE_DELIVERY_UNDER_MULTI_DISPATCHER":"PASS" if all(x["pass"] for x in c) else "FAIL","POSTGRES_CLAIM_TIMEOUT_RECOVERY":"PASS" if a["pass"] else "FAIL","POSTGRES_STALE_CLAIM_PROTECTION":"PASS" if b["pass"] else "FAIL","POSTGRES_POST_APPEND_RECOVERY_IDEMPOTENT":"PASS" if d["pass"] else "FAIL","POSTGRES_DELIVERED_REPLAY_PROTECTION":"PASS" if all(x["pass"] for x in r) else "FAIL","POSTGRES_PROCESS_RESTART_CLAIM_RECOVERY":"PASS" if a["pass"] else "FAIL","MULTI_HOST_ATOMICITY":"UNVERIFIED","DISTRIBUTED_ATOMICITY":"UNVERIFIED"}
 keys=[k for k in v if k.startswith("POSTGRES_")]; v["POSTGRES_MULTI_PROCESS_CLAIMING"]="PASS" if all(v[k]=="PASS" for k in keys) else "FAIL"; v["V1_6_POSTGRES_MULTI_PROCESS_OUTBOX"]=v["POSTGRES_MULTI_PROCESS_CLAIMING"]
 (PROOF/"results.json").write_text(json.dumps({"concurrency":c,"f0":a,"f1":b,"f2":d,"replays":r},indent=2)); (PROOF/"verdict.json").write_text(json.dumps(v,indent=2))
 (PROOF/"CONCURRENCY_MATRIX.txt").write_text("\n".join(f'C{x["level"]}: delivered_workers={x["delivered_workers"]} ledger_count={x["ledger_count"]} final_status={x["state"]["status"]} RESULT={"PASS" if x["pass"] else "FAIL"}' for x in c)+"\n")
 (PROOF/"FAULT_MATRIX_RESULTS.txt").write_text(f'F0_CRASH_AFTER_CLAIM={"PASS" if a["pass"] else "FAIL"}\nF1_STALE_OWNER={"PASS" if b["pass"] else "FAIL"}\nF2_POST_APPEND_RECOVERY={"PASS" if d["pass"] else "FAIL"}\n'+"\n".join(f'F3_REPLAY_C{x["level"]}={"PASS" if x["pass"] else "FAIL"}' for x in r)+"\n")
 print("===== CONCURRENCY MATRIX ====="); print((PROOF/"CONCURRENCY_MATRIX.txt").read_text()); print("===== FAULT MATRIX ====="); print((PROOF/"FAULT_MATRIX_RESULTS.txt").read_text()); print("===== FINAL VERDICT ====="); print(json.dumps(v,indent=2))
 return 0 if v["V1_6_POSTGRES_MULTI_PROCESS_OUTBOX"]=="PASS" else 1
if __name__=="__main__": raise SystemExit(main())
