import os

import nacl.encoding
import nacl.signing

from .signer_registry import registry, SignerRegistry


class CryptoEnvVerifier:
    def __init__(self, signer_registry: SignerRegistry):
        self.registry = signer_registry

        signing_key_hex = os.environ.get(
            "PMS4U_RUNTIME_SIGNING_KEY_HEX"
        )

        if not signing_key_hex:
            raise RuntimeError(
                "PMS4U_RUNTIME_SIGNING_KEY_HEX is required. "
                "Runtime signing fails closed when no signing key is configured."
            )

        try:
            raw_key = bytes.fromhex(signing_key_hex)
        except ValueError as exc:
            raise RuntimeError(
                "PMS4U_RUNTIME_SIGNING_KEY_HEX must be valid hex."
            ) from exc

        if len(raw_key) != 32:
            raise RuntimeError(
                "PMS4U_RUNTIME_SIGNING_KEY_HEX must encode "
                "a 32-byte Ed25519 seed."
            )

        self.runtime_signing_key = nacl.signing.SigningKey(raw_key)
        self.runtime_verify_key = self.runtime_signing_key.verify_key

        verify_hex = self.runtime_verify_key.encode(
            encoder=nacl.encoding.HexEncoder
        ).decode()

        self.runtime_pk_id = "rt_pk_" + verify_hex[:12]

    def sign_payload(self, message: str) -> str:
        signed = self.runtime_signing_key.sign(message.encode())
        return signed.signature.hex()

    def verify_runtime_signature(
        self,
        message: str,
        signature_hex: str,
    ) -> bool:
        try:
            signature_bytes = bytes.fromhex(signature_hex)
            self.runtime_verify_key.verify(
                message.encode(),
                signature_bytes,
            )
            return True
        except Exception:
            return False

    def verify_authority_signature(
        self,
        public_key_id: str,
        message: str,
        signature_hex: str,
    ) -> bool:
        signer = self.registry.get_signer(public_key_id)

        if not signer or not signer.active:
            return False

        try:
            verify_key = nacl.signing.VerifyKey(
                signer.public_key_hex,
                encoder=nacl.encoding.HexEncoder,
            )

            signature_bytes = bytes.fromhex(signature_hex)

            verify_key.verify(
                message.encode(),
                signature_bytes,
            )

            return True

        except Exception:
            return False


core_crypto = CryptoEnvVerifier(registry)
