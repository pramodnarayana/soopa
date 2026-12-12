"""Tenant-scoped HTTP router for Protocol-Agnostic Trading Partners & Atomic AS2 Onboarding."""

from __future__ import annotations

from collections import defaultdict

from edi.application.use_cases.trading_partners.create_trading_partner_use_case import (
    CreateTradingPartnerCmd,
    CreateTradingPartnerUseCase,
)
from edi.application.use_cases.trading_partners.delete_trading_partner_use_case import (
    DeleteTradingPartnerUseCase,
)
from edi.application.use_cases.trading_partners.onboard_as2_trading_partner_use_case import (
    OnboardAs2TradingPartnerCmd,
    OnboardAs2TradingPartnerUseCase,
)
from edi.application.use_cases.trading_partners.update_trading_partner_use_case import (
    UpdateTradingPartnerCmd,
    UpdateTradingPartnerUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.enums import PartnerEnvironment, TradingPartnerStatus
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.partner.trading_partner import TradingPartner
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, HTTPException, Query, status
from identity.domain.authorization import Capability
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.types import UNSET, UnsetType

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.dependencies.edi.services import (
    get_certificate_generator,
    get_certificate_inspector,
    get_secret_store,
    get_tenant_slug_resolver,
)
from unified_api.adapters.inbound.http.edi.dtos.trading_partners import (
    CreateTradingPartnerRequest,
    OnboardAs2TradingPartnerRequest,
    OnboardAs2TradingPartnerResponse,
    TradingPartnerResponse,
    UpdateTradingPartnerRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.edi.presenters import (
    to_as2_connection_response,
    to_local_as2_profile_response,
    to_sftp_connection_response,
)
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability
from unified_api.settings import get_settings

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/trading-partners",
    tags=["Trading Partners"],
)

_REQUIRE_PARTNERS_READ = Depends(
    RequireCapability(Capability.EDI_PARTNERS_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_PARTNERS_WRITE = Depends(
    RequireCapability(Capability.EDI_PARTNERS_WRITE, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_AS2_WRITE = Depends(
    RequireCapability(Capability.EDI_AS2_WRITE, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_ROUTES_WRITE = Depends(
    RequireCapability(Capability.EDI_ROUTES_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


def _to_partner_response(
    partner: TradingPartner,
    *,
    as2_connections: list[As2Connection],
    sftp_connections: list[SftpConnection],
    cert_inspector: CertificateInspectorPort | None = None,
) -> TradingPartnerResponse:
    return TradingPartnerResponse(
        id=partner.id,
        tenant_id=partner.tenant_id,
        name=partner.name,
        status=partner.status.value,
        contact_name=partner.contact_name,
        contact_email=partner.contact_email,
        functional_ack_mode=partner.functional_ack_mode.value,
        as2_connections=[
            to_as2_connection_response(c, cert_inspector=cert_inspector) for c in as2_connections
        ],
        sftp_connections=[to_sftp_connection_response(c) for c in sftp_connections],
        created_at=partner.created_at,
        updated_at=partner.updated_at,
    )


@router.get("", response_model=list[TradingPartnerResponse], dependencies=[_REQUIRE_PARTNERS_READ])
async def list_trading_partners(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> list[TradingPartnerResponse]:
    """Unified Trading Partner directory with attached AS2 and SFTP transport connections."""
    async with uow:
        partners = await uow.trading_partners.list_partners(tenant_id, limit=limit, offset=offset)
        all_as2 = await uow.as2_connections.list_connections(tenant_id)
        all_sftp = await uow.sftp_connections.list_connections(tenant_id)

    as2_by_partner: dict[str, list[As2Connection]] = defaultdict(list)
    for conn in all_as2:
        as2_by_partner[conn.trading_partner_id].append(conn)

    sftp_by_partner: dict[str, list[SftpConnection]] = defaultdict(list)
    for sftp_conn in all_sftp:
        sftp_by_partner[sftp_conn.trading_partner_id].append(sftp_conn)

    return [
        _to_partner_response(
            p,
            as2_connections=as2_by_partner.get(p.id, []),
            sftp_connections=sftp_by_partner.get(p.id, []),
            cert_inspector=cert_inspector,
        )
        for p in partners
    ]


@router.get(
    "/{partner_id}", response_model=TradingPartnerResponse, dependencies=[_REQUIRE_PARTNERS_READ]
)
async def get_trading_partner(
    partner_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> TradingPartnerResponse:
    async with uow:
        partner = await uow.trading_partners.get_by_id(tenant_id, partner_id)
        if partner is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Trading partner not found."
            )
        as2_conns = list(
            await uow.as2_connections.list_connections(tenant_id, trading_partner_id=partner.id)
        )
        sftp_conns = list(
            await uow.sftp_connections.list_connections(tenant_id, trading_partner_id=partner.id)
        )
    return _to_partner_response(
        partner,
        as2_connections=as2_conns,
        sftp_connections=sftp_conns,
        cert_inspector=cert_inspector,
    )


@router.post(
    "",
    response_model=TradingPartnerResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def create_trading_partner(
    request: CreateTradingPartnerRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> TradingPartnerResponse:
    async with uow:
        use_case = CreateTradingPartnerUseCase(uow=uow)
        res = await use_case.execute(
            tenant_id,
            CreateTradingPartnerCmd(
                name=request.name,
                contact_name=request.contact_name,
                contact_email=request.contact_email,
                status=TradingPartnerStatus(request.status),
                functional_ack_mode=request.functional_ack_mode,
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        partner = res.unwrap()
        await uow.commit()
    return _to_partner_response(partner, as2_connections=[], sftp_connections=[])


@router.post(
    "/onboard-as2",
    response_model=OnboardAs2TradingPartnerResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_PARTNERS_WRITE, _REQUIRE_AS2_WRITE, _REQUIRE_ROUTES_WRITE],
)
async def onboard_as2_trading_partner(
    request: OnboardAs2TradingPartnerRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_gen: CertificateGeneratorPort = Depends(get_certificate_generator),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    secret_store: SecretStorePort = Depends(get_secret_store),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
) -> OnboardAs2TradingPartnerResponse:
    """Atomic 1-step AS2 Trading Partner onboarding inside a single database transaction."""
    settings = get_settings()
    slug = await slug_resolver.get_slug_by_tenant_id(tenant_id)
    if not slug:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Tenant slug is not configured for tenant '{tenant_id}'; cannot derive AS2 URLs.",
        )
    async with uow:
        use_case = OnboardAs2TradingPartnerUseCase(
            uow=uow,
            certificate_generator=cert_gen,
            certificate_inspector=cert_inspector,
            secret_store=secret_store,
            tenant_slug_resolver=slug_resolver,
        )
        res = await use_case.execute(
            tenant_id,
            OnboardAs2TradingPartnerCmd(
                partner_name=request.partner_name,
                remote_as2_id=request.remote_as2_id,
                remote_url=request.remote_url,
                remote_signing_cert_pem=request.remote_signing_cert_pem,
                contact_name=request.contact_name,
                contact_email=request.contact_email,
                functional_ack_mode=request.functional_ack_mode,
                connection_name=request.connection_name,
                local_profile_id=request.local_profile_id,
                environment=PartnerEnvironment(request.environment),
                remote_encryption_cert_pem=request.remote_encryption_cert_pem,
                encryption_algorithm=request.encryption_algorithm,
                signature_algorithm=request.signature_algorithm,
                mdn_mode=request.mdn_mode,
                mdn_signing_algorithm=request.mdn_signing_algorithm,
                async_mdn_url=request.async_mdn_url,
                compression_enabled=request.compression_enabled,
                require_signed_inbound=request.require_signed_inbound,
                require_encrypted_inbound=request.require_encrypted_inbound,
                inbound_webhook_id=request.inbound_webhook_id,
                create_outbound_route=request.create_outbound_route,
            ),
            tenant_slug=slug,
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        out = res.unwrap()
        await uow.commit()

    return OnboardAs2TradingPartnerResponse(
        trading_partner=_to_partner_response(
            out.trading_partner,
            as2_connections=[out.as2_connection],
            sftp_connections=[],
            cert_inspector=cert_inspector,
        ),
        local_as2_profile=to_local_as2_profile_response(
            out.local_as2_profile,
            tenant_slug=slug,
            as2_base_domain=settings.as2_base_domain,
            local_http_port=settings.as2_local_http_port,
            cert_inspector=cert_inspector,
        ),
        as2_connection=to_as2_connection_response(
            out.as2_connection, cert_inspector=cert_inspector
        ),
        inbound_route_id=out.inbound_route.id if out.inbound_route else None,
        outbound_route_id=out.outbound_route.id if out.outbound_route else None,
    )


@router.patch(
    "/{partner_id}", response_model=TradingPartnerResponse, dependencies=[_REQUIRE_PARTNERS_WRITE]
)
async def update_trading_partner(
    partner_id: str,
    request: UpdateTradingPartnerRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> TradingPartnerResponse:
    fields_set = request.model_fields_set
    status_val: TradingPartnerStatus | UnsetType = (
        TradingPartnerStatus(request.status)
        if "status" in fields_set and request.status is not None
        else UNSET
    )
    async with uow:
        use_case = UpdateTradingPartnerUseCase(uow=uow)
        res = await use_case.execute(
            tenant_id,
            partner_id,
            UpdateTradingPartnerCmd(
                name=request.name if "name" in fields_set else UNSET,
                status=status_val,
                contact_name=request.contact_name if "contact_name" in fields_set else UNSET,
                contact_email=request.contact_email if "contact_email" in fields_set else UNSET,
                functional_ack_mode=(
                    request.functional_ack_mode if "functional_ack_mode" in fields_set else UNSET
                ),
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        partner = res.unwrap()
        as2_conns = list(
            await uow.as2_connections.list_connections(tenant_id, trading_partner_id=partner.id)
        )
        sftp_conns = list(
            await uow.sftp_connections.list_connections(tenant_id, trading_partner_id=partner.id)
        )
        await uow.commit()
    return _to_partner_response(
        partner,
        as2_connections=as2_conns,
        sftp_connections=sftp_conns,
        cert_inspector=cert_inspector,
    )


@router.delete(
    "/{partner_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_REQUIRE_PARTNERS_WRITE]
)
async def delete_trading_partner(
    partner_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> None:
    async with uow:
        use_case = DeleteTradingPartnerUseCase(uow=uow)
        res = await use_case.execute(tenant_id, partner_id, idempotency_key=idempotency_key)
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        await uow.commit()
