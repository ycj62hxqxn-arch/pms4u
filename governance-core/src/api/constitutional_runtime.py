import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.api.crypto_verification import verifier
from src.crypto.signer_registry import registry
from src.db.models import (
    ConstitutionalAuthorityNonce,
    ConstitutionalReceiptRecord,
)


RUNTIME_VERSION = "CKERNEL-1.0"
AUTHORITY_DOMAIN = "SOCIAL"
AUTHORITY_ACTION = "PUBLISH_PUBLIC"

AUTHORITY_CLOCK_SKEW = timedelta(
    seconds=int(
        __import__("os").environ.get(
            "AUTHORITY_CLOCK_SKEW_SECONDS",
            "300",
        )
    )
)


class ConstitutionalAuthority(BaseModel):
    actor: str
    roles: List[str]


class ConstitutionalEvidence(BaseModel):
    id: Optional[str] = None
    digest: Optional[str] = None
    type: Optional[str] = None


class ConstitutionalAuthorityProof(BaseModel):
    keyId: str
    requestId: str
    nonce: str
    issuedAt: str
    expiresAt: str
    signature: str


class ConstitutionalEvaluationRequest(BaseModel):
    intent: str
    authority: ConstitutionalAuthority
    authorityProof: ConstitutionalAuthorityProof
    context: Dict[str, Any] = Field(default_factory=dict)
    evidence: List[ConstitutionalEvidence] = Field(
        default_factory=list
    )


class ConstitutionalReceipt(BaseModel):
    receiptId: str
    decision: Literal[
        "ALLOW",
        "DENY",
        "REQUIRE_REVIEW",
    ]
    reason: str
    constitutionalRules: List[str]
    intent: str
    actor: str
    context: Dict[str, Any]
    evidence: List[ConstitutionalEvidence]
    timestamp: str
    hash: str
    signature: str
    publicKey: str
    previousReceiptHash: Optional[str] = None
    runtimeVersion: str


class ConstitutionalVerificationResult(BaseModel):
    valid: bool
    reason: str


def _parse_timestamp(value: str) -> datetime:
    raw = value.strip()

    normalized = (
        raw[:-1] + "+00:00"
        if raw.endswith("Z")
        else raw
    )

    parsed = datetime.fromisoformat(normalized)

    if parsed.tzinfo is None:
        raise ValueError(
            "Timestamp must be timezone-aware"
        )

    return (
        parsed.astimezone(timezone.utc)
        .replace(microsecond=0)
    )


def _canonical_timestamp(value: str) -> str:
    return (
        _parse_timestamp(value)
        .isoformat()
        .replace("+00:00", "Z")
    )


