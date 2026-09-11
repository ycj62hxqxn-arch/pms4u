import nacl.encoding
from src.crypto.detached_signatures import core_crypto

class VerifierAdapter:
    def __init__(self):
        self._core = core_crypto
        self.public_key_id = self._core.runtime_pk_id

    @property
    def runtime_public_key_hex(self) -> str:
        return self._core.runtime_verify_key.encode(
            encoder=nacl.encoding.HexEncoder
        ).decode()

    def sign_payload(self, message: str) -> str:
        return self._core.sign_payload(message)

    def verify_signature(self, message: str, signature_hex: str) -> bool:
        return self._core.verify_runtime_signature(message, signature_hex)

    def verify_runtime_signature(self, message: str, signature_hex: str) -> bool:
        """Alias used by IntegrityValidator during replay."""
        return self._core.verify_runtime_signature(message, signature_hex)

    def verify_authority_signature(
        self,
        public_key_id: str,
        message: str,
        signature_hex: str,
    ) -> bool:
        """Verify a detached signature against a registered authority."""
        return self._core.verify_authority_signature(
            public_key_id,
            message,
            signature_hex,
        )

verifier = VerifierAdapter()
