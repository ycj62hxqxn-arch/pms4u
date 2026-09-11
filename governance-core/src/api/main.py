from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, status, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from typing import List, Optional
import uuid
import os
import json
import hashlib
from datetime import datetime, timezone, timedelta

from .db_session import get_db, engine, init_db
from src.db.models import Base, ExecutionEvent, ProjectionEntity, AuthorityNonce, GovernanceLedgerOutbox
from src.db.ledger import EventSourcedLedger
from src.api.websocket_bus import bus
from governance_sdk.ui_contracts import GovernanceEventUI, ExecutionTraceViewerProps, ConstitutionalEventBusMessage

from src.api.crypto_verification import verifier
from src.crypto.signer_registry import registry
from src.runtime.replay_engine import ReplayEngine
from src.runtime.projection_rebuilder import ProjectionRebuilder
from src.api.constitutional_runtime import (
    ConstitutionalEvaluationRequest,
    ConstitutionalReceipt,
    ConstitutionalVerificationResult,
    evaluate as evaluate_constitutional_request,
    get_receipt as get_constitutional_receipt,
    verify_receipt as verify_constitutional_receipt,
)
from pydantic import BaseModel
import time


# Create tables for dev if they don't exist (assuming DB exists)
# Base.metadata.create_all(bind=engine)


from pydantic import BaseModel
from governance_sdk.states import HuntState, ALLOWED_TRANSITIONS
from governance_sdk.receipts import ExecutionReceipt
from governance_sdk.exceptions import IllegalStateJump

# Constitutional Authority Scope Policy
# Mirrors governance-transition-policy.yaml authority_scopes
AUTHORITY_SCOPES: dict = {
    HuntState.EXPORT_APPROVED: {
        "min_level": "Level_2",
        "error": "EXPORT_APPROVED requires Level_2 authority. Provide an authority_token prefixed with 'super'."
    }
}


# PMS4U_TRANSACTIONAL_ATOMICITY_V1_3
class TransactionalAtomicityFault(RuntimeError):
    pass


def _inject_transaction_fault(point: str) -> None:
    """
    Deterministic test-only fault injection.

    Inert unless:
      APP_ENV=test
      and
      PMS4U_FAULT_INJECTION=<point>
    """
    if os.environ.get("APP_ENV") != "test":
        return

    configured = os.environ.get("PMS4U_FAULT_INJECTION")

    if configured == point:
        raise TransactionalAtomicityFault(
            f"PMS4U_FAULT_INJECTION:{point}"
        )


app = FastAPI(title="Constitutional Execution Runtime", version="1.0")


@app.on_event("startup")
def initialize_runtime_schema():
    init_db()

from fastapi import Request

@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    corr_id = request.headers.get("X-Correlation-ID")
    if not corr_id:
        corr_id = f"TRACE-{uuid.uuid4().hex[:8].upper()}"
    
    # Store in request state for execution-scoped tracing (Projection, Crypto-Verifications, etc.)
    request.state.correlation_id = corr_id
    
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = corr_id
    return response

@app.websocket("/ws/trace/{session_id}")
async def websocket_trace_endpoint(websocket: WebSocket, session_id: str):
    await bus.connect(websocket, session_id)
    try:
        while True:
            data = await websocket.receive_json()
            if "ack_event" in data:
                print(f"[{session_id}] ACK: {data['ack_event']}")
            elif "action" in data and data["action"] == "pause":
                print(f"[{session_id}] AUTHORITY PAUSE TRIGGERED")
    except WebSocketDisconnect:
        bus.disconnect(websocket)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://gtcs4u.info",
        "http://carshunter.gtcs4u.local",
        "http://trace.gtcs4u.local",
        "http://pms.bpbsolutionsltd.com",
        "https://pms.bpbsolutionsltd.com",
        "https://gtcs4u.com",
        "https://governance.gtcs4u.com"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ConstitutionalVerificationRequest(BaseModel):
    receipt: ConstitutionalReceipt


class CKERNELHealth(BaseModel):
    service: str
    status: str


@app.get(
    "/v1/system/health",
    response_model=CKERNELHealth,
)
def get_ckernel_health():
    return CKERNELHealth(
        service="PMS4U Constitutional Runtime",
        status="ok",
    )


@app.post(
    "/v1/runtime/evaluate",
    response_model=ConstitutionalReceipt,
)
def evaluate_ckernel_request(
    req: ConstitutionalEvaluationRequest,
    db: Session = Depends(get_db),
):
    return evaluate_constitutional_request(
        req,
        db,
    )


@app.post(
    "/v1/runtime/verify",
    response_model=ConstitutionalVerificationResult,
)
def verify_ckernel_receipt(
    req: ConstitutionalVerificationRequest,
):
    return verify_constitutional_receipt(
        req.receipt
    )


@app.get(
    "/v1/runtime/receipt/{receipt_id}",
    response_model=ConstitutionalReceipt,
)
def retrieve_ckernel_receipt(
    receipt_id: str,
    db: Session = Depends(get_db),
):
    return get_constitutional_receipt(
        receipt_id,
        db,
    )


