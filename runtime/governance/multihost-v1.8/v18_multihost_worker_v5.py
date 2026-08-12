from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2.extras import Json

RUN_ID = os.environ["V18_RUN_ID"]
DB_HOST = "aws-0-eu-central-1.pooler.supabase.com"
DB_PORT = 5432
DB_NAME = "postgres"
DB_USER = "postgres.laqpjkbddcozusftgpqy"
DB_PASSWORD = os.environ["SUPABASE_DB_PASSWORD"]

LEVELS = (2, 8, 16)
COORD_TABLE = "public.pms4u_v18_coordination"


def db_connect():
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        sslmode="require",
        connect_timeout=20,
    )


def install_sqlalchemy_url():
    from urllib.parse import quote
    os.environ["DATABASE_URL"] = (
        "postgresql+psycopg2://"
        f"{DB_USER}:{quote(DB_PASSWORD, safe='')}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}?sslmode=require"
    )


def ensure_coordination_table():
    conn = db_connect()
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {COORD_TABLE} (
            run_id text NOT NULL,
            level integer NOT NULL,
            host_id text NOT NULL,
            kind text NOT NULL,
            payload jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (run_id, level, host_id, kind)
        )
        """
    )
    conn.close()


def mark(level: int, host_id: str, kind: str, payload: dict):
    conn = db_connect()
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        f"""
        INSERT INTO {COORD_TABLE}
            (run_id, level, host_id, kind, payload, created_at)
        VALUES (%s, %s, %s, %s, %s, now())
        ON CONFLICT (run_id, level, host_id, kind)
        DO UPDATE SET payload=EXCLUDED.payload, created_at=now()
        """,
        (RUN_ID, level, host_id, kind, Json(payload)),
    )
    conn.close()


def get_mark(level: int, host_id: str, kind: str):
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        f"""
        SELECT payload
        FROM {COORD_TABLE}
        WHERE run_id=%s AND level=%s AND host_id=%s AND kind=%s
        """,
        (RUN_ID, level, host_id, kind),
    )
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None


def wait_mark(level: int, host_id: str, kind: str, timeout: int = 420):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = get_mark(level, host_id, kind)
        if value is not None:
            return value
        time.sleep(1)
    raise TimeoutError(
        f"Timeout waiting for {host_id}/{kind} at C{level}"
    )


def event_id(level: int) -> str:
    return f"PMS4U-V18-{RUN_ID}-C{level}"


def outbox_id(level: int) -> str:
    return f"OUTBOX-PMS4U-V18-{RUN_ID}-C{level}"


def entity_id(level: int) -> str:
    return f"ENTITY-PMS4U-V18-{RUN_ID}-C{level}"


def prepare_shared_schema_and_rows():
    install_sqlalchemy_url()

    from src.api.db_session import SessionLocal, init_db
    from src.db.models import GovernanceLedgerOutbox

    init_db()
    ensure_coordination_table()

    db = SessionLocal()

    for level in LEVELS:
        payload = {
            "event_id": event_id(level),
            "correlation_id": f"TRACE-{RUN_ID}-C{level}",
            "entity_id": entity_id(level),
            "from_state": "INTAKE",
            "to_state": "VERIFIED",
            "actor_id": "v1.8-multihost-harness",
            "authority_level": "Level_2",
            "authority_scope": "GENERAL_AUTHORIZATION",
            "verdict": "EXECUTE",
            "mutation_state": "COMMITTED",
            "reason": "PMS4U V1.8 Mac GitHub multi-host contention proof",
            "reason_code": "ADMISSIBLE",
            "evidence_id": f"EVID-{RUN_ID}-C{level}",
            "transition_id": f"TRX-{RUN_ID}-C{level}",
            "business_event_id": f"BE-{RUN_ID}-C{level}",
            "workflow_id": "PMS4U-V1.8",
            "domain_object_id": entity_id(level),
            "amount": None,
            "currency": None,
            "counterparty_id": None,
            "consequence_domain": "execution_governance",
        }

        payload_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        )

        existing = db.get(GovernanceLedgerOutbox, outbox_id(level))
        if existing is None:
            row = GovernanceLedgerOutbox(
                id=outbox_id(level),
                event_id=event_id(level),
                correlation_id=f"TRACE-{RUN_ID}-C{level}",
                entity_id=entity_id(level),
                transition_id=f"TRX-{RUN_ID}-C{level}",
                receipt_payload_json=payload_json,
                receipt_hash=hashlib.sha256(
                    payload_json.encode()
                ).hexdigest(),
                status="PENDING",
                attempt_count=0,
            )
            db.add(row)

    db.commit()
    db.close()

    mark(
        0,
        "mac",
        "PREPARED",
        {
            "levels": list(LEVELS),
            "prepared_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def child_targeted_dispatch(host_id, level, index, ledger_path, go_file, q):
    try:
        deadline = time.time() + 120
        while not Path(go_file).exists():
            if time.time() > deadline:
                raise TimeoutError("local start barrier timeout")
            time.sleep(0.01)

        install_sqlalchemy_url()
        os.environ["AUTHORITATIVE_LEDGER_PATH"] = ledger_path
        os.environ["APP_ENV"] = "test"

        from src.api.db_session import SessionLocal, init_db
        from src.db.models import GovernanceLedgerOutbox
        from src.api.main import (
            claim_authoritative_outbox_row,
            _dispatch_authoritative_outbox_row,
        )

        init_db()
        db = SessionLocal()

        claimed = claim_authoritative_outbox_row(
            db,
            outbox_id(level),
            f"{host_id}-C{level}-W{index}",
            lease_seconds=30,
        )

        if claimed is None:
            result = {
                "claimed": False,
                "delivered": False,
            }
        else:
            token = claimed.claim_token
            fresh = db.get(GovernanceLedgerOutbox, outbox_id(level))
            dispatched = _dispatch_authoritative_outbox_row(
                db,
                fresh,
                worker_id=f"{host_id}-C{level}-W{index}",
                claim_token=token,
                lease_seconds=30,
            )
            result = {
                "claimed": True,
                "delivered": bool(
                    dispatched
                    and dispatched.status == "DELIVERED"
                ),
            }

        db.close()
        q.put(
            {
                "ok": True,
                "worker_index": index,
                "result": result,
            }
        )

    except Exception as exc:
        q.put(
            {
                "ok": False,
                "worker_index": index,
                "error": repr(exc),
            }
        )


def count_event(path: Path, target_event: str) -> int:
    if not path.exists():
        return 0

    count = 0

    for line in path.read_text(errors="replace").splitlines():
        try:
            obj = json.loads(line)
        except Exception:
            continue

        if str(obj.get("event_id")) == target_event:
            count += 1

    return count


def launch_local_workers(host_id, level, workers, evidence_dir):
    evidence_dir.mkdir(parents=True, exist_ok=True)

    ledger_path = evidence_dir / f"{host_id}-C{level}-ledger.jsonl"
    go_file = evidence_dir / f"{host_id}-C{level}.go"

    for p in (ledger_path, go_file):
        try:
            p.unlink()
        except FileNotFoundError:
            pass

    q = mp.Queue()
    processes = []

    for idx in range(workers):
        p = mp.Process(
            target=child_targeted_dispatch,
            args=(
                host_id,
                level,
                idx,
                str(ledger_path),
                str(go_file),
                q,
            ),
        )
        p.start()
        processes.append(p)

    return {
        "host_id": host_id,
        "level": level,
        "workers": workers,
        "ledger_path": ledger_path,
        "go_file": go_file,
        "queue": q,
        "processes": processes,
        "evidence_dir": evidence_dir,
    }


def release_and_collect(bundle):
    bundle["go_file"].touch()

    outputs = []

    for _ in bundle["processes"]:
        try:
            outputs.append(bundle["queue"].get(timeout=150))
        except Exception as exc:
            outputs.append(
                {
                    "ok": False,
                    "worker_index": -1,
                    "error": repr(exc),
                }
            )

    for p in bundle["processes"]:
        p.join(timeout=30)

        if p.is_alive():
            p.terminate()
            p.join()

    delivered_workers = 0
    claimed_workers = 0

    for item in outputs:
        if not item.get("ok"):
            continue

        result = item.get("result") or {}

        if result.get("claimed"):
            claimed_workers += 1

        if result.get("delivered"):
            delivered_workers += 1

    ledger_count = count_event(
        bundle["ledger_path"],
        event_id(bundle["level"]),
    )

    summary = {
        "host_id": bundle["host_id"],
        "level": bundle["level"],
        "workers": bundle["workers"],
        "claimed_workers": claimed_workers,
        "delivered_workers": delivered_workers,
        "ledger_count": ledger_count,
        "outputs": outputs,
        "node": platform.node(),
        "platform": platform.platform(),
        "time_utc": datetime.now(timezone.utc).isoformat(),
    }

    summary_path = (
        bundle["evidence_dir"]
        / f"{bundle['host_id']}-C{bundle['level']}-summary.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, default=str)
    )

    return summary


def inspect_outbox(level):
    install_sqlalchemy_url()

    from src.api.db_session import SessionLocal, init_db
    from src.db.models import GovernanceLedgerOutbox

    init_db()
    db = SessionLocal()
    row = db.get(GovernanceLedgerOutbox, outbox_id(level))

    if row is None:
        result = {"exists": False}
    else:
        result = {
            "exists": True,
            "status": row.status,
            "event_id": row.event_id,
            "claimed_by": row.claimed_by,
            "claim_token_present": bool(row.claim_token),
            "attempt_count": row.attempt_count,
        }

    db.close()
    return result


def github_mode(args):
    ensure_coordination_table()

    identity = {
        "runner_name": os.environ.get("RUNNER_NAME"),
        "runner_os": os.environ.get("RUNNER_OS"),
        "runner_arch": os.environ.get("RUNNER_ARCH"),
        "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "node": platform.node(),
        "platform": platform.platform(),
    }

    mark(0, "github", "READY", identity)
    print("GITHUB_HOST_READY=PASS")

    for level in LEVELS:
        bundle = launch_local_workers(
            "github",
            level,
            level // 2,
            Path(args.evidence_dir),
        )

        mark(
            level,
            "github",
            "LEVEL_READY",
            {
                "workers": level // 2,
                "node": platform.node(),
            },
        )

        wait_mark(level, "mac", "GO", timeout=420)

        summary = release_and_collect(bundle)

        mark(level, "github", "RESULT", summary)

        print(
            f"GITHUB_C{level}: "
            f"claimed={summary['claimed_workers']} "
            f"delivered={summary['delivered_workers']} "
            f"ledger={summary['ledger_count']}"
        )

    mark(0, "github", "DONE", {"status": "PASS"})
    print("GITHUB_MULTIHOST_WORKER=PASS")


def mac_mode(args):
    ensure_coordination_table()

    mac_identity = {
        "node": platform.node(),
        "platform": platform.platform(),
    }

    mark(0, "mac", "READY", mac_identity)

    github_identity = wait_mark(
        0,
        "github",
        "READY",
        timeout=420,
    )

    evidence_dir = Path(args.evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    (evidence_dir / "HOST_IDENTITIES.json").write_text(
        json.dumps(
            {
                "mac": mac_identity,
                "github": github_identity,
            },
            indent=2,
        )
    )

    print("MAC_HOST_READY=PASS")
    print("GITHUB_HOST_READY_OBSERVED=PASS")

    matrix = []
    all_pass = True

    for level in LEVELS:
        local_bundle = launch_local_workers(
            "mac",
            level,
            level // 2,
            evidence_dir,
        )

        mark(
            level,
            "mac",
            "LEVEL_READY",
            {
                "workers": level // 2,
                "node": platform.node(),
            },
        )

        wait_mark(
            level,
            "github",
            "LEVEL_READY",
            timeout=420,
        )

        mark(
            level,
            "mac",
            "GO",
            {
                "released_at": datetime.now(
                    timezone.utc
                ).isoformat()
            },
        )

        local_summary = release_and_collect(local_bundle)

        remote_summary = wait_mark(
            level,
            "github",
            "RESULT",
            timeout=420,
        )

        state = inspect_outbox(level)

        total_claimed = (
            local_summary["claimed_workers"]
            + int(remote_summary["claimed_workers"])
        )

        total_delivered = (
            local_summary["delivered_workers"]
            + int(remote_summary["delivered_workers"])
        )

        total_ledger = (
            local_summary["ledger_count"]
            + int(remote_summary["ledger_count"])
        )

        passed = (
            total_claimed == 1
            and total_delivered == 1
            and total_ledger == 1
            and state.get("status") == "DELIVERED"
        )

        all_pass = all_pass and passed

        row = {
            "level": level,
            "mac_workers": level // 2,
            "github_workers": level // 2,
            "mac_claimed": local_summary["claimed_workers"],
            "github_claimed": int(remote_summary["claimed_workers"]),
            "total_claimed": total_claimed,
            "mac_delivered": local_summary["delivered_workers"],
            "github_delivered": int(remote_summary["delivered_workers"]),
            "total_delivered": total_delivered,
            "mac_ledger": local_summary["ledger_count"],
            "github_ledger": int(remote_summary["ledger_count"]),
            "total_ledger": total_ledger,
            "outbox_status": state.get("status"),
            "claimed_by": state.get("claimed_by"),
            "result": "PASS" if passed else "FAIL",
        }

        matrix.append(row)

        print(
            f"C{level}: "
            f"MAC={row['mac_workers']} "
            f"GITHUB={row['github_workers']} "
            f"CLAIMED={row['total_claimed']} "
            f"DELIVERED={row['total_delivered']} "
            f"LEDGER={row['total_ledger']} "
            f"STATUS={row['outbox_status']} "
            f"RESULT={row['result']}"
        )

    github_done = wait_mark(
        0,
        "github",
        "DONE",
        timeout=420,
    )

    verdict = {
        "TEST_TOPOLOGY":
            "Physical Mac host + GitHub-hosted Ubuntu VM + shared Supabase PostgreSQL",
        "POSTGRES_BACKEND":
            "Supabase PostgreSQL Session Pooler",
        "C2_MULTI_HOST_SINGLE_CLAIM":
            matrix[0]["result"],
        "C8_MULTI_HOST_SINGLE_CLAIM":
            matrix[1]["result"],
        "C16_MULTI_HOST_SINGLE_CLAIM":
            matrix[2]["result"],
        "MULTI_HOST_POSTGRES_CLAIMING":
            "PASS" if all_pass else "FAIL",
        "SINGLE_DELIVERY_ACROSS_TESTED_HOSTS":
            "PASS" if all_pass else "FAIL",
        "GITHUB_REMOTE_DONE":
            github_done.get("status"),
        "DISTRIBUTED_ATOMICITY":
            "UNVERIFIED",
        "MULTI_REGION_ATOMICITY":
            "UNVERIFIED",
    }

    (evidence_dir / "MULTI_HOST_MATRIX.json").write_text(
        json.dumps(matrix, indent=2)
    )

    (evidence_dir / "MULTI_HOST_MATRIX.txt").write_text(
        "\n".join(
            (
                f"C{x['level']} | "
                f"MAC={x['mac_workers']} | "
                f"GITHUB={x['github_workers']} | "
                f"CLAIMED={x['total_claimed']} | "
                f"DELIVERED={x['total_delivered']} | "
                f"LEDGER={x['total_ledger']} | "
                f"STATUS={x['outbox_status']} | "
                f"RESULT={x['result']}"
            )
            for x in matrix
        )
        + "\n"
    )

    (evidence_dir / "VERDICT.json").write_text(
        json.dumps(verdict, indent=2)
    )

    (evidence_dir / "VERDICT.txt").write_text(
        "\n".join(
            f"{key}={value}"
            for key, value in verdict.items()
        )
        + "\n"
    )

    print("===== FINAL VERDICT =====")
    print(json.dumps(verdict, indent=2))

    return 0 if all_pass else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        required=True,
        choices=("prepare", "github", "mac"),
    )
    parser.add_argument(
        "--evidence-dir",
        default="/tmp/pms4u-v18-evidence",
    )
    args = parser.parse_args()

    if args.mode == "prepare":
        prepare_shared_schema_and_rows()
        print("SHARED_DB_SCHEMA_READY=PASS")
        print("COORDINATION_TABLE_READY=PASS")
        return 0

    if args.mode == "github":
        github_mode(args)
        return 0

    return mac_mode(args)


if __name__ == "__main__":
    raise SystemExit(main())

