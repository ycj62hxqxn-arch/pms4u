import importlib
import os
import uuid
from datetime import datetime, timedelta, timezone

import nacl.encoding
import nacl.signing
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


RUNTIME_KEY = nacl.signing.SigningKey.generate()
SOCIAL_KEY = nacl.signing.SigningKey.generate()

os.environ["PMS4U_RUNTIME_SIGNING_KEY_HEX"] = (
    RUNTIME_KEY.encode(
        encoder=nacl.encoding.HexEncoder
    ).decode()
)
os.environ["PMS4U_SOCIAL_AUTHORITY_PUBLIC_KEY_HEX"] = (
    SOCIAL_KEY.verify_key.encode(
        encoder=nacl.encoding.HexEncoder
    ).decode()
)
os.environ["PMS4U_SOCIAL_AUTHORITY_KEY_ID"] = "pulsenet-test-authority"

from src.db.models import Base

import src.crypto.signer_registry as signer_registry
import src.crypto.detached_signatures as detached_signatures
import src.api.crypto_verification as crypto_verification

importlib.reload(signer_registry)
importlib.reload(detached_signatures)
importlib.reload(crypto_verification)

import src.api.constitutional_runtime as constitutional_runtime
importlib.reload(constitutional_runtime)

from src.crypto.signer_registry import (
    AuthorityScope,
    SignerIdentity,
    registry,
)


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )
    Base.metadata.create_all(engine)

    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        yield session
    finally:
        session.close()