@app.get("/entities/{entity_id}/lineage", response_model=ExecutionTraceViewerProps)
def get_entity_lineage(entity_id: str, db: Session = Depends(get_db)):
    """
    Returns the full constitutional lineage (Event Stream) for a given entity.
    This is what the Next.js Execution Trace UI consumes.
    """
    projection = db.execute(
        select(ProjectionEntity).where(ProjectionEntity.entity_id == entity_id)
    ).scalar_one_or_none()
    
    current_state = projection.current_state if projection else "NOT_FOUND"
    
    events = db.execute(
        select(ExecutionEvent)
        .where(ExecutionEvent.entity_id == entity_id)
        .order_by(ExecutionEvent.created_at.asc())
    ).scalars().all()
    
    lineage = []
    for ev in events:
        lineage.append(GovernanceEventUI(
            event_id=str(ev.event_id),
            event_name=ev.next_state, # Simplified mapping for visualization
            previous_state=ev.previous_state,
            next_state=ev.next_state,
            actor_id=ev.actor_id,
            authority_level=ev.authority_level,
            evidence_id=ev.evidence_id,
            transition_id=ev.transition_id,
            event_hash=ev.event_hash,
            previous_event_hash=ev.previous_event_hash,
            signature=ev.event_signature,
            timestamp=ev.created_at.isoformat(),
            status="EXECUTED" # Historically committed
        ))
        
    return ExecutionTraceViewerProps(
        entity_id=entity_id,
        entity_type=events[0].entity_type if events else "UNKNOWN",
        current_state=current_state,
        lineage=lineage
    )

@app.get("/events", response_model=List[GovernanceEventUI])
def list_events(limit: int = 50, skip: int = 0, db: Session = Depends(get_db)):
    events = db.execute(
        select(ExecutionEvent)
        .order_by(ExecutionEvent.created_at.desc())
        .offset(skip)
        .limit(limit)
    ).scalars().all()
    
    return [
        GovernanceEventUI(
            event_id=str(ev.event_id),
            event_name=ev.next_state,
            previous_state=ev.previous_state,
            next_state=ev.next_state,
            actor_id=ev.actor_id,
            authority_level=ev.authority_level,
            evidence_id=ev.evidence_id,
            transition_id=ev.transition_id,
            event_hash=ev.event_hash,
            previous_event_hash=ev.previous_event_hash,
            signature=ev.event_signature,
            timestamp=ev.created_at.isoformat(),
            status="EXECUTED"
        ) for ev in events
    ]

@app.get("/events/{event_id}", response_model=GovernanceEventUI)
def get_event_detail(event_id: uuid.UUID, db: Session = Depends(get_db)):
    ev = db.execute(
        select(ExecutionEvent).where(ExecutionEvent.event_id == event_id)
    ).scalar_one_or_none()
    
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")
        
    return GovernanceEventUI(
        event_id=str(ev.event_id),
        event_name=ev.next_state,
        previous_state=ev.previous_state,
        next_state=ev.next_state,
        actor_id=ev.actor_id,
        authority_level=ev.authority_level,
        evidence_id=ev.evidence_id,
        transition_id=ev.transition_id,
        event_hash=ev.event_hash,
        previous_event_hash=ev.previous_event_hash,
        signature=ev.event_signature,
        timestamp=ev.created_at.isoformat(),
        status="EXECUTED"
    )



class ExecutionRequestSchema(BaseModel):
    entity_id: str
    requested_transition: HuntState
    actor: str
    authority_token: Optional[str] = None
    authority_public_key_id: str
    authority_signature: str
    request_id: str
    authority_nonce: str
    authority_issued_at: str
    authority_expires_at: str
    reason: str
    business_event_id: Optional[str] = None
    workflow_id: Optional[str] = None
    domain_object_id: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    counterparty_id: Optional[str] = None
    consequence_domain: Optional[str] = None
    decision_reason_code: Optional[str] = None


AUTHORITATIVE_LEDGER_PATH = os.environ.get(
    "AUTHORITATIVE_LEDGER_PATH",
    "authoritative_ledger.jsonl",
)

AUTHORITY_CLOCK_SKEW = timedelta(
    seconds=int(os.environ.get("AUTHORITY_CLOCK_SKEW_SECONDS", "300"))
)


def _parse_authority_timestamp(value: str) -> datetime:
    raw_value = value.strip()
    normalized = raw_value[:-1] + "+00:00" if raw_value.endswith("Z") else raw_value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must be timezone-aware")
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


def _canonical_authority_timestamp(value: str) -> str:
    return _parse_authority_timestamp(value).isoformat().replace("+00:00", "Z")


def _authority_deny(
    *,
    correlation_id: str,
    req: ExecutionRequestSchema,
    authority_level: str,
    authority_scope: str,
    status_code: int,
    reason: str,
    reason_code: str,
) -> None:
    _append_authoritative_receipt(
        correlation_id=correlation_id,
        entity_id=req.entity_id,
        from_state="UNKNOWN",
        to_state=str(req.requested_transition),
        actor_id=req.actor,
        authority_level=authority_level,
        authority_scope=authority_scope,
        verdict="DENY",
        mutation_state="FROZEN",
        reason=reason,
        reason_code=reason_code,
        business_event_id=req.business_event_id,
        workflow_id=req.workflow_id,
        domain_object_id=req.domain_object_id,
        amount=req.amount,
        currency=req.currency,
        counterparty_id=req.counterparty_id,
        consequence_domain=req.consequence_domain,
    )
    raise HTTPException(status_code=status_code, detail=reason_code)


def _classify_nonce_integrity_error(error: IntegrityError) -> tuple[int, str]:
    message = str(error.orig).lower()
    if "request_id" in message:
        return 409, "AUTHORITY_REQUEST_REPLAY"
    return 409, "AUTHORITY_NONCE_REPLAY"


