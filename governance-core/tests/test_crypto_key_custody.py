import importlib
import sys

import nacl.encoding
import nacl.signing
import pytest


def _clear_crypto_modules():
    for name in list(sys.modules):
        if name.startswith("src.crypto"):
            sys.modules.pop(name, None)


def test_runtime_signing_key_missing_fails_closed(monkeypatch):
    monkeypatch.delenv(
        "PMS4U_RUNTIME_SIGNING_KEY_HEX",
        raising=False,
    )
    monkeypatch.delenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX",
        raising=False,
    )
    monkeypatch.delenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_KEY_ID",
        raising=False,
    )

    _clear_crypto_modules()

    with pytest.raises(
        RuntimeError,
        match="PMS4U_RUNTIME_SIGNING_KEY_HEX is required",
    ):
        importlib.import_module(
            "src.crypto.detached_signatures"
        )


def test_runtime_and_authority_signatures(monkeypatch):
    runtime_key = nacl.signing.SigningKey.generate()
    authority_key = nacl.signing.SigningKey.generate()

    runtime_seed_hex = runtime_key.encode(
        encoder=nacl.encoding.HexEncoder
    ).decode()

    authority_public_hex = authority_key.verify_key.encode(
        encoder=nacl.encoding.HexEncoder
    ).decode()

    monkeypatch.setenv(
        "PMS4U_RUNTIME_SIGNING_KEY_HEX",
        runtime_seed_hex,
    )

    monkeypatch.setenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX",
        authority_public_hex,
    )

    monkeypatch.setenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_KEY_ID",
        "gov_pk_test_authority",
    )

    monkeypatch.setenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_INSTITUTION",
        "PMS4U_TEST_AUTHORITY",
    )

    _clear_crypto_modules()

    detached = importlib.import_module(
        "src.crypto.detached_signatures"
    )

    signer_registry = importlib.import_module(
        "src.crypto.signer_registry"
    )

    runtime_message = "runtime-receipt-test"

    runtime_signature = detached.core_crypto.sign_payload(
        runtime_message
    )

    assert detached.core_crypto.verify_runtime_signature(
        runtime_message,
        runtime_signature,
    )

    authority_message = "authority-request-test"

    authority_signature = authority_key.sign(
        authority_message.encode()
    ).signature.hex()

    assert detached.core_crypto.verify_authority_signature(
        "gov_pk_test_authority",
        authority_message,
        authority_signature,
    )

    assert signer_registry.registry.is_authorized(
        "gov_pk_test_authority",
        "SOCIAL",
        "PUBLISH_PUBLIC",
    )

    assert not detached.core_crypto.verify_authority_signature(
        "gov_pk_unknown",
        authority_message,
        authority_signature,
    )


def test_incomplete_authority_configuration_fails(monkeypatch):
    runtime_key = nacl.signing.SigningKey.generate()

    monkeypatch.setenv(
        "PMS4U_RUNTIME_SIGNING_KEY_HEX",
        runtime_key.encode(
            encoder=nacl.encoding.HexEncoder
        ).decode(),
    )

    monkeypatch.setenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_KEY_ID",
        "gov_pk_incomplete",
    )

    monkeypatch.delenv(
        "PMS4U_BOOTSTRAP_AUTHORITY_PUBLIC_KEY_HEX",
        raising=False,
    )

    _clear_crypto_modules()

    with pytest.raises(
        RuntimeError,
        match="Incomplete bootstrap authority configuration",
    ):
        importlib.import_module(
            "src.crypto.detached_signatures"
        )