def utc_text(value):
    return (
        value.replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def build_request(
    *,
    risk="low",
    key_id="pulsenet-test-authority",
    roles=None,
):
    now = datetime.now(timezone.utc)

    request = constitutional_runtime.ConstitutionalEvaluationRequest(
        intent="publish social contribution",
        authority={
            "actor": "user-123",
            "roles": roles or ["member"],
        },
        authorityProof={
            "keyId": key_id,
            "requestId": str(uuid.uuid4()),
            "nonce": str(uuid.uuid4()),
            "issuedAt": utc_text(
                now - timedelta(seconds=5)
            ),
            "expiresAt": utc_text(
                now + timedelta(minutes=2)
            ),
            "signature": "pending",
        },
        context={
            "system": "PMS4U Social Governance",
            "resource": "post",
            "operation": "create",
            "risk": risk,
        },
        evidence=[],
    )

    message = (
        constitutional_runtime
        .canonical_authority_message(request)
    )

    request.authorityProof.signature = (
        SOCIAL_KEY.sign(
            message.encode()
        ).signature.hex()
    )

    return request


def test_allow_and_receipt_verification(db):
    request = build_request()

    receipt = constitutional_runtime.evaluate(
        request,
        db,
    )

    assert receipt.decision == "ALLOW"
    assert receipt.actor == "user-123"
    assert receipt.hash
    assert receipt.signature
    assert receipt.publicKey

    verification = (
        constitutional_runtime.verify_receipt(
            receipt
        )
    )

    assert verification.valid is True
    assert verification.reason == "VERIFIED"

    stored = constitutional_runtime.get_receipt(
        receipt.receiptId,
        db,
    )

    assert stored.receiptId == receipt.receiptId
    assert stored.hash == receipt.hash


def test_tampered_authority_signature_denied(db):
    request = build_request()

    request.context["resource"] = "tampered"

    with pytest.raises(HTTPException) as exc:
        constitutional_runtime.evaluate(
            request,
            db,
        )

    assert exc.value.status_code == 403
    assert (
        exc.value.detail
        == "AUTHORITY_SIGNATURE_INVALID"
    )


def test_wrong_scope_denied(db):
    wrong_key = nacl.signing.SigningKey.generate()
    wrong_key_id = "wrong-scope-authority"

    registry.register_signer(
        SignerIdentity(
            public_key_id=wrong_key_id,
            public_key_hex=(
                wrong_key.verify_key.encode(
                    encoder=nacl.encoding.HexEncoder
                ).decode()
            ),
            institution="TEST",
            active=True,
            scopes=[
                AuthorityScope(
                    domain="LOGISTICS",
                    allowed_transitions=[
                        "RELEASE"
                    ],
                    level="SERVICE_AUTHORITY",
                )
            ],
        )
    )

    request = build_request(
        key_id=wrong_key_id
    )

    message = (
        constitutional_runtime
        .canonical_authority_message(request)
    )

    request.authorityProof.signature = (
        wrong_key.sign(
            message.encode()
        ).signature.hex()
    )

    with pytest.raises(HTTPException) as exc:
        constitutional_runtime.evaluate(
            request,
            db,
        )

    assert exc.value.status_code == 403
    assert (
        exc.value.detail
        == "AUTHORITY_SCOPE_DENIED"
    )


def test_replay_denied(db):
    request = build_request()

    first = constitutional_runtime.evaluate(
        request,
        db,
    )

    assert first.decision == "ALLOW"

    with pytest.raises(HTTPException) as exc:
        constitutional_runtime.evaluate(
            request,
            db,
        )

    assert exc.value.status_code == 409
    assert exc.value.detail == "AUTHORITY_REPLAY"


def test_expired_authority_denied(db):
    now = datetime.now(timezone.utc)

    request = build_request()

    request.authorityProof.issuedAt = utc_text(
        now - timedelta(minutes=5)
    )
    request.authorityProof.expiresAt = utc_text(
        now - timedelta(minutes=1)
    )

    message = (
        constitutional_runtime
        .canonical_authority_message(request)
    )

    request.authorityProof.signature = (
        SOCIAL_KEY.sign(
            message.encode()
        ).signature.hex()
    )

    with pytest.raises(HTTPException) as exc:
        constitutional_runtime.evaluate(
            request,
            db,
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == "AUTHORITY_EXPIRED"


def test_non_low_risk_requires_review(db):
    request = build_request(
        risk="medium"
    )

    receipt = constitutional_runtime.evaluate(
        request,
        db,
    )

    assert receipt.decision == "REQUIRE_REVIEW"
    assert (
        "RISK_REVIEW_BOUNDARY"
        in receipt.constitutionalRules
    )


def test_tampered_receipt_fails_verification(db):
    request = build_request()

    receipt = constitutional_runtime.evaluate(
        request,
        db,
    )

    receipt.context["resource"] = "tampered"

    verification = (
        constitutional_runtime.verify_receipt(
            receipt
        )
    )

    assert verification.valid is False
    assert (
        verification.reason
        == "RECEIPT_HASH_MISMATCH"
    )


def test_missing_receipt_returns_404(db):
    with pytest.raises(HTTPException) as exc:
        constitutional_runtime.get_receipt(
            "CR-NOT-FOUND",
            db,
        )

    assert exc.value.status_code == 404
    assert exc.value.detail == "RECEIPT_NOT_FOUND"


def test_wildcard_super_admin_cannot_authorize_social_boundary(db):
    wildcard_key = nacl.signing.SigningKey.generate()
    wildcard_key_id = "bootstrap-wildcard-test"

    registry.register_signer(
        SignerIdentity(
            public_key_id=wildcard_key_id,
            public_key_hex=(
                wildcard_key.verify_key.encode(
                    encoder=nacl.encoding.HexEncoder
                ).decode()
            ),
            institution="TEST_BOOTSTRAP",
            active=True,
            scopes=[
                AuthorityScope(
                    domain="*",
                    allowed_transitions=["*"],
                    level="SUPER_ADMIN",
                )
            ],
        )
    )

    request = build_request(
        key_id=wildcard_key_id
    )

    message = (
        constitutional_runtime
        .canonical_authority_message(request)
    )

    request.authorityProof.signature = (
        wildcard_key.sign(
            message.encode()
        ).signature.hex()
    )

    with pytest.raises(HTTPException) as exc:
        constitutional_runtime.evaluate(
            request,
            db,
        )

    assert exc.value.status_code == 403
    assert (
        exc.value.detail
        == "AUTHORITY_SCOPE_DENIED"
    )