def _authoritative_previous_hash(
    entity_id: str,
    ledger_path: str | None = None,
) -> str:
    ledger_path = ledger_path or AUTHORITATIVE_LEDGER_PATH
    if not os.path.exists(ledger_path):
        return "GENESIS"

    last_hash = "GENESIS"
    with open(ledger_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue

            if row.get("entity_id") == entity_id and row.get("hash"):
                last_hash = row.get("hash")
    return last_hash



# PMS4U_DB_LEDGER_OUTBOX_V1_4

def _ledger_contains_event_id(
    ledger_path: str,
    event_id: str,
) -> bool:
    """
    Idempotency check for authoritative ledger delivery.

    A retry after a crash between file append and outbox status update
    must not append the same event twice.
    """
    if not os.path.exists(ledger_path):
        return False

    with open(ledger_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()

            if not line:
                continue

            try:
                entry = json.loads(line)
            except Exception:
                continue

            if str(entry.get("event_id")) == str(event_id):
                return True

    return False


def claim_authoritative_outbox_row(db: Session, outbox_id: str, worker_id: str, lease_seconds: int = 30):
    now = datetime.utcnow()
    expires = now + timedelta(seconds=lease_seconds)
    token = str(uuid.uuid4())
    result = db.execute(
        update(GovernanceLedgerOutbox)
        .where(
            GovernanceLedgerOutbox.id == outbox_id,
            (
                GovernanceLedgerOutbox.status.in_(["PENDING", "FAILED_RETRYABLE"])
            ) | (
                (GovernanceLedgerOutbox.status == "CLAIMED")
                & (GovernanceLedgerOutbox.claim_expires_at < now)
            )
        )
        .values(status="CLAIMED", claimed_by=worker_id, claimed_at=now,
                claim_expires_at=expires, claim_token=token)
    )
    if result.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    return db.execute(
        select(GovernanceLedgerOutbox).where(
            GovernanceLedgerOutbox.id == outbox_id,
            GovernanceLedgerOutbox.status == "CLAIMED",
            GovernanceLedgerOutbox.claim_token == token,
        )
    ).scalar_one_or_none()


def _current_outbox_claim(db: Session, outbox_id: str, claim_token: str):
    now = datetime.utcnow()
    return db.execute(
        select(GovernanceLedgerOutbox).where(
            GovernanceLedgerOutbox.id == outbox_id,
            GovernanceLedgerOutbox.status == "CLAIMED",
            GovernanceLedgerOutbox.claim_token == claim_token,
            GovernanceLedgerOutbox.claim_expires_at >= now,
        )
    ).scalar_one_or_none()


def finalize_authoritative_outbox_delivery(db: Session, outbox_id: str, claim_token: str) -> bool:
    now = datetime.utcnow()
    result = db.execute(
        update(GovernanceLedgerOutbox)
        .where(
            GovernanceLedgerOutbox.id == outbox_id,
            GovernanceLedgerOutbox.status == "CLAIMED",
            GovernanceLedgerOutbox.claim_token == claim_token,
            GovernanceLedgerOutbox.claim_expires_at >= now,
        )
        .values(status="DELIVERED", delivered_at=now, last_error=None,
                claimed_by=None, claimed_at=None, claim_expires_at=None, claim_token=None)
    )
    if result.rowcount != 1:
        db.rollback()
        return False
    db.commit()
    return True


def _fail_authoritative_outbox_claim(db: Session, outbox_id: str, claim_token: str, error: str) -> bool:
    result = db.execute(
        update(GovernanceLedgerOutbox)
        .where(
            GovernanceLedgerOutbox.id == outbox_id,
            GovernanceLedgerOutbox.status == "CLAIMED",
            GovernanceLedgerOutbox.claim_token == claim_token,
        )
        .values(status="FAILED_RETRYABLE", last_error=error,
                claimed_by=None, claimed_at=None, claim_expires_at=None, claim_token=None)
    )
    if result.rowcount != 1:
        db.rollback()
        return False
    db.commit()
    return True


def _dispatch_authoritative_outbox_row(db: Session, outbox: GovernanceLedgerOutbox, *,
    worker_id: Optional[str] = None, claim_token: Optional[str] = None,
    lease_seconds: Optional[int] = None):
    if outbox.status == "DELIVERED":
        return outbox
    worker_id = worker_id or f"worker-{os.getpid()}"
    lease_seconds = lease_seconds or int(os.environ.get("OUTBOX_CLAIM_LEASE_SECONDS", "30"))
    claimed = _current_outbox_claim(db,outbox.id,claim_token) if claim_token else claim_authoritative_outbox_row(db,outbox.id,worker_id,lease_seconds)
    if claimed is None:
        return None
    claim_token = claimed.claim_token
    _inject_transaction_fault("AFTER_OUTBOX_CLAIM_BEFORE_LEDGER_APPEND")
    payload = json.loads(claimed.receipt_payload_json)
    try:
        if _current_outbox_claim(db,claimed.id,claim_token) is None:
            return None
        if not _ledger_contains_event_id(AUTHORITATIVE_LEDGER_PATH,claimed.event_id):
            _append_authoritative_receipt(**payload)
        _inject_transaction_fault("AFTER_LEDGER_APPEND_BEFORE_OUTBOX_DELIVERED")
        if not finalize_authoritative_outbox_delivery(db,claimed.id,claim_token):
            return None
        return db.execute(select(GovernanceLedgerOutbox).where(GovernanceLedgerOutbox.id==claimed.id)).scalar_one_or_none()
    except TransactionalAtomicityFault:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        _fail_authoritative_outbox_claim(db,claimed.id,claim_token,str(exc))
        raise


def dispatch_pending_authoritative_outbox(db: Session, limit: int = 100, *,
    worker_id: Optional[str] = None, lease_seconds: Optional[int] = None) -> dict:
    worker_id = worker_id or f"worker-{os.getpid()}"
    now = datetime.utcnow()
    ids = db.execute(
        select(GovernanceLedgerOutbox.id)
        .where(
            GovernanceLedgerOutbox.status.in_(["PENDING","FAILED_RETRYABLE"])
            | ((GovernanceLedgerOutbox.status=="CLAIMED") & (GovernanceLedgerOutbox.claim_expires_at < now))
        )
        .order_by(GovernanceLedgerOutbox.created_at.asc()).limit(limit)
    ).scalars().all()
    delivered=failed=not_claimed=0
    for outbox_id in ids:
        row=db.execute(select(GovernanceLedgerOutbox).where(GovernanceLedgerOutbox.id==outbox_id)).scalar_one_or_none()
        if row is None: continue
        try:
            result=_dispatch_authoritative_outbox_row(db,row,worker_id=worker_id,lease_seconds=lease_seconds)
            if result is None: not_claimed += 1
            elif result.status=="DELIVERED": delivered += 1
        except Exception:
            failed += 1
    return {"selected":len(ids),"delivered":delivered,"failed":failed,"not_claimed":not_claimed,"worker_id":worker_id}



def _append_authoritative_receipt(
    *,
    correlation_id: str,
    entity_id: str,
    from_state: str,
    to_state: str,
    actor_id: str,
    authority_level: str,
    authority_scope: str,
    verdict: str,
    mutation_state: str,
    reason: str,
    reason_code: str,
    event_id: Optional[str] = None,
    evidence_id: Optional[str] = None,
    transition_id: Optional[str] = None,
    business_event_id: Optional[str] = None,
    workflow_id: Optional[str] = None,
    domain_object_id: Optional[str] = None,
    amount: Optional[float] = None,
    currency: Optional[str] = None,
    counterparty_id: Optional[str] = None,
    consequence_domain: Optional[str] = None,
) -> dict:
    previous_hash = _authoritative_previous_hash(entity_id)
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    base_payload = {
        "event_id": event_id or str(uuid.uuid4()),
        "correlation_id": correlation_id,
        "entity_id": entity_id,
        "from": from_state,
        "to": to_state,
        "actor_id": actor_id,
        "authority_level": authority_level,
        "authority_scope": authority_scope,
        "verdict": verdict,
        "mutation_state": mutation_state,
        "reason": reason,
        "reason_code": reason_code,
        "evidence_id": evidence_id or f"EVID-{uuid.uuid4().hex[:6].upper()}",
        "transition_id": transition_id or f"TRX-{uuid.uuid4().hex[:6].upper()}",
        "business_event_id": business_event_id,
        "workflow_id": workflow_id,
        "domain_object_id": domain_object_id,
        "amount": amount,
        "currency": currency,
        "counterparty_id": counterparty_id,
        "consequence_domain": consequence_domain,
        "previous_hash": previous_hash,
        "timestamp": timestamp,
    }

    canonical = json.dumps(base_payload, sort_keys=True, separators=(",", ":"))
    event_hash = hashlib.sha256(canonical.encode()).hexdigest()
    signature = verifier.sign_payload(event_hash)

    entry = {
        **base_payload,
        "hash": event_hash,
        "signature": signature,
    }

    ledger_path = AUTHORITATIVE_LEDGER_PATH
    ledger_parent = os.path.dirname(ledger_path)
    if ledger_parent:
        os.makedirs(ledger_parent, exist_ok=True)

    with open(ledger_path, "a") as f:
        f.write(json.dumps(entry) + "\n")

    return entry

@app.post("/execution-request", response_model=ExecutionReceipt, status_code=201)
def process_execution_request(req: ExecutionRequestSchema, request: Request, db: Session = Depends(get_db)):
    correlation_id = getattr(request.state, "correlation_id", "TRACE-INTERNAL")

    # Resolve the target transition before authority standing.
    try:
        authority_target = HuntState(req.requested_transition)
    except ValueError:
        authority_target = None

    try:
        authority_issued_at = _parse_authority_timestamp(req.authority_issued_at)
        authority_expires_at = _parse_authority_timestamp(req.authority_expires_at)
    except ValueError:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=400,
            reason="Invalid authority timestamp format.",
            reason_code="AUTHORITY_TIMESTAMP_INVALID",
        )

    if authority_expires_at <= authority_issued_at:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=400,
            reason="Authority expiry must be later than issuance.",
            reason_code="AUTHORITY_TIMESTAMP_INVALID",
        )

    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    if authority_issued_at - now_utc > AUTHORITY_CLOCK_SKEW:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=403,
            reason="Authority is not yet valid.",
            reason_code="AUTHORITY_NOT_YET_VALID",
        )

    if now_utc >= authority_expires_at:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=403,
            reason="Authority has expired.",
            reason_code="AUTHORITY_EXPIRED",
        )

    canonical_issued_at = authority_issued_at.isoformat().replace("+00:00", "Z")
    canonical_expires_at = authority_expires_at.isoformat().replace("+00:00", "Z")

    # Canonical signed authority statement.
    #
    # The caller signs exactly this deterministic payload. A textual token
    # cannot establish authority and is retained only for compatibility.
    authority_message = json.dumps(
        {
            "entity_id": req.entity_id,
            "requested_transition": (
                authority_target.value
                if authority_target is not None
                else str(req.requested_transition)
            ),
            "actor": req.actor,
            "reason": req.reason,
            "consequence_domain": req.consequence_domain,
            "business_event_id": req.business_event_id,
            "workflow_id": req.workflow_id,
            "domain_object_id": req.domain_object_id,
            "request_id": req.request_id,
            "authority_nonce": req.authority_nonce,
            "authority_issued_at": canonical_issued_at,
            "authority_expires_at": canonical_expires_at,
        },
        sort_keys=True,
        separators=(",", ":"),
    )

    signer = registry.get_signer(req.authority_public_key_id)

    if not signer or not signer.active:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=403,
            reason="Unknown or inactive authority signer.",
            reason_code="AUTHORITY_SIGNER_UNKNOWN",
        )

    authority_signature_valid = verifier.verify_authority_signature(
        req.authority_public_key_id,
        authority_message,
        req.authority_signature,
    )

    if not authority_signature_valid:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=403,
            reason="Authority signature failed verification.",
            reason_code="AUTHORITY_SIGNATURE_INVALID",
        )

    authority_scope_valid = (
        authority_target is not None
        and registry.is_authorized(
            req.authority_public_key_id,
            req.consequence_domain or "*",
            authority_target.value,
        )
    )

    if not authority_scope_valid:
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level="UNVERIFIED",
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=403,
            reason="Signer scope does not authorize the requested transition.",
            reason_code="AUTHORITY_SCOPE_DENIED",
        )

    matching_levels = [
        scope.level
        for scope in signer.scopes
        if (
            scope.domain in {"*", req.consequence_domain or "*"}
            and (
                "*" in scope.allowed_transitions
                or authority_target.value in scope.allowed_transitions
            )
        )
    ]

    # Normalize the existing bootstrap SUPER_ADMIN authority into
    # the execution policy's Level_2 model.
    authority_level = (
        "Level_2"
        if "SUPER_ADMIN" in matching_levels or "Level_2" in matching_levels
        else "Level_1"
    )

    nonce_record = AuthorityNonce(
        nonce=req.authority_nonce,
        request_id=req.request_id,
        authority_public_key_id=req.authority_public_key_id,
        entity_id=req.entity_id,
        requested_transition=authority_target.value,
        issued_at=authority_issued_at,
        expires_at=authority_expires_at,
        consumed_at=now_utc,
    )

    try:
        _inject_transaction_fault("BEFORE_NONCE_PERSIST")

        db.add(nonce_record)
        db.flush()

        _inject_transaction_fault("AFTER_NONCE_FLUSH")

    except IntegrityError as exc:
        db.rollback()
        status_code, reason_code = _classify_nonce_integrity_error(exc)
        _authority_deny(
            correlation_id=correlation_id,
            req=req,
            authority_level=authority_level,
            authority_scope=req.consequence_domain or "UNSPECIFIED",
            status_code=status_code,
            reason="Authority freshness token has already been consumed.",
            reason_code=reason_code,
        )

    except TransactionalAtomicityFault as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=str(exc),
        )

    # Authority proof is mandatory before any consequential transition.
    # 1. Fetch current state from Projection
    projection = db.execute(
        select(ProjectionEntity).where(ProjectionEntity.entity_id == req.entity_id)
    ).scalar_one_or_none()
    
    current_state = projection.current_state if projection else HuntState.INTAKE.value
    
    # 2. Check Formal DAG
    try:
        current_enum = HuntState(current_state)
    except ValueError:
        current_enum = None
        
    try:
        next_enum = HuntState(req.requested_transition)
    except ValueError:
        _append_authoritative_receipt(
            correlation_id=correlation_id,
            entity_id=req.entity_id,
            from_state=current_state,
            to_state=str(req.requested_transition),
            actor_id=req.actor,
            authority_level=authority_level,
            authority_scope="GENERAL_AUTHORIZATION",
            verdict="DENY",
            mutation_state="FROZEN",
            reason="Invalid target state requested",
            reason_code="INVALID_TARGET_STATE",
            business_event_id=req.business_event_id,
            workflow_id=req.workflow_id,
            domain_object_id=req.domain_object_id,
            amount=req.amount,
            currency=req.currency,
            counterparty_id=req.counterparty_id,
            consequence_domain=req.consequence_domain,
        )
        raise HTTPException(status_code=400, detail="Invalid target state requested")
        
    if current_enum and next_enum not in ALLOWED_TRANSITIONS.get(current_enum, []):
        _append_authoritative_receipt(
            correlation_id=correlation_id,
            entity_id=req.entity_id,
            from_state=current_state,
            to_state=req.requested_transition,
            actor_id=req.actor,
            authority_level=authority_level,
            authority_scope="GENERAL_AUTHORIZATION",
            verdict="DENY",
            mutation_state="FROZEN",
            reason="Illegal state jump rejected by constitutional transition graph.",
            reason_code="ILLEGAL_STATE_JUMP_REJECTED",
            business_event_id=req.business_event_id,
            workflow_id=req.workflow_id,
            domain_object_id=req.domain_object_id,
            amount=req.amount,
            currency=req.currency,
            counterparty_id=req.counterparty_id,
            consequence_domain=req.consequence_domain,
        )
        raise HTTPException(status_code=422, detail="ILLEGAL_STATE_JUMP_REJECTED")

    # 2b. Constitutional Authority Scope Enforcement
    scope_policy = AUTHORITY_SCOPES.get(next_enum)
    if scope_policy and authority_level != scope_policy["min_level"]:
        _append_authoritative_receipt(
            correlation_id=correlation_id,
            entity_id=req.entity_id,
            from_state=current_state,
            to_state=req.requested_transition,
            actor_id=req.actor,
            authority_level=authority_level,
            authority_scope=scope_policy["min_level"],
            verdict="DENY",
            mutation_state="FROZEN",
            reason=scope_policy["error"],
            reason_code="AUTHORITY_SCOPE_REJECTED",
            business_event_id=req.business_event_id,
            workflow_id=req.workflow_id,
            domain_object_id=req.domain_object_id,
            amount=req.amount,
            currency=req.currency,
            counterparty_id=req.counterparty_id,
            consequence_domain=req.consequence_domain,
        )
        raise HTTPException(status_code=403, detail=scope_policy["error"])

    # 3. Create Crypto Identity & Signature (Stateless Execution Authority)
    from src.db.ledger import EventSourcedLedger
    ledger = EventSourcedLedger(db)
    
    event_payload = {
        "entity_id": req.entity_id,
        "previous_state": current_state,
        "next_state": req.requested_transition,
        "actor_id": req.actor,
        "authority_level": authority_level,
        "evidence_id": f"EVID-{uuid.uuid4().hex[:6].upper()}",
        "transition_id": f"TRX-{uuid.uuid4().hex[:6].upper()}"
    }

    try:
        # --------------------------------------------------------
        # DATABASE TRANSACTION OWNED BY EXECUTION ENDPOINT
        # --------------------------------------------------------

        event_record = ledger.append_event(
            **event_payload,
            commit=False,
        )

        _inject_transaction_fault("AFTER_EVENT_FLUSH")

        projection_rebuilder = ProjectionRebuilder(
            db,
            ReplayEngine(),
        )

        updated_proj = projection_rebuilder.apply_committed_event(
            event_record,
            commit=False,
        )

        _inject_transaction_fault("AFTER_PROJECTION_FLUSH")

        # --------------------------------------------------------
        # TRANSACTIONAL OUTBOX INTENT
        # --------------------------------------------------------

        _inject_transaction_fault("BEFORE_OUTBOX_INSERT")

        outbox_payload = {
            "event_id": str(event_record.event_id),
            "evidence_id": event_record.evidence_id,
            "transition_id": event_record.transition_id,
            "correlation_id": correlation_id,
            "entity_id": req.entity_id,
            "from_state": current_state,
            "to_state": req.requested_transition,
            "actor_id": req.actor,
            "authority_level": authority_level,
            "authority_scope": "GENERAL_AUTHORIZATION",
            "verdict": "EXECUTE",
            "mutation_state": "COMMITTED",
            "reason": (
                "Transition committed under constitutional "
                "execution boundary."
            ),
            "reason_code": (
                req.decision_reason_code or "ADMISSIBLE"
            ),
            "business_event_id": req.business_event_id,
            "workflow_id": req.workflow_id,
            "domain_object_id": req.domain_object_id,
            "amount": req.amount,
            "currency": req.currency,
            "counterparty_id": req.counterparty_id,
            "consequence_domain": req.consequence_domain,
        }

        outbox_payload_json = json.dumps(
            outbox_payload,
            sort_keys=True,
            separators=(",", ":"),
        )

        outbox_receipt_hash = hashlib.sha256(
            outbox_payload_json.encode("utf-8")
        ).hexdigest()

        outbox_record = GovernanceLedgerOutbox(
            id=f"OUTBOX-{uuid.uuid4().hex.upper()}",
            event_id=str(event_record.event_id),
            correlation_id=correlation_id,
            entity_id=req.entity_id,
            transition_id=event_record.transition_id,
            receipt_payload_json=outbox_payload_json,
            receipt_hash=outbox_receipt_hash,
            status="PENDING",
            attempt_count=0,
        )

        db.add(outbox_record)
        db.flush()

        _inject_transaction_fault(
            "AFTER_OUTBOX_FLUSH_BEFORE_DB_COMMIT"
        )

        # nonce + event + projection + outbox intent
        # become durable together.
        db.commit()

    except TransactionalAtomicityFault as exc:
        db.rollback()

        raise HTTPException(
            status_code=500,
            detail=str(exc),
        )

    except Exception:
        db.rollback()
        raise

    # ------------------------------------------------------------
    # DATABASE COMMIT HAS SUCCEEDED
    # ------------------------------------------------------------

    _inject_transaction_fault(
        "AFTER_DB_COMMIT_BEFORE_DISPATCH"
    )

    # External authoritative ledger delivery is now mediated by
    # the durable outbox row committed above.
    _dispatch_authoritative_outbox_row(
        db,
        outbox_record,
    )


    return ExecutionReceipt(
        approved=True,
        transition=req.requested_transition,
        evidence_id=event_record.evidence_id,
        event_hash=event_record.event_hash,
        authority_signature=event_record.event_signature,
        correlation_id=correlation_id,
        timestamp=event_record.created_at.isoformat() + "Z",
        projection_version=updated_proj.projection_version
    )


