"""Thin Task-Based Application Orchestrator for atomic 1-step AS2 Trading Partner onboarding."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.application.use_cases.as2_connections.create_as2_connection_use_case import (
    CreateAs2ConnectionCmd,
    CreateAs2ConnectionUseCase,
)
from edi.application.use_cases.inbound_routes.create_inbound_route_use_case import (
    CreateInboundRouteCmd,
    CreateInboundRouteUseCase,
)
from edi.application.use_cases.local_as2_profiles.provision_local_as2_profile_use_case import (
    ProvisionLocalAs2ProfileCmd,
    ProvisionLocalAs2ProfileUseCase,
)
from edi.application.use_cases.outbound_routes.create_outbound_route_use_case import (
    CreateOutboundRouteCmd,
    CreateOutboundRouteUseCase,
)
from edi.application.use_cases.trading_partners.create_trading_partner_use_case import (
    CreateTradingPartnerCmd,
    CreateTradingPartnerUseCase,
)
from edi.domain.exceptions import EdiError, LocalAs2ProfileNotFoundEdiError
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.enums import (
    EncryptionAlgorithm,
    MdnMode,
    MdnSigningAlgorithm,
    SignatureAlgorithm,
)
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.enums import EdiConnectionType, ProcessingMode
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class OnboardAs2TradingPartnerCmd:
    # Step 1 — 4 required fields
    partner_name: str
    remote_as2_id: str
    remote_url: str
    remote_signing_cert_pem: str | None = None

    # Optional Trading Partner metadata
    contact_name: str | None = None
    contact_email: str | None = None
    functional_ack_mode: str | None = None

    # Optional AS2 Connection overrides (enterprise defaults apply automatically)
    connection_name: str | None = None
    local_profile_id: str | None = None
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    remote_encryption_cert_pem: str | None = None
    encryption_algorithm: str = EncryptionAlgorithm.AES256.value
    signature_algorithm: str = SignatureAlgorithm.SHA256.value
    mdn_mode: str = MdnMode.SYNC.value
    mdn_signing_algorithm: str = MdnSigningAlgorithm.SHA256.value
    async_mdn_url: str | None = None
    compression_enabled: bool = False
    require_signed_inbound: bool = True
    require_encrypted_inbound: bool = True

    # Optional 1-click route creation
    inbound_webhook_id: str | None = None
    create_outbound_route: bool = True


@dataclass(frozen=True)
class OnboardAs2TradingPartnerResult:
    trading_partner: TradingPartner
    local_as2_profile: LocalAs2Profile
    as2_connection: As2Connection
    inbound_route: InboundRoute | None = None
    outbound_route: OutboundRoute | None = None


class OnboardAs2TradingPartnerUseCase:
    """Thin transactional orchestrator composing single-aggregate Use Cases inside one UoW.

    If a LocalAs2Profile private key is newly provisioned in Step 1 and any subsequent step fails
    or raises, the newly stored secret is compensated (deleted) so rollbacks never leak secrets.
    """

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        certificate_generator: CertificateGeneratorPort,
        certificate_inspector: CertificateInspectorPort,
        secret_store: SecretStorePort,
        tenant_slug_resolver: TenantSlugResolverPort | None = None,
    ) -> None:
        self._uow = uow
        self._secret_store = secret_store
        self._provision_local_profile = ProvisionLocalAs2ProfileUseCase(
            uow=uow,
            certificate_generator=certificate_generator,
            certificate_inspector=certificate_inspector,
            secret_store=secret_store,
            tenant_slug_resolver=tenant_slug_resolver,
        )
        self._create_trading_partner = CreateTradingPartnerUseCase(uow=uow)
        self._create_as2_connection = CreateAs2ConnectionUseCase(
            uow=uow,
            certificate_inspector=certificate_inspector,
        )
        self._create_inbound_route = CreateInboundRouteUseCase(uow=uow)
        self._create_outbound_route = CreateOutboundRouteUseCase(uow=uow)

    async def _resolve_or_provision_local_profile(
        self,
        tenant_id: str,
        cmd: OnboardAs2TradingPartnerCmd,
        *,
        tenant_slug: str | None,
        idempotency_key: str | None,
    ) -> Result[tuple[LocalAs2Profile, str | None], EdiError]:
        if cmd.local_profile_id:
            local_profile = await self._uow.local_as2_profiles.get_by_id(
                tenant_id, cmd.local_profile_id
            )
            if local_profile is None:
                return Result.fail(
                    LocalAs2ProfileNotFoundEdiError.for_id(cmd.local_profile_id, tenant_id)
                )
            return Result.ok((local_profile, None))

        prov_res = await self._provision_local_profile.execute_with_status(
            ProvisionLocalAs2ProfileCmd(
                tenant_id=tenant_id,
                environment=cmd.environment,
                tenant_slug=tenant_slug,
            ),
            idempotency_key=f"{idempotency_key}:local_profile" if idempotency_key else None,
        )
        if prov_res.is_err:
            return Result.fail(prov_res.unwrap_err())
        local_profile, newly_created = prov_res.unwrap()
        newly_created_secret_ref = local_profile.private_key_vault_ref if newly_created else None
        return Result.ok((local_profile, newly_created_secret_ref))

    async def _create_optional_routes(
        self,
        tenant_id: str,
        cmd: OnboardAs2TradingPartnerCmd,
        partner: TradingPartner,
        connection: As2Connection,
        *,
        idempotency_key: str | None,
    ) -> Result[tuple[InboundRoute | None, OutboundRoute | None], EdiError]:
        inbound_route: InboundRoute | None = None
        if cmd.inbound_webhook_id and cmd.inbound_webhook_id.strip():
            in_res = await self._create_inbound_route.create_inbound_route(
                tenant_id,
                CreateInboundRouteCmd(
                    name=f"{partner.name} Inbound",
                    trading_partner_id=partner.id,
                    isa_sender_id=None,
                    isa_receiver_id=None,
                    transaction_type=WILDCARD_TRANSACTION_TYPE,
                    webhook_id=cmd.inbound_webhook_id.strip(),
                    connection_type=EdiConnectionType.WEBHOOK,
                    processing_mode=ProcessingMode.TRANSFORM.value,
                    active=True,
                ),
                idempotency_key=f"{idempotency_key}:inbound_route" if idempotency_key else None,
            )
            if in_res.is_err:
                return Result.fail(in_res.unwrap_err())
            inbound_route = in_res.unwrap()

        outbound_route: OutboundRoute | None = None
        if cmd.create_outbound_route:
            out_res = await self._create_outbound_route.execute(
                tenant_id,
                CreateOutboundRouteCmd(
                    trading_partner_id=partner.id,
                    name=f"{partner.name} AS2 Outbound",
                    as2_connection_id=connection.id,
                    connection_type=EdiConnectionType.AS2,
                    active=True,
                ),
                idempotency_key=f"{idempotency_key}:outbound_route" if idempotency_key else None,
            )
            if out_res.is_err:
                return Result.fail(out_res.unwrap_err())
            outbound_route = out_res.unwrap()

        return Result.ok((inbound_route, outbound_route))

    async def execute(
        self,
        tenant_id: str,
        cmd: OnboardAs2TradingPartnerCmd,
        *,
        tenant_slug: str | None = None,
        idempotency_key: str | None = None,
    ) -> Result[OnboardAs2TradingPartnerResult, EdiError]:
        newly_created_secret_ref: str | None = None
        try:
            # 1. Resolve or provision the tenant's LocalAs2Profile
            profile_res = await self._resolve_or_provision_local_profile(
                tenant_id,
                cmd,
                tenant_slug=tenant_slug,
                idempotency_key=idempotency_key,
            )
            if profile_res.is_err:
                return Result.fail(profile_res.unwrap_err())
            local_profile, newly_created_secret_ref = profile_res.unwrap()

            # 2. Create TradingPartner via single-aggregate Use Case
            tp_res = await self._create_trading_partner.execute(
                tenant_id,
                CreateTradingPartnerCmd(
                    name=cmd.partner_name,
                    contact_name=cmd.contact_name,
                    contact_email=cmd.contact_email,
                    functional_ack_mode=cmd.functional_ack_mode,
                ),
                idempotency_key=f"{idempotency_key}:tp" if idempotency_key else None,
            )
            if tp_res.is_err:
                await self._compensate_secret(newly_created_secret_ref)
                return Result.fail(tp_res.unwrap_err())
            partner = tp_res.unwrap()

            # 3. Create As2Connection via single-aggregate Use Case
            conn_name = (
                cmd.connection_name.strip()
                if cmd.connection_name and cmd.connection_name.strip()
                else f"{partner.name} {cmd.environment.value} AS2"
            )
            conn_res = await self._create_as2_connection.execute(
                tenant_id,
                CreateAs2ConnectionCmd(
                    trading_partner_id=partner.id,
                    local_profile_id=local_profile.id,
                    name=conn_name,
                    environment=cmd.environment,
                    remote_as2_id=cmd.remote_as2_id,
                    remote_url=cmd.remote_url,
                    remote_signing_cert_pem=cmd.remote_signing_cert_pem,
                    remote_encryption_cert_pem=cmd.remote_encryption_cert_pem,
                    encryption_algorithm=cmd.encryption_algorithm,
                    signature_algorithm=cmd.signature_algorithm,
                    mdn_mode=cmd.mdn_mode,
                    mdn_signing_algorithm=cmd.mdn_signing_algorithm,
                    async_mdn_url=cmd.async_mdn_url,
                    compression_enabled=cmd.compression_enabled,
                    require_signed_inbound=cmd.require_signed_inbound,
                    require_encrypted_inbound=cmd.require_encrypted_inbound,
                    active=True,
                ),
                idempotency_key=f"{idempotency_key}:as2_conn" if idempotency_key else None,
            )
            if conn_res.is_err:
                await self._compensate_secret(newly_created_secret_ref)
                return Result.fail(conn_res.unwrap_err())
            connection = conn_res.unwrap()

            # 4 & 5. Optional InboundRoute & OutboundRoute via single-aggregate Use Cases
            routes_res = await self._create_optional_routes(
                tenant_id,
                cmd,
                partner,
                connection,
                idempotency_key=idempotency_key,
            )
            if routes_res.is_err:
                await self._compensate_secret(newly_created_secret_ref)
                return Result.fail(routes_res.unwrap_err())
            inbound_route, outbound_route = routes_res.unwrap()
        except Exception:
            await self._compensate_secret(newly_created_secret_ref)
            raise

        logger.info(
            "as2_trading_partner_onboarded",
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
            as2_connection_id=connection.id,
            local_profile_id=local_profile.id,
            created_inbound_route=inbound_route is not None,
            created_outbound_route=outbound_route is not None,
        )
        return Result.ok(
            OnboardAs2TradingPartnerResult(
                trading_partner=partner,
                local_as2_profile=local_profile,
                as2_connection=connection,
                inbound_route=inbound_route,
                outbound_route=outbound_route,
            )
        )

    async def _compensate_secret(self, vault_ref: str | None) -> None:
        if not vault_ref:
            return
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception("as2_onboard_orphan_secret_cleanup_failed", vault_ref=vault_ref)