def canonical_authority_message(
    req: ConstitutionalEvaluationRequest,
) -> str:
    proof = req.authorityProof

    payload = {
        "authority": {
            "actor": req.authority.actor,
            "roles": req.authority.roles,
        },
        "context": req.context,
        "evidence": [
            item.model_dump(
                exclude_none=True
            )
            for item in req.evidence
        ],
        "expiresAt": _canonical_timestamp(
            proof.expiresAt
        ),
        "intent": req.intent,
        "issuedAt": _canonical_timestamp(
            proof.issuedAt
        ),
        "nonce": proof.nonce,
        "requestId": proof.requestId,
    }

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _previous_receipt_hash(
    db: Session,
) -> Optional[str]:
    record = db.execute(
        select(ConstitutionalReceiptRecord)
        .order_by(
            ConstitutionalReceiptRecord
            .created_at.desc(),
            ConstitutionalReceiptRecord
            .receipt_id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()

    if record is None:
        return None

    return record.receipt_hash


def _decision(
    req: ConstitutionalEvaluationRequest,
) -> tuple[str, str, List[str]]:
    applied_rules: List[str] = [
        "AUTHORITY_SIGNATURE_VERIFIED",
        "AUTHORITY_SCOPE_SOCIAL_PUBLISH_PUBLIC",
        "AUTHORITY_REPLAY_PROTECTED",
    ]

    if (
        req.intent
        != "publish social contribution"
    ):
        applied_rules.append(
            "SOCIAL_INTENT_REQUIRED"
        )
        return (
            "DENY",
            "Unsupported constitutional intent.",
            applied_rules,
        )

    if "member" not in req.authority.roles:
        applied_rules.append(
            "SOCIAL_MEMBER_REQUIRED"
        )
        return (
            "DENY",
            "Publishing requires member standing.",
            applied_rules,
        )

    if (
        req.context.get("resource") != "post"
        or req.context.get("operation") != "create"
    ):
        applied_rules.append(
            "SOCIAL_POST_CREATE_ONLY"
        )
        return (
            "DENY",
            "Unsupported social operation.",
            applied_rules,
        )

    if req.context.get("risk") != "low":
        applied_rules.append(
            "RISK_REVIEW_BOUNDARY"
        )
        return (
            "REQUIRE_REVIEW",
            "Risk classification requires review.",
            applied_rules,
        )

    applied_rules.extend(
        [
            "SOCIAL_MEMBER_REQUIRED",
            "SOCIAL_POST_CREATE_ONLY",
            "RISK_LOW_ADMISSIBLE",
        ]
    )

    return (
        "ALLOW",
        (
            "Verified authority and admissibility "
            "requirements satisfied."
        ),
        applied_rules,
    )


def _build_receipt_payload(
    *,
    req: ConstitutionalEvaluationRequest,
    decision: str,
    reason: str,
    rules: List[str],
    timestamp: str,
    previous_hash: Optional[str],
) -> dict:
    return {
        "receiptId": (
            "CR-" + uuid.uuid4().hex.upper()
        ),
        "decision": decision,
        "reason": reason,
        "constitutionalRules": rules,
        "intent": req.intent,
        "actor": req.authority.actor,
        "context": req.context,
        "evidence": [
            item.model_dump(
                exclude_none=True
            )
            for item in req.evidence
        ],
        "timestamp": timestamp,
        "publicKey": (
            verifier.runtime_public_key_hex
        ),
        "previousReceiptHash": previous_hash,
        "runtimeVersion": RUNTIME_VERSION,
    }


def evaluate(
    req: ConstitutionalEvaluationRequest,
    db: Session,
) -> ConstitutionalReceipt:
    proof = req.authorityProof

    try:
        issued_at = _parse_timestamp(
            proof.issuedAt
        )
        expires_at = _parse_timestamp(
            proof.expiresAt
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="AUTHORITY_TIMESTAMP_INVALID",
        )

    if expires_at <= issued_at:
        raise HTTPException(
            status_code=400,
            detail="AUTHORITY_TIMESTAMP_INVALID",
        )

    now = datetime.now(
        timezone.utc
    ).replace(microsecond=0)

    if (
        issued_at - now
        > AUTHORITY_CLOCK_SKEW
    ):
        raise HTTPException(
            status_code=403,
            detail="AUTHORITY_NOT_YET_VALID",
        )

    if now >= expires_at:
        raise HTTPException(
            status_code=403,
            detail="AUTHORITY_EXPIRED",
        )

    signer = registry.get_signer(
        proof.keyId
    )

    if signer is None or not signer.active:
        raise HTTPException(
            status_code=403,
            detail="AUTHORITY_SIGNER_UNKNOWN",
        )

    authority_message = (
        canonical_authority_message(req)
    )

    if not verifier.verify_authority_signature(
        proof.keyId,
        authority_message,
        proof.signature,
    ):
        raise HTTPException(
            status_code=403,
            detail="AUTHORITY_SIGNATURE_INVALID",
        )

    if not registry.is_explicitly_authorized(
        proof.keyId,
        AUTHORITY_DOMAIN,
        AUTHORITY_ACTION,
    ):
        raise HTTPException(
            status_code=403,
            detail="AUTHORITY_SCOPE_DENIED",
        )

    nonce_record = ConstitutionalAuthorityNonce(
        nonce=proof.nonce,
        request_id=proof.requestId,
        authority_public_key_id=proof.keyId,
        actor_id=req.authority.actor,
        intent=req.intent,
        authority_domain=AUTHORITY_DOMAIN,
        authority_action=AUTHORITY_ACTION,
        issued_at=issued_at.replace(
            tzinfo=None
        ),
        expires_at=expires_at.replace(
            tzinfo=None
        ),
        consumed_at=now.replace(
            tzinfo=None
        ),
    )

    db.add(nonce_record)

    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="AUTHORITY_REPLAY",
        )

    decision, reason, rules = _decision(
        req
    )

    timestamp = (
        now.isoformat()
        .replace("+00:00", "Z")
    )

    # Global constitutional receipt chaining is intentionally
    # disabled until a serialized DB-backed chain boundary is defined.
    # previousReceiptHash remains optional in the CKERNEL contract.
    previous_hash = None

    base_payload = _build_receipt_payload(
        req=req,
        decision=decision,
        reason=reason,
        rules=rules,
        timestamp=timestamp,
        previous_hash=previous_hash,
    )

    canonical_receipt = json.dumps(
        base_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    receipt_hash = hashlib.sha256(
        canonical_receipt.encode()
    ).hexdigest()

    signature = verifier.sign_payload(
        receipt_hash
    )

    full_payload = {
        **base_payload,
        "hash": receipt_hash,
        "signature": signature,
    }

    db.add(
        ConstitutionalReceiptRecord(
            receipt_id=base_payload[
                "receiptId"
            ],
            request_id=proof.requestId,
            actor_id=req.authority.actor,
            intent=req.intent,
            decision=decision,
            receipt_hash=receipt_hash,
            previous_receipt_hash=(
                previous_hash
            ),
            signature=signature,
            runtime_public_key=(
                verifier.runtime_public_key_hex
            ),
            receipt_json=json.dumps(
                full_payload,
                sort_keys=True,
                separators=(",", ":"),
            ),
            created_at=now.replace(
                tzinfo=None
            ),
        )
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="CONSTITUTIONAL_RECEIPT_CONFLICT",
        )
    except Exception:
        db.rollback()
        raise

    return ConstitutionalReceipt(
        **full_payload
    )


def get_receipt(
    receipt_id: str,
    db: Session,
) -> ConstitutionalReceipt:
    record = db.get(
        ConstitutionalReceiptRecord,
        receipt_id,
    )

    if record is None:
        raise HTTPException(
            status_code=404,
            detail="RECEIPT_NOT_FOUND",
        )

    return ConstitutionalReceipt(
        **json.loads(record.receipt_json)
    )


def verify_receipt(
    receipt: ConstitutionalReceipt,
) -> ConstitutionalVerificationResult:
    base_payload = {
        "receiptId": receipt.receiptId,
        "decision": receipt.decision,
        "reason": receipt.reason,
        "constitutionalRules": (
            receipt.constitutionalRules
        ),
        "intent": receipt.intent,
        "actor": receipt.actor,
        "context": receipt.context,
        "evidence": [
            item.model_dump(
                exclude_none=True
            )
            for item in receipt.evidence
        ],
        "timestamp": receipt.timestamp,
        "publicKey": receipt.publicKey,
        "previousReceiptHash": (
            receipt.previousReceiptHash
        ),
        "runtimeVersion": (
            receipt.runtimeVersion
        ),
    }

    canonical_receipt = json.dumps(
        base_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    expected_hash = hashlib.sha256(
        canonical_receipt.encode()
    ).hexdigest()

    if expected_hash != receipt.hash:
        return ConstitutionalVerificationResult(
            valid=False,
            reason="RECEIPT_HASH_MISMATCH",
        )

    if (
        receipt.publicKey
        != verifier.runtime_public_key_hex
    ):
        return ConstitutionalVerificationResult(
            valid=False,
            reason="RUNTIME_PUBLIC_KEY_MISMATCH",
        )

    if not verifier.verify_runtime_signature(
        receipt.hash,
        receipt.signature,
    ):
        return ConstitutionalVerificationResult(
            valid=False,
            reason="RECEIPT_SIGNATURE_INVALID",
        )

    return ConstitutionalVerificationResult(
        valid=True,
        reason="VERIFIED",
    )
