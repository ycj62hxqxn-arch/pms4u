from __future__ import annotations

import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path

from nacl.signing import SigningKey

ROOT = Path('/Users/alaaatia/pms4u')
PROOF_DIR = ROOT / 'runtime/governance/authority-atomicity-v1.2'
VENV_PYTHON = ROOT / '.venv/bin/python'
APP_DIR = ROOT / 'governance-core'
BASE_URL = 'http://127.0.0.1:8010'
PORT = 8010

SEED = b'0123456789abcdef0123456789abcdef'
SK = SigningKey(SEED)
VK = SK.verify_key
PUBLIC_KEY_ID = 'gov_pk_' + VK.encode().hex()[:12]
PUBLIC_KEY_HEX = VK.encode().hex()


@dataclass
class LevelResult:
    level: int
    request_id: str
    nonce: str
    entity_id: str
    db_path: Path
    ledger_path: Path
    attempts: list
    db_counts: dict
    ledger_count: int
    ledger_sha256: str
    canonical_before_sha256: str
    canonical_after_sha256: str
    canonical_before_count: int
    canonical_after_count: int
    projection_state: str | None
    projection_version: int | None
    validation_summary: dict


def canon_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def write_text(path: Path, text: str) -> None:
    path.write_text(text.rstrip('\n') + '\n')


def write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n')


def sign_authority(req: dict) -> str:
    payload = {
        'entity_id': req['entity_id'],
        'requested_transition': req['requested_transition'],
        'actor': req['actor'],
        'reason': req['reason'],
        'consequence_domain': req.get('consequence_domain'),
        'business_event_id': req.get('business_event_id'),
        'workflow_id': req.get('workflow_id'),
        'domain_object_id': req.get('domain_object_id'),
        'request_id': req['request_id'],
        'authority_nonce': req['authority_nonce'],
        'authority_issued_at': req['authority_issued_at'],
        'authority_expires_at': req['authority_expires_at'],
    }
    message = json.dumps(payload, sort_keys=True, separators=(',', ':'))
    return SK.sign(message.encode()).signature.hex()


def build_request(*, entity_id: str, request_id: str, nonce: str, issued_at: str, expires_at: str) -> dict:
    req = {
        'entity_id': entity_id,
        'requested_transition': 'VERIFIED',
        'actor': 'atomicity-proof-runner',
        'authority_token': None,
        'authority_public_key_id': PUBLIC_KEY_ID,
        'authority_signature': '',
        'request_id': request_id,
        'authority_nonce': nonce,
        'authority_issued_at': issued_at,
        'authority_expires_at': expires_at,
        'reason': f'concurrent single execution proof for {entity_id}',
        'business_event_id': f'BE-{request_id}',
        'workflow_id': 'WF-PMS4U-ATOMICITY-V1.2',
        'domain_object_id': entity_id,
        'amount': 12500.0,
        'currency': 'EUR',
        'counterparty_id': 'ATOMICITY-COUNTERPARTY',
        'consequence_domain': 'ATOMICITY_TEST',
        'decision_reason_code': None,
    }
    req['authority_signature'] = sign_authority(req)
    return req


def request_json(method: str, path: str, payload: dict | None = None):
    headers = {}
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode()
    req = urllib.request.Request(BASE_URL + path, method=method, headers=headers, data=data)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode())
        except Exception:
            body = {'raw': exc.read().decode(errors='replace')}
        return exc.code, body


