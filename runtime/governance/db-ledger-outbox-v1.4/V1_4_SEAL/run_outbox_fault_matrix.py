import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

import nacl.encoding
import nacl.signing
import requests

ROOT = Path("/Users/alaaatia/pms4u")
GOV = ROOT / "governance-core"
PYTHON = ROOT / ".venv/bin/python"
PORT = 8010
BASE_URL = f"http://127.0.0.1:{PORT}"
PROOF = Path(os.environ["PROOF_DIR"])

CASES = [
    ("CONTROL", None),
    ("F0_BEFORE_OUTBOX_INSERT", "BEFORE_OUTBOX_INSERT"),
    ("F1_AFTER_OUTBOX_FLUSH", "AFTER_OUTBOX_FLUSH_BEFORE_DB_COMMIT"),
    ("F2_AFTER_DB_COMMIT", "AFTER_DB_COMMIT_BEFORE_DISPATCH"),
    (
        "F3_AFTER_LEDGER_APPEND",
        "AFTER_LEDGER_APPEND_BEFORE_OUTBOX_DELIVERED",
    ),
]


def wait_ready(proc):
    for _ in range(80):
        if proc.poll() is not None:
            return False
        try:
            r = requests.get(
                f"{BASE_URL}/openapi.json",
                timeout=0.5,
            )
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def table_exists(cur, table):
    return (
        cur.execute(
            "select 1 from sqlite_master "
            "where type='table' and name=?",
            (table,),
        ).fetchone()
        is not None
    )


def inspect_db(db_path, entity_id):
    con = sqlite3.connect(db_path)
    cur = con.cursor()

    result = {}

    for table in (
        "governance_authority_nonces",
        "governance_execution_events",
        "governance_projection_cache",
        "governance_ledger_outbox",
    ):
        if table_exists(cur, table):
            result[table] = cur.execute(
                f"select count(*) from {table}"
            ).fetchone()[0]
        else:
            result[table] = 0

    projection = None

    if table_exists(cur, "governance_projection_cache"):
        projection = cur.execute(
            "select current_state, projection_version "
            "from governance_projection_cache "
            "where entity_id=?",
            (entity_id,),
        ).fetchone()

    result["projection_state"] = (
        projection[0] if projection else None
    )
    result["projection_version"] = (
        projection[1] if projection else None
    )

    outbox = None

    if table_exists(cur, "governance_ledger_outbox"):
        outbox = cur.execute(
            "select id,event_id,status,attempt_count,last_error,"
            "delivered_at,receipt_payload_json "
            "from governance_ledger_outbox "
            "where entity_id=?",
            (entity_id,),
        ).fetchone()

    if outbox:
        result["outbox"] = {
            "id": outbox[0],
            "event_id": outbox[1],
            "status": outbox[2],
            "attempt_count": outbox[3],
            "last_error": outbox[4],
            "delivered_at": outbox[5],
            "receipt_payload_json": outbox[6],
        }
    else:
        result["outbox"] = None

    con.close()
    return result


def ledger_lines(path):
    if not path.exists():
        return []

    lines = []

    for raw in path.read_text().splitlines():
        if not raw.strip():
            continue
        try:
            lines.append(json.loads(raw))
        except Exception:
            lines.append({"_raw": raw})

    return lines


