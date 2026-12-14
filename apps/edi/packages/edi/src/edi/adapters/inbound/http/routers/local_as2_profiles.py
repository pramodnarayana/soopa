"""Tenant-scoped HTTP router for Self-Service Local AS2 Profiles."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from identity.adapters.inbound.http.guards import RequireCapability
from identity.domain.authorization import Capability
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.types import UNSET

from edi.adapters.inbound.http.dependencies.auth import get_current_tenant_id
from edi.adapters.inbound.http.dependencies.database import get_control_plane_uow
from edi.adapters.inbound.http.dependencies.headers import get_idempotency_key
from edi.adapters.inbound.http.dependencies.services import (
    get_certificate_generator,
    get_certificate_inspector,
    get_edi_settings,
    get_secret_store,
    get_tenant_slug_resolver,
)
from edi.adapters.inbound.http.dtos.local_as2_profiles import (
    CreateLocalAs2ProfileRequest,
    LocalAs2CertificateExportPayload,
    LocalAs2ProfileExportResponse,
    LocalAs2ProfileResponse,
    RotateLocalAs2ProfileCertRequest,
    UpdateLocalAs2ProfileRequest,
)
from edi.adapters.inbound.http.error_mapper import raise_http_for_edi_error
from edi.adapters.inbound.http.presenters import (
    safe_cert_filename,
    to_capabilities_payload,
    to_local_as2_profile_response,
)
from edi.application.use_cases.local_as2_profiles.clear_local_as2_profile_rollover_certificate_use_case import (
    ClearLocalAs2ProfileRolloverCertificateUseCase,
)
from edi.application.use_cases.local_as2_profiles.create_local_as2_profile_use_case import (
    CreateLocalAs2ProfileCmd,
    CreateLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.delete_local_as2_profile_use_case import (
    DeleteLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.export_local_as2_profile_use_case import (
    ExportLocalAs2ProfileQuery,
    ExportLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.initialize_local_as2_stations_use_case import (
    InitializeLocalAs2StationsCmd,
    InitializeLocalAs2StationsUseCase,
)
from edi.application.use_cases.local_as2_profiles.rotate_local_as2_profile_certificate_use_case import (
    RotateLocalAs2ProfileCertCmd,
    RotateLocalAs2ProfileCertificateUseCase,
)
from edi.application.use_cases.local_as2_profiles.update_local_as2_profile_use_case import (
    UpdateLocalAs2ProfileCmd,
    UpdateLocalAs2ProfileUseCase,
)
from edi.config.models import EdiApiSettings
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/as2/profiles",
    tags=["Local AS2 Profiles"],
)

_REQUIRE_AS2_READ = Depends(RequireCapability(Capability.EDI_AS2_READ, app_slug=EDI_CONFIG_APP_ID))
_REQUIRE_AS2_WRITE = Depends(
    RequireCapability(Capability.EDI_AS2_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


async def _resolve_slug(tenant_id: str, resolver: TenantSlugResolverPort) -> str:
    slug = await resolver.get_slug_by_tenant_id(tenant_id)
    if not slug:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Tenant slug is not configured for tenant '{tenant_id}'; cannot derive AS2 URLs.",
        )
    return slug


@router.get("", response_model=list[LocalAs2ProfileResponse], dependencies=[_REQUIRE_AS2_READ])
async def list_local_as2_profiles(
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> list[LocalAs2ProfileResponse]:
    """Pure read-only listing of the tenant's Local AS2 Profiles."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    async with uow:
        profiles = await uow.local_as2_profiles.list_profiles(tenant_id)
    return [
        to_local_as2_profile_response(
            p,
            tenant_slug=slug,
            as2_base_domain=settings.as2_base_domain,
            local_http_port=settings.as2_local_http_port,
            cert_inspector=cert_inspector,
        )
        for p in profiles
    ]