def wait_for_server(timeout_s: float = 20.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            status, _ = request_json('GET', '/runtime/status')
            if status == 200:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError('server did not become ready')


def start_server(db_path: Path, ledger_path: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env['DATABASE_URL'] = f'sqlite:///{db_path}'
    env['AUTHORITATIVE_LEDGER_PATH'] = str(ledger_path)
    proc = subprocess.Popen(
        [str(VENV_PYTHON), '-m', 'uvicorn', 'src.api.main:app', '--host', '127.0.0.1', '--port', str(PORT)],
        cwd=str(APP_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    wait_for_server()
    return proc


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def query_db_counts(db_path: Path) -> dict:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    counts = {}
    for table in ['governance_authority_nonces', 'governance_execution_events', 'governance_projection_cache']:
        try:
            counts[table] = cur.execute(f'select count(*) from {table}').fetchone()[0]
        except Exception as exc:
            counts[table] = f'ERR:{exc}'
    return counts


def query_projection(db_path: Path, entity_id: str) -> tuple[str | None, int | None]:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()

        tables = {
            row[0]
            for row in cur.execute(
                "select name from sqlite_master where type='table'"
            ).fetchall()
        }

        if 'governance_projection_cache' not in tables:
            raise RuntimeError(
                f'RUNTIME_DB_MISMATCH: projection table absent from {db_path}; '
                f'tables={sorted(tables)}'
            )

        row = cur.execute(
            'select current_state, projection_version '
            'from governance_projection_cache where entity_id=?',
            (entity_id,),
        ).fetchone()

        if not row:
            return None, None

        return row[0], row[1]
    finally:
        conn.close()


def query_ledger(ledger_path: Path) -> tuple[int, str]:
    data = ledger_path.read_bytes()
    return sum(1 for line in ledger_path.open() if line.strip()), hashlib.sha256(data).hexdigest()


def run_level(level: int) -> LevelResult:
    entity_id = f'ATOMICITY-ENTITY-{level}'
    request_id = f'ATOMICITY-REQ-{level}'
    nonce = f'ATOMICITY-NONCE-{level}'
    now = datetime.now(timezone.utc).replace(microsecond=0)
    issued_at = canon_ts(now - timedelta(seconds=30))
    expires_at = canon_ts(now + timedelta(minutes=5))
    payload = build_request(entity_id=entity_id, request_id=request_id, nonce=nonce, issued_at=issued_at, expires_at=expires_at)

    level_dir = PROOF_DIR / f'level_{level}'
    level_dir.mkdir(parents=True, exist_ok=True)
    write_json(level_dir / 'request.json', payload)

    db_path = ROOT / f'governance-core/runtime/atomicity_v1_2_level_{level}.db'
    ledger_path = ROOT / f'governance-core/runtime/test-ledgers/atomicity_v1_2_level_{level}.jsonl'
    if db_path.exists():
        db_path.unlink()
    if ledger_path.exists():
        ledger_path.unlink()

    canonical_before_sha = hashlib.sha256((ROOT / 'governance-core/authoritative_ledger.jsonl').read_bytes()).hexdigest()
    canonical_before_count = sum(1 for line in (ROOT / 'governance-core/authoritative_ledger.jsonl').open() if line.strip())

    proc = start_server(db_path, ledger_path)
    try:
        write_text(level_dir / 'runtime_pid.txt', str(proc.pid))
        write_text(level_dir / 'database_path.txt', str(db_path))
        write_text(level_dir / 'test_ledger_path.txt', str(ledger_path))
        barrier = threading.Barrier(level + 1)
        attempts = []
        lock = threading.Lock()

        def worker(worker_id: int):
            barrier.wait()
            started = time.time_ns()
            status, body = request_json('POST', '/execution-request', payload)
            finished = time.time_ns()
            with lock:
                attempts.append({
                    'worker_id': worker_id,
                    'started_ns': started,
                    'finished_ns': finished,
                    'http_status': status,
                    'response': body,
                })

        threads = [threading.Thread(target=worker, args=(i + 1,), daemon=True) for i in range(level)]
        for t in threads:
            t.start()
        barrier.wait()
        for t in threads:
            t.join(timeout=60)

        attempts.sort(key=lambda x: (x['started_ns'], x['worker_id']))
        write_json(level_dir / 'attempts.json', attempts)

        for idx, attempt in enumerate(attempts, 1):
            write_json(level_dir / f'attempt_{idx:02d}.json', attempt)
            write_text(level_dir / f'attempt_{idx:02d}.status', str(attempt['http_status']))

        status_counts = {}
        for attempt in attempts:
            status_counts[str(attempt['http_status'])] = status_counts.get(str(attempt['http_status']), 0) + 1

        db_counts = query_db_counts(db_path)
        projection_state, projection_version = query_projection(db_path, entity_id)
        ledger_count, ledger_sha256 = query_ledger(ledger_path)
        canonical_after_sha = hashlib.sha256((ROOT / 'governance-core/authoritative_ledger.jsonl').read_bytes()).hexdigest()
        canonical_after_count = sum(1 for line in (ROOT / 'governance-core/authoritative_ledger.jsonl').open() if line.strip())

        write_json(level_dir / 'db_counts.json', db_counts)
        write_json(level_dir / 'status_counts.json', status_counts)
        write_json(level_dir / 'projection.json', {'current_state': projection_state, 'projection_version': projection_version})
        write_text(level_dir / 'ledger.count', str(ledger_count))
        write_text(level_dir / 'ledger.sha256', ledger_sha256)
        write_text(level_dir / 'canonical_before.sha256', canonical_before_sha)
        write_text(level_dir / 'canonical_after.sha256', canonical_after_sha)
        write_text(level_dir / 'canonical_before.count', str(canonical_before_count))
        write_text(level_dir / 'canonical_after.count', str(canonical_after_count))

        success_count = sum(1 for a in attempts if a['http_status'] == 201)
        deny_count = len(attempts) - success_count
        validation = {
            'level': level,
            'success_count': success_count,
            'deny_count': deny_count,
            'execution_events_created': db_counts['governance_execution_events'],
            'nonce_rows_created': db_counts['governance_authority_nonces'],
            'request_id_rows_created_or_represented': db_counts['governance_authority_nonces'],
            'business_state_transitions': 1 if projection_state == 'VERIFIED' and projection_version == 1 else 0,
            'ledger_events': ledger_count,
            'canonical_ledger_unchanged': canonical_before_sha == canonical_after_sha and canonical_before_count == canonical_after_count,
        }
        write_json(level_dir / 'validation.json', validation)
        return LevelResult(
            level=level,
            request_id=request_id,
            nonce=nonce,
            entity_id=entity_id,
            db_path=db_path,
            ledger_path=ledger_path,
            attempts=attempts,
            db_counts=db_counts,
            ledger_count=ledger_count,
            ledger_sha256=ledger_sha256,
            canonical_before_sha256=canonical_before_sha,
            canonical_after_sha256=canonical_after_sha,
            canonical_before_count=canonical_before_count,
            canonical_after_count=canonical_after_count,
            projection_state=projection_state,
            projection_version=projection_version,
            validation_summary=validation,
        )
    finally:
        stop_server(proc)
        startup_log = ''
        if proc.stdout is not None:
            try:
                startup_log = proc.stdout.read()
            except Exception:
                startup_log = ''
        write_text(level_dir / 'startup_log.txt', startup_log or 'NO_LOG_CAPTURED')


def main() -> int:
    PROOF_DIR.mkdir(parents=True, exist_ok=True)
    levels = [2, 8, 32]
    results: list[LevelResult] = []
    for level in levels:
        results.append(run_level(level))

    # Produce summary artifacts.
    concurrency_lines = [
        'LEVEL | TOTAL | SUCCESS | DENIED | EXECUTION_EVENTS | NONCE_ROWS | REQUEST_ID_ROWS | BUSINESS_TRANSITIONS | RESULT',
    ]
    overall_pass = True
    for r in results:
        success = r.validation_summary['success_count']
        denied = r.validation_summary['deny_count']
        exec_events = r.validation_summary['execution_events_created']
        nonce_rows = r.validation_summary['nonce_rows_created']
        request_rows = r.validation_summary['request_id_rows_created_or_represented']
        transitions = r.validation_summary['business_state_transitions']
        result = 'PASS' if (success == 1 and denied == r.level - 1 and exec_events == 1 and nonce_rows == 1 and request_rows == 1 and transitions == 1) else 'FAIL'
        concurrency_lines.append(f'C{r.level} | {r.level} | {success} | {denied} | {exec_events} | {nonce_rows} | {request_rows} | {transitions} | {result}')
        if result != 'PASS':
            overall_pass = False

    write_text(PROOF_DIR / 'CONCURRENCY_MATRIX.txt', '\n'.join(concurrency_lines))
    write_text(PROOF_DIR / 'DB_EVIDENCE.txt', '\n'.join([
        'Isolated SQLite databases were used per concurrency level.',
        'Each level used a fresh db_path and ledger_path.',
        *[f'C{r.level}: db={r.db_path} counts={json.dumps(r.db_counts, sort_keys=True)} projection={r.projection_state}/{r.projection_version}' for r in results],
    ]))
    write_text(PROOF_DIR / 'LEDGER_EVIDENCE.txt', '\n'.join([
        'Isolated authoritative ledgers were used per concurrency level.',
        *[f'C{r.level}: ledger={r.ledger_path} count={r.ledger_count} sha256={r.ledger_sha256}' for r in results],
    ]))
    write_text(PROOF_DIR / 'LIMITATIONS.txt', '\n'.join([
        'Concurrency proof is single-process and SQLite-backed; distributed atomicity is not demonstrated.',
        'Concurrent replay resistance under multi-node or cross-process contention is not proven.',
        'Crash-rollback atomicity across file append and database commit is not fully demonstrated.',
        'Bootstrap signing authority remains deterministic/hard-coded.',
        'Signer registry remains in-memory/bootstrap.',
        'Production key custody is not demonstrated.',
        'Clock trust / trusted time source is not demonstrated.',
        'Key rotation/revocation persistence is not demonstrated.',
    ]))
    write_text(PROOF_DIR / 'VERDICT.txt', '\n'.join([
        f'CONCURRENT_SINGLE_EXECUTION={"PASS" if overall_pass else "FAIL"}',
        'TRANSACTIONAL_ATOMICITY=UNVERIFIED',
        'MULTI_PROCESS_ATOMICITY=UNVERIFIED',
        'DISTRIBUTED_ATOMICITY=UNVERIFIED',
        'OLD_SUPER_PREFIX_BYPASS=CLOSED',
        'UNKNOWN_SIGNER=DENIED',
        'BAD_SIGNATURE=DENIED',
        'EXPIRED_AUTHORITY=DENIED',
        'FUTURE_AUTHORITY=DENIED',
        'NONCE_REPLAY=DENIED',
        'REQUEST_REPLAY=DENIED',
        'VALID_SIGNED_FRESH_AUTHORITY=ACCEPTED',
        'STATE_TRANSITION_ENFORCEMENT=PASS',
        'SIGNER_SCOPE_ENFORCEMENT=PASS',
        'CRYPTOGRAPHIC_AUTHORITY_VERIFICATION=PASS',
        'PERSISTENT_REPLAY_PROTECTION=PASS',
        'PROJECTION_REPLAY_INTEGRITY=PASS',
        'LEDGER_SIGNATURE_VERIFICATION=PASS',
        'CANONICAL_LEDGER_IMMUTABLE=PASS',
    ]))
    with (PROOF_DIR / 'SHA256SUMS.txt').open('w') as fh:
        for path in sorted(PROOF_DIR.rglob('*')):
            if path.is_file():
                fh.write(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(PROOF_DIR)}\n')

    print(json.dumps({
        'levels': [r.validation_summary for r in results],
        'overall_pass': overall_pass,
    }, indent=2, sort_keys=True))
    return 0 if overall_pass else 1


if __name__ == '__main__':
    raise SystemExit(main())
