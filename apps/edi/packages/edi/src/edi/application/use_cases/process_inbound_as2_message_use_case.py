"""Application Use Case for Host-Routed Multi-Tenant Inbound AS2 Message Processing.

Architecture:
  - Strictly depends ONLY on domain models/services and outbound ports (zero adapter imports).
  - Resolves tenant deterministically from `Host: <tenant-slug>.<as2_base_domain>` BEFORE crypto
    or shard lookup.
  - Supports zero-downtime dual-key rollover on both local private keys and remote signing certs.
  - Uses tenant-scoped 5-tier InboundRoute resolution (partner-first + ISA override).
"""

from __future__ import annotations

import email
import functools
import json
import re
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from email import policy
from typing import Protocol

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork import generate_id
from seedwork.domain.exceptions import Result
from seedwork.id_registry import SystemIdPrefix

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.exceptions import (
    As2InboundError,
    EdiError,
    InvalidPayloadEdiError,
    OrchestrationError,
    RouteNotActiveEdiError,
    RouteNotFoundEdiError,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile, parse_as2_host
from edi.domain.partner.as2.messages import AS2Message, MDNResponse
from edi.domain.partner.as2.protocol import build_mdn, calculate_mic, parse_as2_request
from edi.domain.routing.enums import Direction, EdiConnectionType, EdiDirection
from edi.domain.routing.inbound_resolution import (
    InboundRouteResolution,
    InboundRouteResolutionStatus,
)
from edi.domain.transaction.ack_policy import is_functional_acknowledgment
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.edifact_wire import parse_edifact_wire_envelope
from edi.domain.transaction.enums import EdiStandard, MessageStatus, RecordStatus
from edi.domain.transaction.x12_wire import parse_x12_wire_envelope
from edi.ports.outbound.crypto_service_port import CryptoServicePort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort

logger = structlog.get_logger(__name__)

_AS2_PROCESSED_DISPOSITION = "automatic-action/MDN-sent-automatically; processed"
_INITIAL_MESSAGE_STATE = "EXTRACTED"


class _As2ConnectionLookupPort(Protocol):
    async def get_by_as2_headers(
        self,
        *,
        tenant_id: str,
        local_as2_id: str,
        remote_as2_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None: ...


class _InboundRouteLookupPort(Protocol):
    async def resolve_for_inbound(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
    ) -> InboundRouteResolution: ...


class _EdiMessageSaverPort(Protocol):
    async def save(self, aggregate: EdiMessage) -> object: ...


class InboundAs2DataPlaneUoWPort(Protocol):
    """Interface-segregated Data Plane UoW surface required by inbound AS2 ingestion.

    Reads replicated AS2 config (`as2_connections`, `inbound_routes`) and writes
    `edi_messages` exclusively on the tenant's Data Plane shard (zero Control Plane
    DB queries on the inbound hot path).
    """

    @property
    def as2_connections(self) -> _As2ConnectionLookupPort: ...
    @property
    def inbound_routes(self) -> _InboundRouteLookupPort: ...
    @property
    def edi_messages(self) -> _EdiMessageSaverPort: ...

    async def commit(self) -> None: ...


class InboundAs2DataPlaneFactoryPort(Protocol):
    """Interface-segregated Data Plane UoW factory for inbound AS2 ingestion."""

    def get_data_plane_uow(
        self, tenant_id: str, app_slug: str
    ) -> AbstractAsyncContextManager[InboundAs2DataPlaneUoWPort]: ...


@dataclass(frozen=True)
class ProcessInboundAs2Command:
    headers: Mapping[str, str]
    body_bytes: bytes
    host_header: str
    as2_base_domain: str


@dataclass(frozen=True)
class ProcessInboundAs2Result:
    mdn_body: bytes
    mdn_headers: Mapping[str, str]
    edi_message_id: str
    tenant_id: str
    isa_sender: str
    isa_receiver: str
    trading_partner_id: str
    as2_connection_id: str
    routing_error: EdiError | None = None


@dataclass(frozen=True)
class _ExtractedIsaMetadata:
    isa_sender: str
    isa_receiver: str
    transaction_type: str | None
    interchange_control_no: str | None
    gs_functional_id: str | None = None
    gs_sender: str | None = None
    gs_receiver: str | None = None


@dataclass(frozen=True)
class _ResolvedCryptoMaterial:
    active_local_priv_key: bytes | None
    active_local_cert: bytes | None
    prev_local_priv_key: bytes | None
    prev_local_cert: bytes | None
    active_remote_signing_cert: bytes | None
    prev_remote_signing_cert: bytes | None


class ProcessInboundAs2MessageUseCase:
    """Application Use Case orchestrating Host-routed multi-tenant inbound AS2 ingestion."""

    def __init__(
        self,
        dp_factory: InboundAs2DataPlaneFactoryPort,
        secret_store: SecretStorePort,
        crypto_service: CryptoServicePort,
        tenant_slug_resolver: TenantSlugResolverPort,
    ) -> None:
        self.dp_factory = dp_factory
        self.secret_store = secret_store
        self.crypto_service = crypto_service
        self.tenant_slug_resolver = tenant_slug_resolver

    async def process_inbound_message(
        self, command: ProcessInboundAs2Command
    ) -> Result[ProcessInboundAs2Result, As2InboundError]:
        # 1. Extract and validate tenant slug + environment from Host header BEFORE any crypto/DB shard lookup
        host_res = parse_as2_host(command.host_header, command.as2_base_domain)
        if host_res.is_err:
            return Result.fail(host_res.unwrap_err())
        parsed_host = host_res.unwrap()
        tenant_slug = parsed_host.tenant_slug

        tenant_info = await self.tenant_slug_resolver.resolve_by_slug(tenant_slug)
        if tenant_info is None or not tenant_info.is_active:
            logger.error(
                "as2_inbound_tenant_slug_rejected",
                tenant_slug=tenant_slug,
                environment=parsed_host.environment.value,
                found=tenant_info is not None,
                status=tenant_info.status if tenant_info else None,
            )
            return Result.fail(As2InboundError.tenant_slug_not_found(tenant_slug=tenant_slug))
        tenant_id = tenant_info.tenant_id

        # 2. Parse HTTP Request -> domain AS2Message
        parse_res = self._parse_request(command.headers, command.body_bytes)
        if parse_res.is_err:
            return Result.fail(parse_res.unwrap_err())
        as2_msg = parse_res.unwrap()

        logger.info(
            "as2_inbound_received",
            tenant_id=tenant_id,
            tenant_slug=tenant_slug,
            environment=parsed_host.environment.value,
            as2_from=as2_msg.as2_from,
            as2_to=as2_msg.as2_to,
            message_id=as2_msg.message_id,
        )

        # 3. Tenant-scoped lookup of (As2Connection, LocalAs2Profile)
        lookup_res = await self._lookup_connection(
            tenant_id=tenant_id,
            as2_from=as2_msg.as2_from,
            as2_to=as2_msg.as2_to,
            message_id=as2_msg.message_id,
        )
        if lookup_res.is_err:
            return Result.fail(lookup_res.unwrap_err())
        as2_connection, local_profile = lookup_res.unwrap()

        if local_profile.environment != parsed_host.environment:
            return Result.fail(
                As2InboundError.connection_not_found(
                    tenant_id=tenant_id,
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )

        # 4. Retrieve active + optional rollover cryptographic keys from SecretStorePort
        crypto_mat = await self._retrieve_keys(local_profile, as2_connection)

        # 5. Cryptographic Pipeline (Enforce security policy + Dual-Key Decrypt + Dual-Cert Verify + MIC)
        unbox_res = self._unbox_payload(
            as2_msg=as2_msg,
            original_headers=command.headers,
            as2_connection=as2_connection,
            crypto_mat=crypto_mat,
        )
        if unbox_res.is_err:
            return Result.fail(unbox_res.unwrap_err())
        final_payload, mic = unbox_res.unwrap()

        # 6. Extract Pure EDI & ISA Metadata
        pure_edi_bytes = self._extract_pure_edi(final_payload)
        isa_res = self._extract_isa_headers(
            pure_edi_bytes,
            as2_from=as2_msg.as2_from,
            as2_to=as2_msg.as2_to,
            message_id=as2_msg.message_id,
        )
        if isa_res.is_err:
            return Result.fail(isa_res.unwrap_err())
        isa_meta = isa_res.unwrap()

        # 7. Unified tenant-scoped InboundRoute resolution (skip lookup on empty interchanges without ST)
        route_res = (
            await self._resolve_tenant_inbound_route(
                tenant_id=tenant_id,
                trading_partner_id=as2_connection.trading_partner_id,
                isa_sender=isa_meta.isa_sender,
                isa_receiver=isa_meta.isa_receiver,
                gs_sender=isa_meta.gs_sender,
                gs_receiver=isa_meta.gs_receiver,
                transaction_type=isa_meta.transaction_type,
                as2_msg=as2_msg,
            )
            if isa_meta.transaction_type is not None
            else Result.ok(InboundRouteResolution(status=InboundRouteResolutionStatus.NOT_FOUND))
        )
        if route_res.is_err:
            return Result.fail(route_res.unwrap_err())
        resolution = route_res.unwrap()

        # 8. Generate signed Sync MDN using ACTIVE local key/cert
        sign_fn = None
        requires_signed = any(
            k.lower() == "disposition-notification-options" for k in as2_msg.headers
        )
        if requires_signed and crypto_mat.active_local_priv_key and crypto_mat.active_local_cert:
            sign_fn = functools.partial(
                self.crypto_service.sign,
                private_key_pem=crypto_mat.active_local_priv_key,
                public_cert_pem=crypto_mat.active_local_cert,
                algorithm=as2_connection.mdn_signing_algorithm.lower() or "sha256",
            )

        mdn: MDNResponse = build_mdn(
            as2_to=as2_msg.as2_to,
            as2_from=as2_msg.as2_from,
            message_id=as2_msg.message_id,
            disposition=_AS2_PROCESSED_DISPOSITION,
            mic=mic,
            sign_fn=sign_fn,
        )

        # 9. Persist EdiMessage to Tenant Data Plane
        routing_error = self._resolve_inbound_processing_error(
            isa_meta=isa_meta,
            resolution=resolution,
            as2_msg=as2_msg,
        )

        edi_message_id = await self._save_inbound_message(
            tenant_id=tenant_id,
            isa_meta=isa_meta,
            as2_connection=as2_connection,
            as2_msg=as2_msg,
            pure_edi_bytes=pure_edi_bytes,
            routing_error=routing_error,
            mdn_response=mdn.body.decode("utf-8", errors="ignore") if mdn.body else None,
        )

        return Result.ok(
            ProcessInboundAs2Result(
                mdn_body=mdn.body,
                mdn_headers=mdn.headers,
                edi_message_id=edi_message_id,
                tenant_id=tenant_id,
                isa_sender=isa_meta.isa_sender,
                isa_receiver=isa_meta.isa_receiver,
                trading_partner_id=as2_connection.trading_partner_id,
                as2_connection_id=as2_connection.id,
                routing_error=routing_error,
            )
        )

    # -------------------------------------------------------------------------
    # Private helpers
    # -------------------------------------------------------------------------

    def _parse_request(
        self, headers: Mapping[str, str], body_bytes: bytes
    ) -> Result[AS2Message, As2InboundError]:
        try:
            normalized_headers = {k.lower(): v for k, v in headers.items()}
            return Result.ok(parse_as2_request(normalized_headers, body_bytes))
        except ValueError as exc:
            return Result.fail(As2InboundError.parse_failed(reason=str(exc)))

    async def _lookup_connection(
        self,
        *,
        tenant_id: str,
        as2_from: str,
        as2_to: str,
        message_id: str,
    ) -> Result[tuple[As2Connection, LocalAs2Profile], As2InboundError]:
        async with self.dp_factory.get_data_plane_uow(tenant_id, EDI_CONFIG_APP_ID) as dp_uow:
            match = await dp_uow.as2_connections.get_by_as2_headers(
                tenant_id=tenant_id,
                local_as2_id=as2_to,
                remote_as2_id=as2_from,
            )
            if not match:
                return Result.fail(
                    As2InboundError.connection_not_found(
                        tenant_id=tenant_id,
                        as2_from=as2_from,
                        as2_to=as2_to,
                        message_id=message_id,
                    )
                )
            return Result.ok(match)

    async def _retrieve_secret_or_raise(
        self,
        vault_ref: str,
        *,
        profile_id: str,
        purpose: str,
    ) -> bytes:
        try:
            return await self.secret_store.retrieve_secret(vault_ref)
        except Exception as exc:
            logger.exception(
                "as2_secret_retrieval_failed",
                profile_id=profile_id,
                purpose=purpose,
                vault_ref=vault_ref,
            )
            raise OrchestrationError(
                f"Failed to retrieve AS2 {purpose} from secret store."
            ) from exc

    async def _retrieve_keys(
        self,
        local_profile: LocalAs2Profile,
        as2_connection: As2Connection,
    ) -> _ResolvedCryptoMaterial:
        active_local_priv_key = (
            await self._retrieve_secret_or_raise(
                local_profile.private_key_vault_ref,
                profile_id=local_profile.id,
                purpose="active_local_private_key",
            )
            if local_profile.private_key_vault_ref
            else None
        )
        prev_local_priv_key = (
            await self._retrieve_secret_or_raise(
                local_profile.prev_private_key_vault_ref,
                profile_id=local_profile.id,
                purpose="rollover_local_private_key",
            )
            if local_profile.prev_private_key_vault_ref
            else None
        )

        return _ResolvedCryptoMaterial(
            active_local_priv_key=active_local_priv_key,
            active_local_cert=(
                local_profile.public_cert_pem.encode("utf-8")
                if local_profile.public_cert_pem
                else None
            ),
            prev_local_priv_key=prev_local_priv_key,
            prev_local_cert=(
                local_profile.prev_public_cert_pem.encode("utf-8")
                if local_profile.prev_public_cert_pem
                else None
            ),
            active_remote_signing_cert=(
                as2_connection.remote_signing_cert_pem.encode("utf-8")
                if as2_connection.remote_signing_cert_pem
                else None
            ),
            prev_remote_signing_cert=(
                as2_connection.prev_remote_signing_cert_pem.encode("utf-8")
                if as2_connection.prev_remote_signing_cert_pem
                else None
            ),
        )

    @staticmethod
    def _detect_inner_signed(entity: bytes) -> bool:
        parsed_inner = email.message_from_bytes(entity, policy=policy.HTTP)
        return parsed_inner.get_content_type() in (
            "multipart/signed",
            "application/pkcs7-signature",
        )

    def _decrypt_stage(
        self,
        *,
        as2_msg: AS2Message,
        original_headers: Mapping[str, str],
        as2_connection: As2Connection,
        crypto_mat: _ResolvedCryptoMaterial,
    ) -> Result[tuple[bytes, bool], As2InboundError]:
        if as2_connection.require_encrypted_inbound and not as2_msg.is_encrypted:
            return Result.fail(
                As2InboundError.insufficient_security(
                    reason="encryption_required_by_connection_policy",
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )
        if not as2_msg.is_encrypted:
            return Result.ok((as2_msg.payload, as2_msg.is_signed))
        if not crypto_mat.active_local_priv_key:
            return Result.fail(
                As2InboundError.decryption_failed(
                    reason="local private key is missing",
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )
        decrypt_res = self._decrypt_with_rollover(
            current_entity=as2_msg.payload,
            original_headers=original_headers,
            active_local_priv_key=crypto_mat.active_local_priv_key,
            crypto_mat=crypto_mat,
            as2_msg=as2_msg,
            tenant_id=as2_connection.tenant_id,
            connection_id=as2_connection.id,
        )
        if decrypt_res.is_err:
            return Result.fail(decrypt_res.unwrap_err())
        decrypted = decrypt_res.unwrap()
        is_signed = as2_msg.is_signed or self._detect_inner_signed(decrypted)
        return Result.ok((decrypted, is_signed))

    def _unbox_payload(
        self,
        *,
        as2_msg: AS2Message,
        original_headers: Mapping[str, str],
        as2_connection: As2Connection,
        crypto_mat: _ResolvedCryptoMaterial,
    ) -> Result[tuple[bytes, str | None], As2InboundError]:
        decrypt_stage_res = self._decrypt_stage(
            as2_msg=as2_msg,
            original_headers=original_headers,
            as2_connection=as2_connection,
            crypto_mat=crypto_mat,
        )
        if decrypt_stage_res.is_err:
            return Result.fail(decrypt_stage_res.unwrap_err())
        current_entity, is_signed = decrypt_stage_res.unwrap()

        if as2_connection.require_signed_inbound and not is_signed:
            return Result.fail(
                As2InboundError.insufficient_security(
                    reason="signature_required_by_connection_policy",
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )

        if not is_signed:
            mic = calculate_mic(current_entity, "sha256")
            logger.info("as2_mic_calculated_unsigned", message_id=as2_msg.message_id, mic=mic)
            return Result.ok((current_entity, mic))

        if not crypto_mat.active_remote_signing_cert and not crypto_mat.prev_remote_signing_cert:
            return Result.fail(
                As2InboundError.authentication_failed(
                    reason="remote signing certificate is missing",
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )
        verify_entity = (
            self._reconstruct_smime_headers(original_headers) + current_entity
            if not as2_msg.is_encrypted
            else current_entity
        )
        verify_res = self._verify_with_rollover(
            verify_entity=verify_entity,
            crypto_mat=crypto_mat,
            as2_msg=as2_msg,
            tenant_id=as2_connection.tenant_id,
            connection_id=as2_connection.id,
        )
        if verify_res.is_err:
            return Result.fail(verify_res.unwrap_err())
        mic, raw_signed_content = verify_res.unwrap()
        return Result.ok((raw_signed_content, mic))

    def _decrypt_with_rollover(
        self,
        *,
        current_entity: bytes,
        original_headers: Mapping[str, str],
        active_local_priv_key: bytes,
        crypto_mat: _ResolvedCryptoMaterial,
        as2_msg: AS2Message,
        tenant_id: str,
        connection_id: str,
    ) -> Result[bytes, As2InboundError]:
        primary_res = self._decrypt_entity(
            current_entity,
            original_headers,
            active_local_priv_key,
            crypto_mat.active_local_cert,
            as2_msg,
        )
        if primary_res.is_ok:
            return primary_res

        if crypto_mat.prev_local_priv_key is not None:
            rollover_res = self._decrypt_entity(
                current_entity,
                original_headers,
                crypto_mat.prev_local_priv_key,
                crypto_mat.prev_local_cert,
                as2_msg,
            )
            if rollover_res.is_ok:
                logger.info(
                    "as2_inbound_decrypted_with_rollover_key",
                    tenant_id=tenant_id,
                    as2_connection_id=connection_id,
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
                return rollover_res

        return primary_res

    def _decrypt_entity(
        self,
        current_entity: bytes,
        original_headers: Mapping[str, str],
        priv_key: bytes,
        cert: bytes | None,
        as2_msg: AS2Message,
    ) -> Result[bytes, As2InboundError]:
        try:
            decrypted = self.crypto_service.decrypt(
                current_entity,
                private_key_pem=priv_key,
                public_cert_pem=cert or b"",
            )
            if decrypted:
                return Result.ok(decrypted)
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("as2_decrypt_initial_attempt_failed_trying_fallback", error=str(exc))

        smime_headers = self._reconstruct_smime_headers(original_headers)
        try:
            decrypted = self.crypto_service.decrypt(
                smime_headers + current_entity,
                private_key_pem=priv_key,
                public_cert_pem=cert or b"",
            )
            if decrypted:
                return Result.ok(decrypted)
            return Result.fail(
                As2InboundError.decryption_failed(
                    reason="decryption returned empty result",
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )
        except Exception as exc:
            logger.exception(
                "as2_decryption_failed_after_fallback",
                as2_from=as2_msg.as2_from,
                as2_to=as2_msg.as2_to,
                message_id=as2_msg.message_id,
            )
            return Result.fail(
                As2InboundError.decryption_failed(
                    reason=str(exc),
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )

    def _reconstruct_smime_headers(self, headers: Mapping[str, str]) -> bytes:
        lower_headers = {k.lower(): v for k, v in headers.items()}
        smime_headers = ""
        has_cte = False
        for header_name in ["content-type", "content-transfer-encoding", "content-disposition"]:
            if header_name in lower_headers:
                if header_name == "content-transfer-encoding":
                    has_cte = True
                smime_headers += f"{header_name.title()}: {lower_headers[header_name]}\r\n"
        if not has_cte:
            smime_headers += "Content-Transfer-Encoding: binary\r\n"
        smime_headers += "\r\n"
        return smime_headers.encode("latin-1")

    def _verify_with_rollover(
        self,
        *,
        verify_entity: bytes,
        crypto_mat: _ResolvedCryptoMaterial,
        as2_msg: AS2Message,
        tenant_id: str,
        connection_id: str,
    ) -> Result[tuple[str, bytes], As2InboundError]:
        primary_err: As2InboundError | None = None
        if crypto_mat.active_remote_signing_cert is not None:
            primary_res = self._verify_and_calculate_mic(
                verify_entity, crypto_mat.active_remote_signing_cert, as2_msg
            )
            if primary_res.is_ok:
                return primary_res
            primary_err = primary_res.unwrap_err()

        if crypto_mat.prev_remote_signing_cert is not None:
            rollover_res = self._verify_and_calculate_mic(
                verify_entity, crypto_mat.prev_remote_signing_cert, as2_msg
            )
            if rollover_res.is_ok:
                logger.info(
                    "as2_inbound_verified_with_rollover_cert",
                    tenant_id=tenant_id,
                    as2_connection_id=connection_id,
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
                return rollover_res

        if primary_err is not None:
            return Result.fail(primary_err)
        return Result.fail(
            As2InboundError.authentication_failed(
                reason="remote signing certificate verification failed",
                as2_from=as2_msg.as2_from,
                as2_to=as2_msg.as2_to,
                message_id=as2_msg.message_id,
            )
        )

    def _verify_and_calculate_mic(
        self, verify_entity: bytes, remote_cert: bytes, as2_msg: AS2Message
    ) -> Result[tuple[str, bytes], As2InboundError]:
        msg = email.message_from_bytes(verify_entity, policy=policy.HTTP)
        boundary = msg.get_boundary()

        if boundary:
            boundary_bytes = b"--" + boundary.encode("ascii")
            pattern = re.compile(b"(?:\r\n|\n)" + re.escape(boundary_bytes) + b"(?:\r\n|\n|--)")
            parts = pattern.split(verify_entity)
            if len(parts) >= 3:
                raw_signed_content = parts[1]
                mic = calculate_mic(raw_signed_content, "sha256")
            else:
                mic = calculate_mic(verify_entity, "sha256")
        else:
            mic = calculate_mic(verify_entity, "sha256")

        logger.info(
            "as2_mic_calculated_signed",
            message_id=as2_msg.message_id,
            mic=mic,
        )

        try:
            is_valid, verified_payload = self.crypto_service.verify_signature(
                verify_entity, public_cert_pem=remote_cert
            )
            if not is_valid:
                return Result.fail(
                    As2InboundError.authentication_failed(
                        reason="signature verification mathematically failed",
                        as2_from=as2_msg.as2_from,
                        as2_to=as2_msg.as2_to,
                        message_id=as2_msg.message_id,
                    )
                )
            return Result.ok((mic, verified_payload))
        except Exception as exc:
            logger.exception(
                "as2_signature_verification_failed",
                as2_from=as2_msg.as2_from,
                as2_to=as2_msg.as2_to,
                message_id=as2_msg.message_id,
            )
            return Result.fail(
                As2InboundError.authentication_failed(
                    reason=str(exc),
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )

    def _extract_pure_edi(self, final_payload_bytes: bytes) -> bytes:
        parsed_msg = email.message_from_bytes(final_payload_bytes, policy=policy.HTTP)
        if "content-type" in parsed_msg:
            decoded_payload = parsed_msg.get_payload(decode=True)
            if decoded_payload is not None and isinstance(decoded_payload, bytes):
                return decoded_payload
            return parsed_msg.as_bytes()
        return final_payload_bytes

    def _extract_isa_headers(
        self,
        pure_edi_bytes: bytes,
        *,
        as2_from: str,
        as2_to: str,
        message_id: str,
    ) -> Result[_ExtractedIsaMetadata, As2InboundError]:
        stripped_bytes = pure_edi_bytes.lstrip()
        if stripped_bytes.startswith((b"UNA", b"UNB")):
            edifact_env = parse_edifact_wire_envelope(stripped_bytes)
            if not edifact_env.sender_id or not edifact_env.receiver_id:
                return Result.fail(
                    As2InboundError.invalid_payload(
                        reason="Malformed EDIFACT UNB interchange header",
                        as2_from=as2_from,
                        as2_to=as2_to,
                        message_id=message_id,
                    )
                )
            return Result.ok(
                _ExtractedIsaMetadata(
                    isa_sender=edifact_env.sender_id,
                    isa_receiver=edifact_env.receiver_id,
                    transaction_type=edifact_env.transaction_type,
                    interchange_control_no=edifact_env.interchange_control_no,
                )
            )

        try:
            content = pure_edi_bytes.decode("ascii")
        except UnicodeDecodeError:
            return Result.fail(
                As2InboundError.invalid_payload(
                    reason="Payload contains non-ASCII bytes",
                    as2_from=as2_from,
                    as2_to=as2_to,
                    message_id=message_id,
                )
            )
        if len(content) < 106 or not content.startswith("ISA"):
            return Result.fail(
                As2InboundError.invalid_payload(
                    reason="Payload does not begin with a valid 106-character ISA segment",
                    as2_from=as2_from,
                    as2_to=as2_to,
                    message_id=message_id,
                )
            )

        x12_env = parse_x12_wire_envelope(content)
        if not x12_env.isa_sender_id or not x12_env.isa_receiver_id:
            return Result.fail(
                As2InboundError.invalid_payload(
                    reason="Malformed ISA segment",
                    as2_from=as2_from,
                    as2_to=as2_to,
                    message_id=message_id,
                )
            )

        first_raw_gs = x12_env.raw_groups[0] if x12_env.raw_groups else None
        return Result.ok(
            _ExtractedIsaMetadata(
                isa_sender=x12_env.isa_sender_id,
                isa_receiver=x12_env.isa_receiver_id,
                gs_functional_id=first_raw_gs.functional_id if first_raw_gs else None,
                gs_sender=first_raw_gs.sender_id if first_raw_gs else None,
                gs_receiver=first_raw_gs.receiver_id if first_raw_gs else None,
                transaction_type=(
                    x12_env.transaction_types[0] if x12_env.transaction_types else None
                ),
                interchange_control_no=x12_env.isa_control_number,
            )
        )

    async def _resolve_tenant_inbound_route(
        self,
        *,
        tenant_id: str,
        trading_partner_id: str,
        isa_sender: str,
        isa_receiver: str,
        gs_sender: str | None = None,
        gs_receiver: str | None = None,
        transaction_type: str | None,
        as2_msg: AS2Message,
    ) -> Result[InboundRouteResolution, As2InboundError]:
        async with self.dp_factory.get_data_plane_uow(tenant_id, EDI_CONFIG_APP_ID) as dp_uow:
            resolution = await dp_uow.inbound_routes.resolve_for_inbound(
                tenant_id,
                trading_partner_id=trading_partner_id,
                isa_sender_id=isa_sender,
                isa_receiver_id=isa_receiver,
                gs_sender_id=gs_sender,
                gs_receiver_id=gs_receiver,
                transaction_type=transaction_type,
            )

        if resolution.status == InboundRouteResolutionStatus.AMBIGUOUS:
            return Result.fail(
                As2InboundError.ambiguous_route(
                    tenant_id=tenant_id,
                    isa_sender=isa_sender,
                    isa_receiver=isa_receiver,
                    matched_route_ids=resolution.matched_route_ids,
                    as2_from=as2_msg.as2_from,
                    as2_to=as2_msg.as2_to,
                    message_id=as2_msg.message_id,
                )
            )
        if resolution.status == InboundRouteResolutionStatus.DEFERRED_TO_CONTENT_RULE:
            logger.info(
                "as2_inbound_route_deferred_to_content_rule",
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                isa_sender=isa_sender,
                isa_receiver=isa_receiver,
                gs_sender=gs_sender,
                gs_receiver=gs_receiver,
                candidate_route_ids=list(resolution.matched_route_ids),
                message_id=as2_msg.message_id,
            )
        return Result.ok(resolution)

    def _resolve_inbound_processing_error(
        self,
        *,
        isa_meta: _ExtractedIsaMetadata,
        resolution: InboundRouteResolution,
        as2_msg: AS2Message,
    ) -> EdiError | None:
        if isa_meta.transaction_type is None:
            return InvalidPayloadEdiError.with_message(
                "Empty X12 interchange: no transaction sets (ST) or functional groups found to process.",
                details={
                    "isa_sender": isa_meta.isa_sender,
                    "isa_receiver": isa_meta.isa_receiver,
                    "as2_from": as2_msg.as2_from,
                    "as2_to": as2_msg.as2_to,
                    "message_id": as2_msg.message_id,
                },
            )
        if is_functional_acknowledgment(
            isa_meta.transaction_type, gs_functional_id=isa_meta.gs_functional_id
        ) and resolution.status in (
            InboundRouteResolutionStatus.NOT_FOUND,
            InboundRouteResolutionStatus.INACTIVE,
        ):
            # Functional ACKs (997/999/CONTRL) are accepted, stored, and reconciled even
            # without an inbound delivery route; optional delivery happens downstream only
            # if an explicit active InboundRoute exists.
            return None

        if resolution.status == InboundRouteResolutionStatus.INACTIVE:
            return RouteNotActiveEdiError.for_isa_pair(
                isa_sender=isa_meta.isa_sender,
                isa_receiver=isa_meta.isa_receiver,
                inactive_route_ids=resolution.inactive_route_ids,
                inactive_route_names=resolution.inactive_route_names,
                as2_from=as2_msg.as2_from,
                as2_to=as2_msg.as2_to,
                message_id=as2_msg.message_id,
            )
        if resolution.status == InboundRouteResolutionStatus.NOT_FOUND:
            return RouteNotFoundEdiError.for_isa_pair(
                isa_sender=isa_meta.isa_sender,
                isa_receiver=isa_meta.isa_receiver,
                as2_from=as2_msg.as2_from,
                as2_to=as2_msg.as2_to,
                message_id=as2_msg.message_id,
            )
        return None

    async def _save_inbound_message(
        self,
        *,
        tenant_id: str,
        isa_meta: _ExtractedIsaMetadata,
        as2_connection: As2Connection,
        as2_msg: AS2Message,
        pure_edi_bytes: bytes,
        routing_error: EdiError | None = None,
        mdn_response: str | None = None,
    ) -> str:
        logger.info(
            "as2_transaction_saving",
            isa_sender=isa_meta.isa_sender,
            isa_receiver=isa_meta.isa_receiver,
            transaction_type=isa_meta.transaction_type,
            tenant_id=tenant_id,
            trading_partner_id=as2_connection.trading_partner_id,
            as2_connection_id=as2_connection.id,
            routing_error_code=routing_error.code.value if routing_error else None,
            message_id=as2_msg.message_id,
        )

        format_standard: str | None = None
        stripped_wire = pure_edi_bytes.lstrip()
        if stripped_wire.startswith(b"ISA"):
            format_standard = EdiStandard.X12.value.upper()
        elif stripped_wire.startswith((b"UNA", b"UNB")):
            format_standard = EdiStandard.EDIFACT.value.upper()

        file_name = None
        content_disposition = as2_msg.headers.get("content-disposition")
        if content_disposition:
            match = re.search(r'filename="([^"]+)"', content_disposition, re.IGNORECASE)
            file_name = match.group(1) if match else content_disposition

        content_type = as2_msg.headers.get("content-type")
        msg_headers_json = json.dumps(as2_msg.headers)

        trace_id = generate_id(SystemIdPrefix.TRACE)
        async with self.dp_factory.get_data_plane_uow(tenant_id, EDI_CONFIG_APP_ID) as dp_uow:
            edi_message_id = generate_id(DomainIdPrefix.EDI_MESSAGE)
            edi_message_aggregate = EdiMessage(
                id=edi_message_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                original_trace_id=trace_id,
                direction=Direction(EdiDirection.INBOUND.value),
                connection_type=EdiConnectionType.AS2.value,
                sender_id=isa_meta.isa_sender,
                receiver_id=isa_meta.isa_receiver,
                gs_sender_id=isa_meta.gs_sender,
                gs_receiver_id=isa_meta.gs_receiver,
                transaction_type=isa_meta.transaction_type,
                interchange_control_no=isa_meta.interchange_control_no,
                file_size_bytes=len(pure_edi_bytes),
                as2_sender_id=as2_msg.as2_from,
                as2_receiver_id=as2_msg.as2_to,
                message_id=as2_msg.message_id,
                mdn_mode=as2_connection.mdn_mode,
                mdn_response=mdn_response,
                file_name=file_name,
                content_type=content_type,
                signature_algorithm=as2_connection.signature_algorithm,
                encryption_algorithm=as2_connection.encryption_algorithm,
                status_message=None,
                state=_INITIAL_MESSAGE_STATE,
                msg_headers=msg_headers_json,
                format_standard=format_standard,
                trading_partner_id=as2_connection.trading_partner_id,
                as2_connection_id=as2_connection.id,
                edi_data=pure_edi_bytes.decode("utf-8", errors="ignore"),
                status=RecordStatus(MessageStatus.RECEIVED.value),
            )

            if routing_error is None:
                edi_message_aggregate.record_received(
                    as2_sender=as2_msg.as2_from,
                    as2_receiver=as2_msg.as2_to,
                )
                edi_message_aggregate.request_transformation(
                    edi_message_id=edi_message_id,
                    sender_id=isa_meta.isa_sender,
                    receiver_id=isa_meta.isa_receiver,
                    idempotency_key=edi_message_id,
                )
            else:
                edi_message_aggregate.fail_ingestion(routing_error)
                edi_message_aggregate.record_received(
                    as2_sender=as2_msg.as2_from,
                    as2_receiver=as2_msg.as2_to,
                    error_code=routing_error.code.value,
                    reason=routing_error.message,
                )

            await dp_uow.edi_messages.save(edi_message_aggregate)
            await dp_uow.commit()

            return edi_message_id