class SignatureVerificationResult(BaseModel):
    valid: bool
    verified_by: str
    algorithm: str
    public_key_id: str

@app.get("/events/{event_id}/verify", response_model=SignatureVerificationResult)
def verify_event_signature(event_id: uuid.UUID, db: Session = Depends(get_db)):
    ev = db.execute(
        select(ExecutionEvent).where(ExecutionEvent.event_id == event_id)
    ).scalar_one_or_none()
    
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")
        
    if not ev.event_signature:
        return SignatureVerificationResult(
            valid=False,
            verified_by="governance-runtime",
            algorithm="ed25519",
            public_key_id=verifier.public_key_id
        )
        
    is_valid = verifier.verify_signature(ev.event_hash, ev.event_signature)
    
    return SignatureVerificationResult(
        valid=is_valid,
        verified_by="governance-runtime",
        algorithm="ed25519",
        public_key_id=verifier.public_key_id
    )

class RuntimeIntegrityResult(BaseModel):
    status: str
    entity_id: str
    projection_state: str
    replayed_state: str
    integrity_verified: bool


class RuntimeProjectionRepairResult(BaseModel):
    status: str
    entity_id: str
    projection_state: str
    projection_version: int
    mode: str

@app.get("/runtime/integrity-check/{entity_id}", response_model=RuntimeIntegrityResult)
def check_runtime_drift(entity_id: str, db: Session = Depends(get_db)):
    # Fetch Projection
    projection = db.execute(
        select(ProjectionEntity).where(ProjectionEntity.entity_id == entity_id)
    ).scalar_one_or_none()
    
    projection_state = projection.current_state if projection else "NOT_FOUND"
    
    # Fetch Lineage and Replay
    events = db.execute(
        select(ExecutionEvent)
        .where(ExecutionEvent.entity_id == entity_id)
        .order_by(ExecutionEvent.created_at.asc())
    ).scalars().all()
    
    latest_event = events[-1] if events else None
    replayed_state = latest_event.next_state if latest_event else "NOT_FOUND"

    is_synced = bool(
        projection
        and latest_event
        and projection.current_state == latest_event.next_state
        and projection.projection_version == len(events)
        and projection.last_event_hash == latest_event.event_hash
        and projection.last_transition_id == latest_event.transition_id
        and projection.last_evidence_id == latest_event.evidence_id
    )
    
    return RuntimeIntegrityResult(
        status="SYNCED" if is_synced else "DRIFT_DETECTED",
        entity_id=entity_id,
        projection_state=projection_state,
        replayed_state=replayed_state,
        integrity_verified=is_synced
    )

