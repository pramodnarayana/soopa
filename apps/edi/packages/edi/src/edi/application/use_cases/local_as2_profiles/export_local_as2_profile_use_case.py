"""Use Case for exporting a tenant's public-only AS2 Configuration Sheet."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    LocalAs2ProfileNotFoundEdiError,
)
from edi.domain.partner.as2.local_profile import (
    DEFAULT_LOCAL_AS2_HTTP_PORT,
    As2CapabilitySpec,
    build_local_as2_endpoint_urls,
    get_local_as2_capabilities,
)
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort


@dataclass(frozen=True)
class ExportLocalAs2ProfileQuery:
    tenant_id: str
    profile_id: str
    as2_base_domain: str
    tenant_slug: str | None = None
    local_http_port: int | None = DEFAULT_LOCAL_AS2_HTTP_PORT


@dataclass(frozen=True)
class LocalAs2ExportSheetDTO:
    """Strictly public-only AS2 partner exchange sheet — NEVER contains private key material."""

    profile_id: str
    name: str
    environment: PartnerEnvironment
    as2_id: str
    as2_url: str
    as2_http_url: str
    public_cert_pem: str
    cert_fingerprint_sha256: str | None
    cert_serial_number: str | None
    cert_subject_cn: str | None
    cert_not_before: datetime | None
    cert_not_after: datetime | None
    capabilities: As2CapabilitySpec


class ExportLocalAs2ProfileUseCase:
    """Assembles a partner-ready AS2 configuration sheet with HTTPS & HTTP URLs and public cert."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        tenant_slug_resolver: TenantSlugResolverPort | None = None,
    ) -> None:
        self._uow = uow
        self._tenant_slug_resolver = tenant_slug_resolver

    async def execute(
        self, query: ExportLocalAs2ProfileQuery
    ) -> Result[LocalAs2ExportSheetDTO, EdiError]:
        profile = await self._uow.local_as2_profiles.get_by_id(query.tenant_id, query.profile_id)
        if profile is None:
            return Result.fail(
                LocalAs2ProfileNotFoundEdiError.for_id(query.profile_id, query.tenant_id)
            )

        slug = query.tenant_slug.strip() if query.tenant_slug else None
        if not slug and self._tenant_slug_resolver is not None:
            slug = await self._tenant_slug_resolver.get_slug_by_tenant_id(query.tenant_id)
        if not slug:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message=(
                        f"Cannot construct AS2 endpoint URLs: tenant slug not found for tenant "
                        f"'{query.tenant_id}'."
                    ),
                    details={"tenant_id": query.tenant_id},
                )
            )

        urls = build_local_as2_endpoint_urls(
            slug,
            query.as2_base_domain,
            environment=profile.environment,
            local_http_port=query.local_http_port,
        )
        capabilities = get_local_as2_capabilities()

        return Result.ok(
            LocalAs2ExportSheetDTO(
                profile_id=profile.id,
                name=profile.name,
                environment=profile.environment,
                as2_id=profile.as2_id,
                as2_url=urls.https_url,
                as2_http_url=urls.http_url,
                public_cert_pem=profile.public_cert_pem,
                cert_fingerprint_sha256=profile.cert_fingerprint_sha256,
                cert_serial_number=profile.cert_serial_number,
                cert_subject_cn=profile.cert_subject_cn,
                cert_not_before=profile.cert_not_before,
                cert_not_after=profile.cert_not_after,
                capabilities=capabilities,
            )
        )
