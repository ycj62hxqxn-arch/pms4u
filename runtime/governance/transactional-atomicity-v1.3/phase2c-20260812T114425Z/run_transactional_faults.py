import json
import os
import sqlite3
import subprocess
import sys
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

CASES = [
    ("CONTROL", None),
    ("F0_BEFORE_NONCE", "BEFORE_NONCE_PERSIST"),
    ("F1_AFTER_NONCE", "AFTER_NONCE_FLUSH"),
    ("F2_AFTER_EVENT", "AFTER_EVENT_FLUSH"),
    ("F3_AFTER_PROJECTION", "AFTER_PROJECTION_FLUSH"),
    ("F4_AFTER_DB_COMMIT", "AFTER_DB_COMMIT"),
    ("F5_BEFORE_LEDGER", "BEFORE_LEDGER_APPEND"),
]

def wait_ready(proc):
    for _ in range(60):
        if proc.poll() is not None:
            return False
        try:
            r = requests.get(f"{BASE_URL}/openapi.json", timeout=0.5)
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

def db_counts(db_path, entity_id):
    con = sqlite3.connect(db_path)
    cur = con.cursor()

    tables = {
        r[0]
        for r in cur.execute(
            "select name from sqlite_master where type='table'"
        ).fetchall()
    }

    def count(table):
        if table not in tables:
            return 0
        return cur.execute(f"select count(*) from {table}").fetchone()[0]

    nonce_count = count("governance_authority_nonces")
    event_count = count("governance_execution_events")

    projection_count = 0
    projection_state = None
    projection_version = None

    if "governance_projection_cache" in tables:
        row = cur.execute(
            "select current_state, projection_version "
            "from governance_projection_cache where entity_id=?",
            (entity_id,),
        ).fetchone()

        if row:
            projection_count = 1
            projection_state, projection_version = row

    con.close()

    return {
        "nonce_rows": nonce_count,
        "execution_events": event_count,
        "projection_rows_for_entity": projection_count,
        "projection_state": projection_state,
        "projection_version": projection_version,
    }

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
            "authority_request_id": payload["authority_request_id"],
            "authority_issued_at": payload["authority_issued_at"],
            "authority_expires_at": payload["authority_expires_at"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )

def run_case(name, fault):
    stamp = int(time.time() * 1000)
    entity = f"TXN-{name}-{stamp}"

    db = GOV / "runtime" / f"txn_v1_3_{name}_{stamp}.db"
    ledger = GOV / "runtime/test-ledgers" / f"txn_v1_3_{name}_{stamp}.jsonl"

    db.parent.mkdir(parents=True, exist_ok=True)
    ledger.parent.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db}"
    env["AUTHORITATIVE_LEDGER_PATH"] = str(ledger)
    env["APP_ENV"] = "test"

    if fault:
        env["PMS4U_FAULT_INJECTION"] = fault
    else:
        env.pop("PMS4U_FAULT_INJECTION", None)

    log_path = Path(os.environ["PROOF_DIR"]) / f"{name}.runtime.log"
    log = log_path.open("w")

    proc = subprocess.Popen(
        [
            str(PYTHON),
            "-m", "uvicorn",
            "src.api.main:app",
            "--host", "127.0.0.1",
            "--port", str(PORT),
        ],
        cwd=GOV,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )

    try:
        if not wait_ready(proc):
            raise RuntimeError(f"{name}: runtime failed to start")

        # bootstrap signing key mirrors current registry seed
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
            time.gmtime(now - 1)
        )
        expires = time.strftime(
            "%Y-%m-%dT%H:%M:%SZ",
            time.gmtime(now + 300)
        )

        payload = {
            "entity_id": entity,
            "requested_transition": "VERIFIED",
            "actor": "transactional-atomicity-v1.3",
            "authority_token": "compatibility-only",
            "reason": f"V1.3 {name}",
            "business_event_id": f"BE-{name}-{stamp}",
            "workflow_id": "TXN-ATOMICITY-V1.3",
            "domain_object_id": entity,
            "consequence_domain": "trade_compliance",
            "authority_public_key_id": pk_id,
            "authority_signature": "",
            "authority_nonce": f"NONCE-{name}-{stamp}",
            "authority_request_id": f"REQ-{name}-{stamp}",
            "authority_issued_at": issued,
            "authority_expires_at": expires,
        }

        msg = canonical_message(payload)
        payload["authority_signature"] = sk.sign(
            msg.encode()
        ).signature.hex()

        r = requests.post(
            f"{BASE_URL}/execution-request",
            json=payload,
            timeout=10,
        )

        try:
            response_json = r.json()
        except Exception:
            response_json = {"raw": r.text}

        time.sleep(0.25)

        counts = db_counts(db, entity)

        ledger_lines = 0
        if ledger.exists():
            ledger_lines = len(
                [x for x in ledger.read_text().splitlines() if x.strip()]
            )

        return {
            "case": name,
            "fault": fault,
            "http": r.status_code,
            "response": response_json,
            "db": str(db),
            "ledger": str(ledger),
            "ledger_lines": ledger_lines,
            **counts,
        }

    finally:
        stop(proc)
        log.close()

