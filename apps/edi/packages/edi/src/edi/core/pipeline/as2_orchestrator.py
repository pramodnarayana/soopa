"""AS2 Message Orchestrator for outbound RFC 4130 message preparation."""

from __future__ import annotations

import functools

import structlog
from secret_store.ports.secret_store_port import SecretStorePort

from edi.domain.partner.as2.builder import build_outbound_message
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.as2.messages import OutboundAS2Message
from edi.ports.outbound.crypto_service_port import CryptoServicePort

logger = structlog.get_logger(__name__)


async def _resolve_pem(
    vault_ref: str | None,
    inline_pem: str | None,
    vault: SecretStorePort | None,
) -> bytes | None:
    if vault_ref:
        if not vault:
            raise RuntimeError("Vault reference configured but no SecretStorePort provided.")
        raw = await vault.get_secret(vault_ref)
        return raw.encode() if isinstance(raw, str) else raw
    if inline_pem:
        return inline_pem.encode()
    return None


class AS2MessageOrchestrator:
    """Prepares a signed & encrypted OutboundAS2Message from a LocalAs2Profile + As2Connection."""

    def __init__(
        self,
        vault: SecretStorePort | None = None,
        crypto_service: CryptoServicePort | None = None,
    ) -> None:
        self.secret_store = vault
        self.crypto_service: CryptoServicePort | None = crypto_service

    async def build(
        self,
        *,
        raw_payload: bytes,
        local_profile: LocalAs2Profile,
        as2_connection: As2Connection,
        idempotency_key: str | None = None,
    ) -> OutboundAS2Message:
        if not local_profile.as2_id:
            raise ValueError("Missing 'as2_id' in Local AS2 Profile configuration.")
        if not as2_connection.remote_as2_id:
            raise ValueError("Missing 'remote_as2_id' in AS2 Connection configuration.")

        local_private_key_pem = await _resolve_pem(
            local_profile.private_key_vault_ref,
            None,
            self.secret_store,
        )
        local_cert_pem = await _resolve_pem(
            None,
            local_profile.public_cert_pem,
            self.secret_store,
        )
        # Honor separate encryption cert when configured; fall back to primary/signing cert
        remote_encryption_cert_pem = await _resolve_pem(
            None,
            as2_connection.effective_encryption_cert_pem,
            self.secret_store,
        )

        needs_signing = bool(local_private_key_pem and local_cert_pem)
        needs_encryption = bool(remote_encryption_cert_pem)
        if (needs_signing or needs_encryption) and self.crypto_service is None:
            raise ValueError(
                "CryptoServicePort is required when AS2 signing or encryption is configured."
            )

        sign_fn = (
            functools.partial(
                self.crypto_service.sign,
                private_key_pem=local_private_key_pem,
                public_cert_pem=local_cert_pem,
                algorithm=as2_connection.signature_algorithm.lower() or "sha256",
            )
            if (
                needs_signing
                and self.crypto_service is not None
                and local_private_key_pem
                and local_cert_pem
            )
            else None
        )

        encryption_alg: str = as2_connection.encryption_algorithm or "AES256"
        encrypt_fn = (
            functools.partial(
                self.crypto_service.encrypt,
                public_cert_pem=remote_encryption_cert_pem,
                algorithm=encryption_alg,
            )
            if (needs_encryption and self.crypto_service is not None and remote_encryption_cert_pem)
            else None
        )

        mdn_url: str | None = (
            as2_connection.async_mdn_url if as2_connection.mdn_mode == "ASYNC" else None
        )

        return build_outbound_message(
            payload=raw_payload,
            as2_from=local_profile.as2_id,
            as2_to=as2_connection.remote_as2_id,
            sign_fn=sign_fn,
            encrypt_fn=encrypt_fn,
            mdn_url=mdn_url,
            message_id=idempotency_key,
        )
