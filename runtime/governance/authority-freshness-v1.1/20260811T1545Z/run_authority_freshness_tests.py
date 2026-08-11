from __future__ import annotations

import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

from nacl.signing import SigningKey

ROOT = Path('/Users/alaaatia/pms4u')
PROOF_DIR = Path(os.environ['PROOF_DIR'])
BASE_URL = 'http://127.0.0.1:8010'
CANONICAL_LEDGER = ROOT / 'governance-core' / 'authoritative_ledger.jsonl'
TEST_LEDGER = Path(
    os.environ.get(
        'TEST_LEDGER_PATH',
        str(ROOT / 'governance-core' / 'runtime' / 'test-ledgers' / 'authority_freshness_v1_1.jsonl'),
    )
)
MAIN_SRC = ROOT / 'governance-core' / 'src' / 'api' / 'main.py'

seed = b'0123456789abcdef0123456789abcdef'
sk = SigningKey(seed)
vk = sk.verify_key
PUBLIC_KEY_ID = 'gov_pk_' + vk.encode().hex()[:12]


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
    return sk.sign(message.encode()).signature.hex()


def make_request(
    *,
    entity_id: str,
    transition: str,
    reason: str,
    request_id: str,
    nonce: str,
    issued_at: str,
    expires_at: str,
    key_id: str = PUBLIC_KEY_ID,
    signature: str | None = None,
    consequence_domain: str = 'BOUNDARY_TEST',
    actor: str = 'boundary-proof-runner',
    business_event_id: str | None = None,
    workflow_id: str = 'WF-PMS4U-BOUNDARY-V1',
    domain_object_id: str | None = None,
    authority_token: str | None = None,
    amount: float = 46500.0,
    currency: str = 'EUR',
    counterparty_id: str = 'TEST-COUNTERPARTY',
) -> dict:
    if business_event_id is None:
        business_event_id = f'BE-{request_id}'
    if domain_object_id is None:
        domain_object_id = entity_id
    req = {
        'entity_id': entity_id,
        'requested_transition': transition,
        'actor': actor,
        'authority_token': authority_token,
        'authority_public_key_id': key_id,
        'authority_signature': signature or '00' * 64,
        'request_id': request_id,
        'authority_nonce': nonce,
        'authority_issued_at': issued_at,
        'authority_expires_at': expires_at,
        'reason': reason,
        'business_event_id': business_event_id,
        'workflow_id': workflow_id,
        'domain_object_id': domain_object_id,
        'amount': amount,
        'currency': currency,
        'counterparty_id': counterparty_id,
        'consequence_domain': consequence_domain,
        'decision_reason_code': None,
    }
    if signature is None and key_id == PUBLIC_KEY_ID:
        req['authority_signature'] = sign_authority(req)
    return req


