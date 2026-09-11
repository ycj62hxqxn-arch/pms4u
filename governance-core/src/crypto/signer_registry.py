import os
from typing import Dict, List, Optional

from pydantic import BaseModel


class AuthorityScope(BaseModel):
    domain: str
    allowed_transitions: List[str]
    level: str


class SignerIdentity(BaseModel):
    public_key_id: str
    public_key_hex: str
    institution: str
    active: bool
    scopes: List[AuthorityScope]


class SignerRegistry:
    def __init__(self):
        self._identities: Dict[str, SignerIdentity] = {}

    def register_signer(self, identity: SignerIdentity):
        self._identities[identity.public_key_id] = identity

    def get_signer(self, public_key_id: str) -> Optional[SignerIdentity]:
        return self._identities.get(public_key_id)

    def is_authorized(self, public_key_id: str, domain: str, transition: str) -> bool:
        identity = self.get_signer(public_key_id)

        if not identity or not identity.active:
            return False

        for scope in identity.scopes:
            if scope.domain == domain or scope.domain == "*":
                if transition in scope.allowed_transitions or "*" in scope.allowed_transitions:
                    return True

        return False

    def is_explicitly_authorized(
        self,
        public_key_id: str,
        domain: str,
        transition: str,
    ) -> bool:
        """
        Require an exact domain/action authority grant.

        Wildcard scopes are deliberately rejected at this boundary.
        """
        identity = self.get_signer(public_key_id)

        if identity is None or not identity.active:
            return False

        for scope in identity.scopes:
            if (
                scope.domain == domain
                and transition in scope.allowed_transitions
            ):
                return True

        return False


registry = SignerRegistry()


def _load_bootstrap_authority() -> None:
    public_key_hex = os.environ.get(
        "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX"
    )

    public_key_id = os.environ.get(
        "PMS4U_BOOTSTRAP_AUTHORITY_KEY_ID"
    )

    institution = os.environ.get(
        "PMS4U_BOOTSTRAP_AUTHORITY_INSTITUTION",
        "GTCS4U_CORE_GOVERNANCE",
    )

    # Authority registration is optional at import time.
    #
    # If no public authority is configured, no signer is trusted and all
    # authority verification attempts fail closed.
    if not public_key_hex and not public_key_id:
        return

    if not public_key_hex or not public_key_id:
        raise RuntimeError(
            "Incomplete bootstrap authority configuration: "
            "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX and "
            "PMS4U_BOOTSTRAP_AUTHORITY_KEY_ID must be provided together."
        )

    try:
        raw = bytes.fromhex(public_key_hex)
    except ValueError as exc:
        raise RuntimeError(
            "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX must be valid hex."
        ) from exc

    if len(raw) != 32:
        raise RuntimeError(
            "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX must encode "
            "a 32-byte Ed25519 public key."
        )

    registry.register_signer(
        SignerIdentity(
            public_key_id=public_key_id,
            public_key_hex=public_key_hex.lower(),
            institution=institution,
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



def _load_social_authority() -> None:
    public_key_hex = os.environ.get(
        "PMS4U_SOCIAL_AUTHORITY_PUBLIC_KEY_HEX"
    )
    public_key_id = os.environ.get(
        "PMS4U_SOCIAL_AUTHORITY_KEY_ID"
    )
    institution = os.environ.get(
        "PMS4U_SOCIAL_AUTHORITY_INSTITUTION",
        "PULSENET_SERVICE_AUTHORITY",
    )

    if not public_key_hex and not public_key_id:
        return

    if not public_key_hex or not public_key_id:
        raise RuntimeError(
            "Incomplete social authority configuration: "
            "PMS4U_SOCIAL_AUTHORITY_PUBLIC_KEY_HEX and "
            "PMS4U_SOCIAL_AUTHORITY_KEY_ID must be provided together."
        )

    try:
        raw = bytes.fromhex(public_key_hex)
    except ValueError as exc:
        raise RuntimeError(
            "PMS4U_SOCIAL_AUTHORITY_PUBLIC_KEY_HEX must be valid hex."
        ) from exc

    if len(raw) != 32:
        raise RuntimeError(
            "PMS4U_SOCIAL_AUTHORITY_PUBLIC_KEY_HEX must encode "
            "a 32-byte Ed25519 public key."
        )

    registry.register_signer(
        SignerIdentity(
            public_key_id=public_key_id,
            public_key_hex=public_key_hex.lower(),
            institution=institution,
            active=True,
            scopes=[
                AuthorityScope(
                    domain="SOCIAL",
                    allowed_transitions=["PUBLISH_PUBLIC"],
                    level="SERVICE_AUTHORITY",
                )
            ],
        )
    )

_load_bootstrap_authority()
_load_social_authority()