@router.post(
    "/initialize",
    response_model=list[LocalAs2ProfileResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def initialize_local_as2_stations(
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_gen: CertificateGeneratorPort = Depends(get_certificate_generator),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    secret_store: SecretStorePort = Depends(get_secret_store),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> list[LocalAs2ProfileResponse]:
    """Atomically and idempotently initializes Production and Test Local AS2 stations."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    async with uow:
        use_case = InitializeLocalAs2StationsUseCase(
            uow=uow,
            certificate_generator=cert_gen,
            certificate_inspector=cert_inspector,
            secret_store=secret_store,
            tenant_slug_resolver=slug_resolver,
        )
        res = await use_case.execute(
            InitializeLocalAs2StationsCmd(
                tenant_id=tenant_id,
                tenant_slug=slug,
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        prod_profile, test_profile = res.unwrap()
        await uow.commit()
    return [
        to_local_as2_profile_response(
            profile,
            tenant_slug=slug,
            as2_base_domain=settings.as2_base_domain,
            local_http_port=settings.as2_local_http_port,
            cert_inspector=cert_inspector,
        )
        for profile in (prod_profile, test_profile)
    ]


@router.post(
    "",
    response_model=LocalAs2ProfileResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def create_local_as2_profile(
    request: CreateLocalAs2ProfileRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_gen: CertificateGeneratorPort = Depends(get_certificate_generator),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    secret_store: SecretStorePort = Depends(get_secret_store),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> LocalAs2ProfileResponse:
    """Creates an additional Local AS2 Profile (e.g., TEST station or custom AS2 ID)."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    async with uow:
        use_case = CreateLocalAs2ProfileUseCase(
            uow=uow,
            certificate_generator=cert_gen,
            certificate_inspector=cert_inspector,
            secret_store=secret_store,
            tenant_slug_resolver=slug_resolver,
        )
        res = await use_case.execute(
            tenant_id,
            CreateLocalAs2ProfileCmd(
                name=request.name,
                environment=PartnerEnvironment(request.environment),
                as2_id=request.as2_id,
                is_default=request.is_default,
                public_cert_pem=request.public_cert_pem,
                private_key_pem=request.private_key_pem,
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        profile = res.unwrap()
        await uow.commit()
    return to_local_as2_profile_response(
        profile,
        tenant_slug=slug,
        as2_base_domain=settings.as2_base_domain,
        local_http_port=settings.as2_local_http_port,
        cert_inspector=cert_inspector,
    )


@router.patch(
    "/{profile_id}", response_model=LocalAs2ProfileResponse, dependencies=[_REQUIRE_AS2_WRITE]
)
async def update_local_as2_profile(
    profile_id: str,
    request: UpdateLocalAs2ProfileRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> LocalAs2ProfileResponse:
    """Updates editable metadata (such as human-readable AS2 ID) on a Local AS2 Profile."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    dump = request.model_dump(exclude_unset=True)
    async with uow:
        use_case = UpdateLocalAs2ProfileUseCase(uow=uow)
        res = await use_case.execute(
            tenant_id,
            profile_id,
            UpdateLocalAs2ProfileCmd(
                name=dump.get("name", UNSET),
                as2_id=dump.get("as2_id", UNSET),
                is_default=dump.get("is_default", UNSET),
                active=dump.get("active", UNSET),
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        profile = res.unwrap()
        await uow.commit()
    return to_local_as2_profile_response(
        profile,
        tenant_slug=slug,
        as2_base_domain=settings.as2_base_domain,
        local_http_port=settings.as2_local_http_port,
        cert_inspector=cert_inspector,
    )


@router.post(
    "/{profile_id}/rotate-certificate",
    response_model=LocalAs2ProfileResponse,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def rotate_local_as2_profile_certificate(
    profile_id: str,
    request: RotateLocalAs2ProfileCertRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_gen: CertificateGeneratorPort = Depends(get_certificate_generator),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    secret_store: SecretStorePort = Depends(get_secret_store),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> LocalAs2ProfileResponse:
    """Zero-downtime certificate rotation shifting the previous keypair into rollover slots."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    async with uow:
        use_case = RotateLocalAs2ProfileCertificateUseCase(
            uow=uow,
            certificate_generator=cert_gen,
            certificate_inspector=cert_inspector,
            secret_store=secret_store,
        )
        res = await use_case.execute(
            tenant_id,
            profile_id,
            RotateLocalAs2ProfileCertCmd(
                action=request.action,
                public_cert_pem=request.public_cert_pem,
                private_key_pem=request.private_key_pem,
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        profile = res.unwrap()
        await uow.commit()
    return to_local_as2_profile_response(
        profile,
        tenant_slug=slug,
        as2_base_domain=settings.as2_base_domain,
        local_http_port=settings.as2_local_http_port,
        cert_inspector=cert_inspector,
    )


@router.delete(
    "/{profile_id}/rollover-certificate",
    response_model=LocalAs2ProfileResponse,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def clear_local_as2_profile_rollover_certificate(
    profile_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
    secret_store: SecretStorePort = Depends(get_secret_store),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> LocalAs2ProfileResponse:
    """Retires the rollover certificate once all partners have switched to the active cert."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    async with uow:
        use_case = ClearLocalAs2ProfileRolloverCertificateUseCase(
            uow=uow, secret_store=secret_store
        )
        res = await use_case.execute(tenant_id, profile_id, idempotency_key=idempotency_key)
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        profile = res.unwrap()
        await uow.commit()
    return to_local_as2_profile_response(
        profile,
        tenant_slug=slug,
        as2_base_domain=settings.as2_base_domain,
        local_http_port=settings.as2_local_http_port,
        cert_inspector=cert_inspector,
    )


@router.delete(
    "/{profile_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_REQUIRE_AS2_WRITE]
)
async def delete_local_as2_profile(
    profile_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    secret_store: SecretStorePort = Depends(get_secret_store),
) -> None:
    """Deletes a Local AS2 Profile when not referenced by any AS2 connections."""
    async with uow:
        use_case = DeleteLocalAs2ProfileUseCase(uow=uow, secret_store=secret_store)
        res = await use_case.execute(tenant_id, profile_id, idempotency_key=idempotency_key)
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        await uow.commit()


@router.get(
    "/{profile_id}/export",
    response_model=LocalAs2ProfileExportResponse,
    dependencies=[_REQUIRE_AS2_READ],
)
async def export_local_as2_profile(
    profile_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    slug_resolver: TenantSlugResolverPort = Depends(get_tenant_slug_resolver),
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> LocalAs2ProfileExportResponse:
    """Exports the partner-ready public AS2 Configuration Sheet (HTTPS + HTTP URLs + public cert)."""
    slug = await _resolve_slug(tenant_id, slug_resolver)
    async with uow:
        use_case = ExportLocalAs2ProfileUseCase(uow=uow, tenant_slug_resolver=slug_resolver)
        res = await use_case.execute(
            ExportLocalAs2ProfileQuery(
                tenant_id=tenant_id,
                profile_id=profile_id,
                as2_base_domain=settings.as2_base_domain,
                tenant_slug=slug,
                local_http_port=settings.as2_local_http_port,
            )
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        sheet = res.unwrap()

    return LocalAs2ProfileExportResponse(
        profile_id=sheet.profile_id,
        name=sheet.name,
        environment=sheet.environment.value,
        as2_id=sheet.as2_id,
        as2_url=sheet.as2_url,
        as2_http_url=sheet.as2_http_url,
        capabilities=to_capabilities_payload(sheet.capabilities),
        certificate=LocalAs2CertificateExportPayload(
            filename=safe_cert_filename(sheet.as2_id),
            pem=sheet.public_cert_pem,
            sha256_fingerprint=sheet.cert_fingerprint_sha256,
            serial_number=sheet.cert_serial_number,
            subject_cn=sheet.cert_subject_cn,
            not_before=sheet.cert_not_before,
            not_after=sheet.cert_not_after,
        ),
    )


@router.get("/{profile_id}/certificate.cer", dependencies=[_REQUIRE_AS2_READ])
async def download_local_as2_certificate(
    profile_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> Response:
    """Direct public X.509 certificate download (.cer) — never exposes private key material."""
    async with uow:
        profile = await uow.local_as2_profiles.get_by_id(tenant_id, profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Local AS2 profile not found."
        )
    filename = safe_cert_filename(profile.as2_id)
    return Response(
        content=profile.public_cert_pem.encode("utf-8"),
        media_type="application/x-x509-ca-cert",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