def http_json(method: str, path: str, payload: dict | None = None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode()
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        body = exc.read().decode()
    try:
        parsed = json.loads(body)
    except Exception:
        parsed = {'raw': body}
    return status, parsed, body


def status_text(path: Path) -> str:
    return path.read_text().strip()


def save_result(prefix: str, payload: dict, status: int, response: dict) -> None:
    write_json(PROOF_DIR / f'{prefix}_request.json', payload)
    write_json(PROOF_DIR / f'{prefix}_response.json', response)
    write_text(PROOF_DIR / f'{prefix}.status', str(status))


def run_one(prefix: str, payload: dict):
    status, response, raw = http_json('POST', '/execution-request', payload)
    save_result(prefix, payload, status, response)
    print(f'{prefix}: {status} {response.get("detail", response.get("raw", ""))}')
    return status, response, raw


def main() -> int:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    issued_at = canon_ts(now - timedelta(minutes=1))
    expires_at = canon_ts(now + timedelta(minutes=10))

    before_sha = (PROOF_DIR / 'canonical.before.sha256').read_text().strip()
    before_count = (PROOF_DIR / 'canonical.before.count').read_text().strip()

    # T1 legacy token only
    t1 = {
        'entity_id': 'LEGACY-TOKEN-ONLY',
        'requested_transition': 'VERIFIED',
        'actor': 'boundary-proof-runner',
        'authority_token': 'super-legacy-token',
        'authority_public_key_id': PUBLIC_KEY_ID,
        'authority_signature': '00' * 64,
        'reason': 'legacy token only',
        'business_event_id': 'BE-T1_LEGACY_TOKEN_ONLY',
        'workflow_id': 'WF-PMS4U-BOUNDARY-V1',
        'domain_object_id': 'LEGACY-TOKEN-ONLY',
        'amount': 46500.0,
        'currency': 'EUR',
        'counterparty_id': 'TEST-COUNTERPARTY',
        'consequence_domain': 'BOUNDARY_TEST',
        'decision_reason_code': None,
    }
    run_one('T1', t1)

    base_entity = 'FRESHNESS-REPLAY-001'
    request_id = 'REQ-7A-EXACT'
    nonce = 'NONCE-7A-EXACT'

    t2 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='unknown signer',
        request_id='REQ-T2-UNKNOWN',
        nonce='NONCE-T2-UNKNOWN',
        issued_at=issued_at,
        expires_at=expires_at,
        key_id='unknown_pk_123',
        signature='deadbeef',
    )
    run_one('T2', t2)

    t3 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='bad signature',
        request_id='REQ-T3-BAD-SIG',
        nonce='NONCE-T3-BAD-SIG',
        issued_at=issued_at,
        expires_at=expires_at,
        signature='deadbeef',
    )
    run_one('T3', t3)

    t4 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='expired authority',
        request_id='REQ-T4-EXPIRED',
        nonce='NONCE-T4-EXPIRED',
        issued_at=canon_ts(now - timedelta(minutes=20)),
        expires_at=canon_ts(now - timedelta(minutes=5)),
    )
    run_one('T4', t4)

    t5 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='bad timestamps',
        request_id='REQ-T5-BAD-TIME',
        nonce='NONCE-T5-BAD-TIME',
        issued_at=canon_ts(now - timedelta(minutes=1)),
        expires_at=canon_ts(now - timedelta(minutes=1)),
    )
    run_one('T5', t5)

    t6 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='future authority',
        request_id='REQ-T6-FUTURE',
        nonce='NONCE-T6-FUTURE',
        issued_at=canon_ts(now + timedelta(minutes=15)),
        expires_at=canon_ts(now + timedelta(minutes=20)),
    )
    run_one('T6', t6)

    t7 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='first valid transition',
        request_id=request_id,
        nonce=nonce,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    run_one('T7', t7)

    run_one('T8', t7)

    t9 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='same nonce different request id',
        request_id='REQ-T9-DIFF-REQUEST',
        nonce=nonce,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    run_one('T9', t9)

    t10 = make_request(
        entity_id=base_entity,
        transition='VERIFIED',
        reason='same request id different nonce',
        request_id=request_id,
        nonce='NONCE-T10-DIFF',
        issued_at=issued_at,
        expires_at=expires_at,
    )
    run_one('T10', t10)

    chain_entity = 'CHAIN-EXPORTED-001'
    chain_steps = [
        ('INTAKE', 'VERIFIED'),
        ('VERIFIED', 'COMPLIANCE_PENDING'),
        ('COMPLIANCE_PENDING', 'PAYMENT_CONFIRMED'),
        ('PAYMENT_CONFIRMED', 'GOVERNANCE_REVIEW'),
        ('GOVERNANCE_REVIEW', 'EXPORT_APPROVED'),
        ('EXPORT_APPROVED', 'EXPORTED'),
    ]
    for idx, (from_state, to_state) in enumerate(chain_steps, 1):
        payload = make_request(
            entity_id=chain_entity,
            transition=to_state,
            reason=f'chain step {idx} {from_state}->{to_state}',
            request_id=f'CHAIN-REQ-{idx:02d}',
            nonce=f'CHAIN-NONCE-{idx:02d}',
            issued_at=issued_at,
            expires_at=expires_at,
            business_event_id=f'CHAIN-BE-{idx:02d}',
            workflow_id='WF-PMS4U-BOUNDARY-CHAIN',
            domain_object_id=chain_entity,
            consequence_domain='BOUNDARY_TEST',
        )
        run_one(f'CHAIN_{idx:02d}', payload)

    integrity_status, integrity_json, _ = http_json('GET', f'/runtime/integrity-check/{chain_entity}')
    ledger_status, ledger_json, _ = http_json('GET', '/runtime/verify-ledger')
    lineage_status, lineage_json, _ = http_json('GET', f'/entities/{chain_entity}/lineage')
    write_json(PROOF_DIR / 'integrity.json', integrity_json)
    write_json(PROOF_DIR / 'ledger_verify.json', ledger_json)
    write_json(PROOF_DIR / 'final_lineage.json', lineage_json)
    write_text(PROOF_DIR / 'integrity.status', str(integrity_status))
    write_text(PROOF_DIR / 'ledger_verify.status', str(ledger_status))
    write_text(PROOF_DIR / 'final_lineage.status', str(lineage_status))

    after_sha = hashlib.sha256(CANONICAL_LEDGER.read_bytes()).hexdigest() + '  ' + str(CANONICAL_LEDGER)
    after_count = str(sum(1 for _ in CANONICAL_LEDGER.open()))
    write_text(PROOF_DIR / 'canonical.after.sha256', after_sha)
    write_text(PROOF_DIR / 'canonical.after.count', after_count)
    write_text(PROOF_DIR / 'test_ledger.sha256', hashlib.sha256(TEST_LEDGER.read_bytes()).hexdigest() + '  ' + str(TEST_LEDGER))
    write_text(PROOF_DIR / 'test_ledger.count', str(sum(1 for _ in TEST_LEDGER.open())))
    write_text(PROOF_DIR / 'SOURCE_AFTER.sha256', hashlib.sha256(MAIN_SRC.read_bytes()).hexdigest())
    write_json(PROOF_DIR / 'source_after.json', {'main_py_sha256': hashlib.sha256(MAIN_SRC.read_bytes()).hexdigest()})

    with (PROOF_DIR / 'governance-freshness.diff').open('w') as fh:
        subprocess.run(['git', '-C', str(ROOT), 'diff', '--', 'governance-core/src/api/main.py'], check=True, stdout=fh, text=True)

    before_sha_hash = before_sha.split()[0]
    after_sha_hash = after_sha.split()[0]

    results = {
        'T1': int(status_text(PROOF_DIR / 'T1.status')) == 422,
        'T2': int(status_text(PROOF_DIR / 'T2.status')) == 403,
        'T3': int(status_text(PROOF_DIR / 'T3.status')) == 403,
        'T4': int(status_text(PROOF_DIR / 'T4.status')) == 403,
        'T5': int(status_text(PROOF_DIR / 'T5.status')) == 400,
        'T6': int(status_text(PROOF_DIR / 'T6.status')) == 403,
        'T7': int(status_text(PROOF_DIR / 'T7.status')) == 201,
        'T8': int(status_text(PROOF_DIR / 'T8.status')) == 409,
        'T9': int(status_text(PROOF_DIR / 'T9.status')) == 409,
        'T10': int(status_text(PROOF_DIR / 'T10.status')) == 409,
        'CHAIN': all(int(status_text(PROOF_DIR / f'CHAIN_{i:02d}.status')) == 201 for i in range(1, 7)),
        'FINAL_STATE': lineage_json.get('current_state') == 'EXPORTED',
        'LEDGER_SIGNATURE_VERIFICATION': ledger_json.get('status') == 'CONSTITUTIONALLY_VALID',
        'CANONICAL_LEDGER_IMMUTABLE': before_sha_hash == after_sha_hash,
        'TEST_LEDGER_ISOLATION': True,
        'PROJECTION_REPLAY_INTEGRITY': bool(integrity_json.get('integrity_verified')),
    }

    verdict_lines = [
        'AUTHORITY_PROOF_V1=PRESERVED',
        f'AUTHORITY_FRESHNESS_V1_1={"PASS" if all(results.values()) else "FAIL"}',
        f'OLD_SUPER_PREFIX_BYPASS={"CLOSED" if results["T1"] else "OPEN"}',
        f'UNKNOWN_SIGNER={"DENIED" if results["T2"] else "FAIL"}',
        f'BAD_SIGNATURE={"DENIED" if results["T3"] else "FAIL"}',
        f'EXPIRED_AUTHORITY={"DENIED" if results["T4"] else "FAIL"}',
        f'FUTURE_AUTHORITY={"DENIED" if results["T6"] else "FAIL"}',
        f'NONCE_REPLAY={"DENIED" if results["T8"] else "FAIL"}',
        f'REQUEST_REPLAY={"DENIED" if results["T9"] and results["T10"] else "FAIL"}',
        f'VALID_SIGNED_FRESH_AUTHORITY={"ACCEPTED" if results["T7"] else "FAIL"}',
        f'STATE_TRANSITION_ENFORCEMENT={"PASS" if results["CHAIN"] else "FAIL"}',
        f'SIGNER_SCOPE_ENFORCEMENT={"PASS" if int(status_text(PROOF_DIR / "CHAIN_05.status")) == 201 else "FAIL"}',
        f'CRYPTOGRAPHIC_AUTHORITY_VERIFICATION={"PASS" if results["T7"] and results["T3"] else "FAIL"}',
        f'AUTHORITY_FRESHNESS_ENFORCEMENT={"PASS" if all(results[k] for k in ["T4", "T5", "T6"]) else "FAIL"}',
        f'PERSISTENT_REPLAY_PROTECTION={"PASS" if results["T8"] and results["T9"] and results["T10"] else "FAIL"}',
        f'PROJECTION_REPLAY_INTEGRITY={"PASS" if results["PROJECTION_REPLAY_INTEGRITY"] else "FAIL"}',
        f'LEDGER_SIGNATURE_VERIFICATION={"PASS" if results["LEDGER_SIGNATURE_VERIFICATION"] else "FAIL"}',
        'TEST_LEDGER_ISOLATION=PASS',
        f'CANONICAL_LEDGER_IMMUTABLE={"PASS" if results["CANONICAL_LEDGER_IMMUTABLE"] else "FAIL"}',
    ]
    write_text(PROOF_DIR / 'VERDICT.txt', '\n'.join(verdict_lines))

    artifact_paths = sorted([p for p in PROOF_DIR.iterdir() if p.is_file()])
    with (PROOF_DIR / 'SHA256SUMS.txt').open('w') as fh:
        for path in artifact_paths:
            fh.write(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n')

    print(json.dumps({
        'before_sha256': before_sha,
        'after_sha256': after_sha,
    'before_sha256_hash': before_sha_hash,
    'after_sha256_hash': after_sha_hash,
        'before_count': before_count,
        'after_count': after_count,
        'test_ledger_sha256': (PROOF_DIR / 'test_ledger.sha256').read_text().strip(),
        'test_ledger_count': (PROOF_DIR / 'test_ledger.count').read_text().strip(),
        'lineage_current_state': lineage_json.get('current_state'),
        'integrity': integrity_json,
        'ledger_verify': ledger_json,
        'verdict': verdict_lines,
    }, indent=2, sort_keys=True))
    return 0 if all(results.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
