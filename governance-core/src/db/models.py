from datetime import datetime
import uuid
from sqlalchemy import Column, String, DateTime, Integer, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import declarative_base

Base = declarative_base()

class ExecutionEvent(Base):
    """
    The Immutable Source of Truth (Event Source Ledger).
    Uses PostgreSQL UUID for native high performance correlation.
    """
    __tablename__ = "governance_execution_events"

    # In a Postgres environment we map this to native UUID types if available
    event_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(String(100), nullable=False, index=True)
    
    previous_state = Column(String(50), nullable=False)
    next_state = Column(String(50), nullable=False)
    
    actor_id = Column(String(100), nullable=False)
    authority_level = Column(String(50), nullable=False)
    
    evidence_id = Column(String(100), nullable=False, unique=True)
    transition_id = Column(String(100), nullable=False)
    
    event_hash = Column(String(64), nullable=False, unique=True, index=True)
    previous_event_hash = Column(String(64), nullable=False)
    
    event_signature = Column(String(256), nullable=True) # Authority signature confirming this record
    
    created_at = Column(DateTime, default=datetime.utcnow)

class ProjectionEntity(Base):
    """
    The "Dumb" Synchronized Projection Output table.
    We rebuild this entirely from the Ledger if ever compromised.
    """
    __tablename__ = "governance_projection_cache"
    
    entity_id = Column(String(100), primary_key=True)
    current_state = Column(String(50), nullable=False)
    projection_version = Column(Integer, nullable=False, default=1)
    last_event_hash = Column(String(64), nullable=True)
    last_transition_id = Column(String(100), nullable=True)
    last_evidence_id = Column(String(100), nullable=True)
    last_updated = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AuthorityNonce(Base):
    """
    Runtime replay-protection registry.

    This table is deliberately separate from:
      - governance_execution_events (immutable execution history)
      - governance_projection_cache (rebuildable projection)

    A nonce represents authorization freshness state, not a business
    execution event.

    The nonce value is globally unique. Insertion therefore acts as the
    database-enforced replay boundary.
    """
    __tablename__ = "governance_authority_nonces"

    nonce = Column(String(128), primary_key=True)

    request_id = Column(
        String(100),
        nullable=False,
        unique=True,
        index=True,
    )

    authority_public_key_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    entity_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    requested_transition = Column(
        String(50),
        nullable=False,
    )

    issued_at = Column(
        DateTime,
        nullable=False,
    )

    expires_at = Column(
        DateTime,
        nullable=False,
    )

    consumed_at = Column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
    )


class ConstitutionalAuthorityNonce(Base):
    """
    Replay boundary for domain-neutral constitutional evaluations.
    Separate from execution-transition authority state.
    """
    __tablename__ = "governance_constitutional_authority_nonces"

    nonce = Column(String(128), primary_key=True)

    request_id = Column(
        String(100),
        nullable=False,
        unique=True,
        index=True,
    )

    authority_public_key_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    actor_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    intent = Column(
        String(200),
        nullable=False,
    )

    authority_domain = Column(
        String(50),
        nullable=False,
    )

    authority_action = Column(
        String(50),
        nullable=False,
    )

    issued_at = Column(
        DateTime,
        nullable=False,
    )

    expires_at = Column(
        DateTime,
        nullable=False,
    )

    consumed_at = Column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
    )


class ConstitutionalReceiptRecord(Base):
    """
    Durable constitutional decision receipt.
    This is not an execution event or projection.
    """
    __tablename__ = "governance_constitutional_receipts"

    receipt_id = Column(
        String(100),
        primary_key=True,
    )

    request_id = Column(
        String(100),
        nullable=False,
        unique=True,
        index=True,
    )

    actor_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    intent = Column(
        String(200),
        nullable=False,
        index=True,
    )

    decision = Column(
        String(32),
        nullable=False,
        index=True,
    )

    receipt_hash = Column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    previous_receipt_hash = Column(
        String(64),
        nullable=True,
    )

    signature = Column(
        String(256),
        nullable=False,
    )

    runtime_public_key = Column(
        String(128),
        nullable=False,
    )

    receipt_json = Column(
        Text,
        nullable=False,
    )

    created_at = Column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
        index=True,
    )


class GovernanceLedgerOutbox(Base):
    """
    Transactional handoff between committed governance execution state
    and the external authoritative ledger sink.

    The row is created in the SAME database transaction as:
      - authority nonce consumption
      - execution-event persistence
      - projection mutation

    External ledger delivery occurs only after database commit.
    """

    __tablename__ = "governance_ledger_outbox"

    id = Column(String(100), primary_key=True)

    event_id = Column(
        String(100),
        nullable=False,
        unique=True,
        index=True,
    )

    correlation_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    entity_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    transition_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    receipt_payload_json = Column(
        Text,
        nullable=False,
    )

    receipt_hash = Column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    status = Column(
        String(32),
        nullable=False,
        default="PENDING",
        index=True,
    )

    attempt_count = Column(
        Integer,
        nullable=False,
        default=0,
    )

    last_error = Column(
        Text,
        nullable=True,
    )

    created_at = Column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
    )

    delivered_at = Column(
        DateTime,
        nullable=True,
    )

    claimed_by = Column(String(100), nullable=True, index=True)
    claimed_at = Column(DateTime, nullable=True)
    claim_expires_at = Column(DateTime, nullable=True, index=True)
    claim_token = Column(String(100), nullable=True, index=True)
