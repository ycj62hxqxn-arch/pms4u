import json
import os
import subprocess
import uuid
from pathlib import Path

ROOT = Path("/Users/alaaatia/pms4u")
PROOF = Path(os.environ["PROOF_DIR"])
NETWORK = os.environ["V17_NETWORK"]
IMAGE = os.environ["V17_IMAGE"]
LEDGER_DIR = Path(os.environ["TEST_LEDGER_DIR"])
STAMP = os.environ["V17_STAMP"]

DBURL = "postgresql+psycopg://pms4u:pms4u_v17_test_only@postgres:5432/pms4u_v17"

INIT_CODE = r"""
import json, os, hashlib
from src.api.db_session import SessionLocal, init_db
from src.db.models import GovernanceLedgerOutbox

init_db()
db = SessionLocal()

payload = {
    "event_id": os.environ["EVENT_ID"],
    "correlation_id": "TRACE-V17",
    "entity_id": os.environ["ENTITY_ID"],
    "from_state": "INTAKE",
    "to_state": "VERIFIED",
    "actor_id": "v1.7-multicontainer-harness",
    "authority_level": "Level_2",
    "authority_scope": "GENERAL_AUTHORIZATION",
    "verdict": "EXECUTE",
    "mutation_state": "COMMITTED",
    "reason": "V1.7 multi-container contention proof",
    "reason_code": "ADMISSIBLE",
    "evidence_id": "EVID-V17",
    "transition_id": "TRX-V17",
    "business_event_id": "BE-V17",
    "workflow_id": "WF-V17",
    "domain_object_id": os.environ["ENTITY_ID"],
    "amount": None,
    "currency": None,
    "counterparty_id": None,
    "consequence_domain": "trade_compliance",
}

payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))

row = GovernanceLedgerOutbox(
    id=os.environ["OUTBOX_ID"],
    event_id=os.environ["EVENT_ID"],
    correlation_id="TRACE-V17",
    entity_id=os.environ["ENTITY_ID"],
    transition_id="TRX-V17",
    receipt_payload_json=payload_json,
    receipt_hash=hashlib.sha256(payload_json.encode()).hexdigest(),
    status="PENDING",
    attempt_count=0,
)

db.add(row)
db.commit()
db.close()

print("INIT=PASS")
"""

WORKER_CODE = r"""
import json, os
from src.api.db_session import SessionLocal, init_db
from src.api.main import dispatch_pending_authoritative_outbox

init_db()
db = SessionLocal()
try:
    result = dispatch_pending_authoritative_outbox(
        db,
        limit=1,
        worker_id=os.environ["WORKER_ID"],
        lease_seconds=30,
    )
    print(json.dumps(result, sort_keys=True))
finally:
    db.close()
"""

INSPECT_CODE = r"""
import json, os
from sqlalchemy import select
from src.api.db_session import SessionLocal, init_db
from src.db.models import GovernanceLedgerOutbox

init_db()
db = SessionLocal()
try:
    row = db.execute(
        select(GovernanceLedgerOutbox).where(
            GovernanceLedgerOutbox.id == os.environ["OUTBOX_ID"]
        )
    ).scalar_one()

    print(json.dumps({
        "status": row.status,
        "claimed_by": row.claimed_by,
        "claim_token": row.claim_token,
        "delivered_at": (
            row.delivered_at.isoformat()
            if row.delivered_at else None
        ),
    }))
finally:
    db.close()
"""

def docker_run(name, code, env, detach=False):
    cmd = [
        "docker", "run", "--rm",
        "--name", name,
        "--label", f"pms4u.v17={STAMP}",
        "--network", NETWORK,
        "-v", f"{ROOT}:/workspace",
        "-v", f"{LEDGER_DIR}:{LEDGER_DIR}",
        "-w", "/workspace/governance-core",
    ]

    for key, value in env.items():
        cmd.extend(["-e", f"{key}={value}"])

    cmd.extend([IMAGE, "python", "-c", code])

    if detach:
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=180,
    )

def make_ids(prefix):
    return {
        "OUTBOX_ID": f"OUTBOX-{prefix}-{uuid.uuid4().hex}",
        "EVENT_ID": f"EVENT-{prefix}-{uuid.uuid4().hex}",
        "ENTITY_ID": f"ENTITY-{prefix}-{uuid.uuid4().hex}",
    }

def ledger_count(path, event_id):
    p = Path(path)
    if not p.exists():
        return 0

    count = 0
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        try:
            if str(json.loads(line).get("event_id")) == event_id:
                count += 1
        except Exception:
            pass
    return count