def main():
    results = []

    for name, fault in CASES:
        result = run_case(name, fault)
        results.append(result)
        print(json.dumps(result, indent=2))

    by = {r["case"]: r for r in results}

    # CONTROL
    c = by["CONTROL"]
    control_pass = (
        c["http"] == 201
        and c["nonce_rows"] == 1
        and c["execution_events"] == 1
        and c["projection_rows_for_entity"] == 1
        and c["projection_state"] == "VERIFIED"
        and c["projection_version"] == 1
        and c["ledger_lines"] == 1
    )

    # F0-F3 must roll database transaction back completely.
    rollback_pass = True
    for name in (
        "F0_BEFORE_NONCE",
        "F1_AFTER_NONCE",
        "F2_AFTER_EVENT",
        "F3_AFTER_PROJECTION",
    ):
        r = by[name]
        ok = (
            r["http"] == 500
            and r["nonce_rows"] == 0
            and r["execution_events"] == 0
            and r["projection_rows_for_entity"] == 0
            and r["ledger_lines"] == 0
        )
        r["rollback_pass"] = ok
        rollback_pass = rollback_pass and ok

    # F4/F5 occur after DB commit.
    postcommit_observed = True
    for name in ("F4_AFTER_DB_COMMIT", "F5_BEFORE_LEDGER"):
        r = by[name]
        ok = (
            r["http"] == 500
            and r["nonce_rows"] == 1
            and r["execution_events"] == 1
            and r["projection_rows_for_entity"] == 1
            and r["projection_state"] == "VERIFIED"
            and r["projection_version"] == 1
            and r["ledger_lines"] == 0
        )
        r["postcommit_boundary_observed"] = ok
        postcommit_observed = postcommit_observed and ok

    verdict = {
        "CONTROL_PASS": control_pass,
        "PRECOMMIT_ROLLBACK_F0_F3": rollback_pass,
        "POSTCOMMIT_DB_SURVIVES_F4_F5": postcommit_observed,
        "DATABASE_TRANSACTIONAL_ATOMICITY":
            "PASS" if control_pass and rollback_pass else "FAIL",
        "DATABASE_TO_LEDGER_ATOMICITY":
            "NOT_ATOMIC_OBSERVED"
            if postcommit_observed
            else "UNVERIFIED",
        "MULTI_PROCESS_ATOMICITY": "UNVERIFIED",
        "DISTRIBUTED_ATOMICITY": "UNVERIFIED",
    }

    proof = Path(os.environ["PROOF_DIR"])
    (proof / "results.json").write_text(
        json.dumps(results, indent=2)
    )
    (proof / "verdict.json").write_text(
        json.dumps(verdict, indent=2)
    )

    print("\n===== FINAL VERDICT =====")
    print(json.dumps(verdict, indent=2))

    if not control_pass or not rollback_pass:
        return 1

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