def canonical_message(payload):
    return json.dumps(
        {
            "entity_id": payload["entity_id"],
            "requested_transition": payload["requested_transition"],
            "actor": payload["actor"],
            "reason": payload["reason"],
            "consequence_domain": payload.get("consequence_domain"),
            "business_event_id": payload.get("business_event_id"),
            "workflow_id": payload.get("workflow_id"),
            "domain_object_id": payload.get("domain_object_id"),
            "authority_nonce": payload["authority_nonce"],
            "request_id": payload["request_id"],
            "authority_issued_at": payload["authority_issued_at"],
            "authority_expires_at": payload["authority_expires_at"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def start_runtime(db_path, ledger_path, fault, log_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["AUTHORITATIVE_LEDGER_PATH"] = str(ledger_path)
    env["APP_ENV"] = "test"

    if fault:
        env["PMS4U_FAULT_INJECTION"] = fault
    else:
        env.pop("PMS4U_FAULT_INJECTION", None)

    log = log_path.open("a")

    proc = subprocess.Popen(
        [
            str(PYTHON),
            "-m",
            "uvicorn",
            "src.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
        ],
        cwd=GOV,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )

    if not wait_ready(proc):
        stop(proc)
        log.close()
        raise RuntimeError("runtime failed to start")

    return proc, log


def build_payload(name, stamp, entity):
    sk = nacl.signing.SigningKey(
        b"0123456789abcdef0123456789abcdef"
    )
    vk = sk.verify_key

    pk_id = "gov_pk_" + vk.encode(
        encoder=nacl.encoding.HexEncoder
    ).decode()[:12]

    now = time.time()

    issued = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ",
        time.gmtime(now - 1),
    )

    expires = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ",
        time.gmtime(now + 300),
    )

    payload = {
        "entity_id": entity,
        "requested_transition": "VERIFIED",
        "actor": "outbox-v1.4-proof",
        "authority_token": "compatibility-only",
        "reason": f"V1.4 {name}",
        "business_event_id": f"BE-{name}-{stamp}",
        "workflow_id": "OUTBOX-V1.4",
        "domain_object_id": entity,
        "consequence_domain": "trade_compliance",
        "authority_public_key_id": pk_id,
        "authority_signature": "",
        "authority_nonce": f"NONCE-{name}-{stamp}",
        "request_id": f"REQ-{name}-{stamp}",
        "authority_issued_at": issued,
        "authority_expires_at": expires,
    }

    msg = canonical_message(payload)

    payload["authority_signature"] = sk.sign(
        msg.encode()
    ).signature.hex()

    return payload


def execute_case(name, fault):
    stamp = int(time.time() * 1000)
    entity = f"OUTBOX-{name}-{stamp}"

    db = GOV / "runtime" / f"outbox_v1_4_{name}_{stamp}.db"
    ledger = (
        GOV
        / "runtime/test-ledgers"
        / f"outbox_v1_4_{name}_{stamp}.jsonl"
    )

    db.parent.mkdir(parents=True, exist_ok=True)
    ledger.parent.mkdir(parents=True, exist_ok=True)

    log_path = PROOF / f"{name}.runtime.log"

    proc, log = start_runtime(
        db,
        ledger,
        fault,
        log_path,
    )

    try:
        payload = build_payload(
            name,
            stamp,
            entity,
        )

        r = requests.post(
            f"{BASE_URL}/execution-request",
            json=payload,
            timeout=10,
        )

        try:
            response = r.json()
        except Exception:
            response = {"raw": r.text}

        time.sleep(0.2)

    finally:
        stop(proc)
        log.close()

    state = inspect_db(db, entity)
    lines = ledger_lines(ledger)

    return {
        "case": name,
        "fault": fault,
        "entity_id": entity,
        "db": str(db),
        "ledger": str(ledger),
        "http": r.status_code,
        "response": response,
        "db_state": state,
        "ledger_count": len(lines),
        "ledger_entries": lines,
    }


def dispatch_recovery(case_result):
    db = Path(case_result["db"])
    ledger = Path(case_result["ledger"])
    entity = case_result["entity_id"]

    script = r'''
import json
import os

from src.api.db_session import SessionLocal
from src.api.main import dispatch_pending_authoritative_outbox

db = SessionLocal()

try:
    result = dispatch_pending_authoritative_outbox(db)
    print(json.dumps(result, indent=2))
finally:
    db.close()
'''

    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db}"
    env["AUTHORITATIVE_LEDGER_PATH"] = str(ledger)
    env["APP_ENV"] = "test"
    env.pop("PMS4U_FAULT_INJECTION", None)

    r = subprocess.run(
        [str(PYTHON), "-c", script],
        cwd=GOV,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )

    state = inspect_db(db, entity)
    lines = ledger_lines(ledger)

    return {
        "exit_code": r.returncode,
        "stdout": r.stdout,
        "stderr": r.stderr,
        "db_state": state,
        "ledger_count": len(lines),
        "ledger_entries": lines,
    }


def main():
    results = []

    for name, fault in CASES:
        result = execute_case(name, fault)
        results.append(result)

        print("\n====", name, "====")
        print(json.dumps(result, indent=2))

    by = {x["case"]: x for x in results}

    control = by["CONTROL"]

    control_pass = (
        control["http"] == 201
        and control["db_state"]["governance_authority_nonces"] == 1
        and control["db_state"]["governance_execution_events"] == 1
        and control["db_state"]["governance_projection_cache"] == 1
        and control["db_state"]["governance_ledger_outbox"] == 1
        and control["db_state"]["projection_state"] == "VERIFIED"
        and control["db_state"]["projection_version"] == 1
        and control["db_state"]["outbox"]["status"] == "DELIVERED"
        and control["ledger_count"] == 1
    )

    rollback_pass = True

    for name in (
        "F0_BEFORE_OUTBOX_INSERT",
        "F1_AFTER_OUTBOX_FLUSH",
    ):
        r = by[name]
        s = r["db_state"]

        ok = (
            r["http"] == 500
            and s["governance_authority_nonces"] == 0
            and s["governance_execution_events"] == 0
            and s["governance_projection_cache"] == 0
            and s["governance_ledger_outbox"] == 0
            and r["ledger_count"] == 0
        )

        r["rollback_pass"] = ok
        rollback_pass = rollback_pass and ok

    f2 = by["F2_AFTER_DB_COMMIT"]
    s2 = f2["db_state"]

    f2_initial_pass = (
        f2["http"] == 500
        and s2["governance_authority_nonces"] == 1
        and s2["governance_execution_events"] == 1
        and s2["governance_projection_cache"] == 1
        and s2["governance_ledger_outbox"] == 1
        and s2["outbox"]["status"] == "PENDING"
        and f2["ledger_count"] == 0
    )

    f2_recovery = dispatch_recovery(f2)

    f2_recovery_pass = (
        f2_recovery["exit_code"] == 0
        and f2_recovery["db_state"]["outbox"]["status"] == "DELIVERED"
        and f2_recovery["ledger_count"] == 1
    )

    f3 = by["F3_AFTER_LEDGER_APPEND"]
    s3 = f3["db_state"]

    f3_initial_pass = (
        f3["http"] == 500
        and s3["governance_ledger_outbox"] == 1
        and s3["outbox"]["status"] == "PENDING"
        and f3["ledger_count"] == 1
    )

    f3_recovery = dispatch_recovery(f3)

    f3_recovery_pass = (
        f3_recovery["exit_code"] == 0
        and f3_recovery["db_state"]["outbox"]["status"] == "DELIVERED"
        and f3_recovery["ledger_count"] == 1
    )

    # Repeated dispatcher idempotency.
    f4_repeat = dispatch_recovery(f3)

    f4_pass = (
        f4_repeat["exit_code"] == 0
        and f4_repeat["db_state"]["outbox"]["status"] == "DELIVERED"
        and f4_repeat["ledger_count"] == 1
    )

    # Process-restart recovery:
    # create another F2 case, stop runtime, then recover in fresh process.
    restart_case = execute_case(
        "F5_PROCESS_RESTART",
        "AFTER_DB_COMMIT_BEFORE_DISPATCH",
    )

    restart_initial = restart_case["db_state"]

    restart_initial_pass = (
        restart_case["http"] == 500
        and restart_initial["governance_ledger_outbox"] == 1
        and restart_initial["outbox"]["status"] == "PENDING"
        and restart_case["ledger_count"] == 0
    )

    restart_recovery = dispatch_recovery(restart_case)

    restart_pass = (
        restart_recovery["exit_code"] == 0
        and restart_recovery["db_state"]["outbox"]["status"] == "DELIVERED"
        and restart_recovery["ledger_count"] == 1
    )

    verdict = {
        "CONTROL_PASS": control_pass,
        "OUTBOX_INTENT_ATOMIC_WITH_EXECUTION": (
            "PASS" if rollback_pass else "FAIL"
        ),
        "POSTCOMMIT_PENDING_SURVIVES": (
            "PASS" if f2_initial_pass else "FAIL"
        ),
        "DB_TO_LEDGER_HANDOFF_RECOVERABLE": (
            "PASS"
            if f2_initial_pass and f2_recovery_pass
            else "FAIL"
        ),
        "LEDGER_DELIVERY_IDEMPOTENT": (
            "PASS"
            if f3_initial_pass and f3_recovery_pass and f4_pass
            else "FAIL"
        ),
        "LEDGER_DELIVERY_RETRYABLE": (
            "PASS"
            if f2_recovery_pass and f3_recovery_pass
            else "FAIL"
        ),
        "PROCESS_RESTART_RECOVERY": (
            "PASS"
            if restart_initial_pass and restart_pass
            else "FAIL"
        ),
        "DISTRIBUTED_ATOMICITY": "UNVERIFIED",
    }

    proof = PROOF

    (proof / "results.json").write_text(
        json.dumps(
            {
                "cases": results,
                "f2_recovery": f2_recovery,
                "f3_recovery": f3_recovery,
                "f4_repeat": f4_repeat,
                "restart_case": restart_case,
                "restart_recovery": restart_recovery,
            },
            indent=2,
        )
    )

    (proof / "verdict.json").write_text(
        json.dumps(verdict, indent=2)
    )

    print("\n===== FINAL VERDICT =====")
    print(json.dumps(verdict, indent=2))

    required = [
        control_pass,
        rollback_pass,
        f2_initial_pass,
        f2_recovery_pass,
        f3_initial_pass,
        f3_recovery_pass,
        f4_pass,
        restart_initial_pass,
        restart_pass,
    ]

    return 0 if all(required) else 1


if __name__ == "__main__":
    raise SystemExit(main())