def race(level):
    ids = make_ids(f"C{level}")

    # Use a host path that is also bind-mounted into each worker container.
    ledger_host = LEDGER_DIR / f"C{level}-{uuid.uuid4().hex}.jsonl"
    ledger_container = str(ledger_host)

    base_env = {
        **ids,
        "DATABASE_URL": DBURL,
        "AUTHORITATIVE_LEDGER_PATH": ledger_container,
        "APP_ENV": "test",
        "PYTHONPATH": "/workspace/governance-core:/workspace/governance-sdk",
    }

    init = docker_run(
        f"v17-init-{level}-{uuid.uuid4().hex[:6]}",
        INIT_CODE,
        base_env,
    )
    if init.returncode != 0:
        raise RuntimeError(
            f"C{level} init failed\nSTDOUT:\n{init.stdout}\nSTDERR:\n{init.stderr}"
        )

    barrier_host = PROOF / f"barrier-{level}-{uuid.uuid4().hex}"
    barrier_container = "/workspace/" + str(barrier_host.relative_to(ROOT))

    procs = []

    for i in range(level):
        env = {
            **base_env,
            "WORKER_ID": f"NODE-C{level}-{i}",
        }

        code = (
            "import os,time\n"
            f"p={barrier_container!r}\n"
            "while not os.path.exists(p): time.sleep(0.01)\n"
            + WORKER_CODE
        )

        procs.append(
            docker_run(
                f"v17-c{level}-{i}-{uuid.uuid4().hex[:6]}",
                code,
                env,
                detach=True,
            )
        )

    barrier_host.touch()

    workers = []

    for p in procs:
        try:
            out, err = p.communicate(timeout=120)
            workers.append({
                "rc": p.returncode,
                "stdout": out,
                "stderr": err,
            })
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
            workers.append({
                "rc": 124,
                "stdout": out,
                "stderr": err + "\nTIMEOUT",
            })

    delivered_workers = 0

    for worker in workers:
        if worker["rc"] != 0:
            continue
        try:
            payload = json.loads(
                worker["stdout"].strip().splitlines()[-1]
            )
            if payload.get("delivered") == 1:
                delivered_workers += 1
        except Exception:
            pass

    inspected = docker_run(
        f"v17-inspect-{level}-{uuid.uuid4().hex[:6]}",
        INSPECT_CODE,
        base_env,
    )

    if inspected.returncode != 0:
        raise RuntimeError(
            f"C{level} inspect failed\n"
            f"STDOUT:\n{inspected.stdout}\nSTDERR:\n{inspected.stderr}"
        )

    state = json.loads(
        inspected.stdout.strip().splitlines()[-1]
    )

    count = ledger_count(
        ledger_host,
        ids["EVENT_ID"],
    )

    passed = (
        delivered_workers == 1
        and count == 1
        and state["status"] == "DELIVERED"
    )

    return {
        "level": level,
        "delivered_workers": delivered_workers,
        "ledger_count": count,
        "state": state,
        "pass": passed,
        "workers": workers,
    }

def main():
    results = [
        race(2),
        race(8),
        race(16),
    ]

    verdict = {
        "TEST_TOPOLOGY": "Independent Docker worker containers on one physical host",
        "POSTGRES_BACKEND": "PostgreSQL",
        "C2_MULTI_CONTAINER_SINGLE_DELIVERY":
            "PASS" if results[0]["pass"] else "FAIL",
        "C8_MULTI_CONTAINER_SINGLE_DELIVERY":
            "PASS" if results[1]["pass"] else "FAIL",
        "C16_MULTI_CONTAINER_SINGLE_DELIVERY":
            "PASS" if results[2]["pass"] else "FAIL",
        "MULTI_CONTAINER_POSTGRES_CLAIMING":
            "PASS" if all(r["pass"] for r in results) else "FAIL",
        "MULTI_HOST_ATOMICITY": "UNVERIFIED",
        "DISTRIBUTED_ATOMICITY": "UNVERIFIED",
    }

    (PROOF / "results.json").write_text(
        json.dumps(results, indent=2)
    )

    (PROOF / "verdict.json").write_text(
        json.dumps(verdict, indent=2)
    )

    matrix = []
    for result in results:
        matrix.append(
            f'C{result["level"]}: '
            f'delivered={result["delivered_workers"]} '
            f'ledger={result["ledger_count"]} '
            f'status={result["state"]["status"]} '
            f'RESULT={"PASS" if result["pass"] else "FAIL"}'
        )

    (PROOF / "MULTI_CONTAINER_MATRIX.txt").write_text(
        "\n".join(matrix) + "\n"
    )

    print("===== MULTI-CONTAINER MATRIX =====")
    print((PROOF / "MULTI_CONTAINER_MATRIX.txt").read_text())

    print("===== FINAL VERDICT =====")
    print(json.dumps(verdict, indent=2))

    return (
        0
        if verdict["MULTI_CONTAINER_POSTGRES_CLAIMING"] == "PASS"
        else 1
    )

if __name__ == "__main__":
    raise SystemExit(main())