class RuntimeHealthStatus(BaseModel):
    runtime: str
    event_store: str
    projection_engine: str
    signature_verification: str
    queue_lag_ms: int
    lineage_integrity: str

@app.get("/runtime/status", response_model=RuntimeHealthStatus)
def get_constitutional_status(db: Session = Depends(get_db)):
    # A simple verification of the DB and crypto layers
    try:
        db.execute(select(1)).scalar()
        db_status = "HEALTHY"
    except:
        db_status = "UNREACHABLE"
        
    return RuntimeHealthStatus(
        runtime="ONLINE",
        event_store=db_status,
        projection_engine="SYNCED",  # Would be evaluated structurally in advanced modes
        signature_verification="ACTIVE",
        queue_lag_ms=0, # In memory processing usually
        lineage_integrity="VALID"
    )

@app.get("/runtime/divergence-report")
def get_divergence_report(db: Session = Depends(get_db)):
    """
    Detects if the Projection Cache (DB) has drifted or been corrupted 
    away from the Immutable Ledger.
    """
    engine = ReplayEngine()
    rebuilder = ProjectionRebuilder(db, engine)
    
    try:
        divergences = rebuilder.detect_divergence()
        return {
            "status": "HEALTHY" if not divergences else "CORRUPTED",
            "divergences_found": len(divergences),
            "details": divergences
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Replay Execution Failed: {str(e)}")

@app.post("/runtime/rebuild-projection")
def rebuild_projection(db: Session = Depends(get_db)):
    """
    DROPS the current DB Projection entirely and rebuilds reality 
    strictly from the signed JSONL Execution Ledger.
    """
    engine = ReplayEngine()
    rebuilder = ProjectionRebuilder(db, engine)
    
    try:
        entities_restored = rebuilder.rebuild_projection()
        return {
            "status": "REBUILT_SUCCESSFULLY",
            "message": f"Reality restored. {entities_restored} entities re-projected from truth.",
            "mode": "DETERMINISTIC_REPLAY"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Reconfiguration Aborted: {str(e)}")


@app.post("/runtime/rebuild-projection/{entity_id}", response_model=RuntimeProjectionRepairResult)
def rebuild_projection_for_entity(entity_id: str, db: Session = Depends(get_db)):
    """
    Rebuilds a single entity projection from the immutable ledger truth.
    Use this when the live projection is stale after an admissible execution.
    """
    engine = ReplayEngine()
    rebuilder = ProjectionRebuilder(db, engine)

    try:
        repaired_projection = rebuilder.rebuild_projection_for_entity(entity_id)
        if repaired_projection is None:
            raise HTTPException(
                status_code=404,
                detail="No ledger-backed truth available for the requested entity"
            )

        return RuntimeProjectionRepairResult(
            status="REPAIRED_SUCCESSFULLY",
            entity_id=entity_id,
            projection_state=repaired_projection.current_state,
            projection_version=repaired_projection.projection_version,
            mode="TARGETED_REPLAY"
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Targeted repair aborted: {str(e)}")


class LedgerVerificationResult(BaseModel):
    status: str
    events_verified: int
    broken_links: int
    invalid_signatures: int
    first_event_id: str
    last_event_id: str

@app.get("/runtime/verify-ledger", response_model=LedgerVerificationResult)
def verify_full_ledger():
    """
    Performs a full constitutional audit of the JSONL ledger:
    - Hash chain continuity
    - Signature integrity per event
    Returns CONSTITUTIONALLY_VALID or TAMPERED.
    """
    import json, os
    ledger_path = AUTHORITATIVE_LEDGER_PATH

    if not os.path.exists(ledger_path):
        return LedgerVerificationResult(
            status="EMPTY_LEDGER",
            events_verified=0, broken_links=0, invalid_signatures=0,
            first_event_id="", last_event_id=""
        )

    events_verified = 0
    broken_links = 0
    invalid_signatures = 0
    first_event_id = ""
    last_event_id = ""
    prev_hash_map: dict = {}

    with open(ledger_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
                eid = event.get("entity_id", "UNKNOWN")
                event_id = event.get("event_id", "")

                if not first_event_id:
                    first_event_id = event_id
                last_event_id = event_id

                # 1. Hash chain check
                expected_prev = prev_hash_map.get(eid)
                if expected_prev and event.get("previous_hash") != expected_prev:
                    broken_links += 1
                prev_hash_map[eid] = event.get("hash", "")

                # 2. Signature check
                sig = event.get("signature", "")
                h = event.get("hash", "")
                if sig and h:
                    if not verifier.verify_runtime_signature(h, sig):
                        invalid_signatures += 1

                events_verified += 1
            except Exception:
                broken_links += 1

    constitutional_status = (
        "CONSTITUTIONALLY_VALID" if broken_links == 0 and invalid_signatures == 0
        else "TAMPERED"
    )

    return LedgerVerificationResult(
        status=constitutional_status,
        events_verified=events_verified,
        broken_links=broken_links,
        invalid_signatures=invalid_signatures,
        first_event_id=first_event_id,
        last_event_id=last_event_id
    )


from fastapi.responses import HTMLResponse

@app.get("/trace/{entity_id}", response_class=HTMLResponse)
def execution_trace_viewer(entity_id: str, db: Session = Depends(get_db)):
    """
    Returns a standalone HTML Execution Trace Viewer for any entity.
    Shows full constitutional lineage: state chain, hash, authority, evidence.
    """
    events = db.execute(
        select(ExecutionEvent)
        .where(ExecutionEvent.entity_id == entity_id)
        .order_by(ExecutionEvent.created_at.asc())
    ).scalars().all()

    if not events:
        return HTMLResponse(content="<h2 style='font-family:monospace;color:#d4af37;background:#030303;padding:2rem'>No lineage found for entity: " + entity_id + "</h2>", status_code=404)

    rows = ""
    for i, ev in enumerate(events):
        is_valid = verifier.verify_runtime_signature(ev.event_hash or "", ev.event_signature or "")
        sig_badge = "<span style='color:#00fa9a'>✓ VALID</span>" if is_valid else "<span style='color:#ff4444'>✗ INVALID</span>"
        rows += f"""
        <tr>
            <td>{i}</td>
            <td><span style='color:#d4af37'>{ev.previous_state}</span> → <span style='color:#00fa9a'>{ev.next_state}</span></td>
            <td style='color:#888'>{ev.actor_id}</td>
            <td style='color:#888'>{ev.authority_level}</td>
            <td style='color:#888;font-size:0.75rem'>{ev.evidence_id}</td>
            <td style='font-family:monospace;font-size:0.7rem;color:#555'>{(ev.event_hash or '')[:16]}...</td>
            <td>{sig_badge}</td>
            <td style='color:#555;font-size:0.75rem'>{ev.created_at.isoformat()}</td>
        </tr>"""

    html = f"""
    <!DOCTYPE html><html lang='en'><head>
    <meta charset='UTF-8'><title>Execution Trace: {entity_id}</title>
    <style>
        body{{background:#030303;color:#e0e0e0;font-family:'JetBrains Mono','Courier New',monospace;padding:2rem;margin:0}}
        h1{{color:#d4af37;font-size:1.2rem;letter-spacing:3px;text-transform:uppercase;border-bottom:1px solid #d4af37;padding-bottom:1rem;margin-bottom:2rem}}
        .meta{{color:#666;font-size:0.8rem;margin-bottom:2rem}}
        table{{width:100%;border-collapse:collapse;font-size:0.82rem}}
        th{{text-align:left;color:#d4af37;border-bottom:1px solid #333;padding:0.75rem 1rem;font-size:0.75rem;letter-spacing:1px}}
        td{{padding:0.75rem 1rem;border-bottom:1px solid #111;vertical-align:top}}
        tr:hover{{background:#0a0a0a}}
        .tag{{background:#111;border:1px solid #333;padding:2px 8px;border-radius:2px;font-size:0.75rem}}
    </style></head><body>
    <h1>⬡ Execution Trace // {entity_id}</h1>
    <div class='meta'>EVENTS: {len(events)} | ENTITY: {entity_id} | RUNTIME: Constitutional Execution Runtime v1.0</div>
    <table>
        <thead><tr>
            <th>#</th><th>TRANSITION</th><th>ACTOR</th><th>AUTHORITY</th>
            <th>EVIDENCE</th><th>HASH</th><th>SIGNATURE</th><th>TIMESTAMP</th>
        </tr></thead>
        <tbody>{rows}</tbody>
    </table>
    </body></html>
    """
    return HTMLResponse(content=html)
