"""Read-only AS2 capability & base domain settings endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from identity.adapters.inbound.http.guards import RequireCapability
from identity.domain.authorization import Capability
from pydantic import BaseModel

from edi.adapters.inbound.http.dependencies.services import get_edi_settings
from edi.config.models import EdiApiSettings
from edi.domain.enums import EDI_CONFIG_APP_ID

router = APIRouter(prefix="/api/v1/as2/settings", tags=["AS2 Settings"])

_REQUIRE_AS2_READ = Depends(RequireCapability(Capability.EDI_AS2_READ, app_slug=EDI_CONFIG_APP_ID))


class SupportedAlgorithm(BaseModel):
    value: str
    label: str


class As2CapabilitiesResponse(BaseModel):
    as2_base_domain: str
    supported_as2_encryption_algorithms: list[SupportedAlgorithm]
    supported_as2_signature_algorithms: list[SupportedAlgorithm]
    supported_mdn_modes: list[SupportedAlgorithm]


@router.get(
    "",
    response_model=As2CapabilitiesResponse,
    dependencies=[_REQUIRE_AS2_READ],
)
async def get_as2_settings(
    settings: EdiApiSettings = Depends(get_edi_settings),
) -> As2CapabilitiesResponse:
    return As2CapabilitiesResponse(
        as2_base_domain=settings.as2_base_domain,
        supported_as2_encryption_algorithms=[
            SupportedAlgorithm(value="AES256", label="AES-256-CBC (Recommended)"),
            SupportedAlgorithm(value="AES128", label="AES-128-CBC"),
            SupportedAlgorithm(value="3DES", label="3DES (Legacy)"),
        ],
        supported_as2_signature_algorithms=[
            SupportedAlgorithm(value="SHA256", label="SHA-256 (Recommended)"),
            SupportedAlgorithm(value="SHA1", label="SHA-1 (Legacy)"),
        ],
        supported_mdn_modes=[
            SupportedAlgorithm(value="SYNC", label="Synchronous Signed MDN (Recommended)"),
            SupportedAlgorithm(value="ASYNC", label="Asynchronous MDN"),
            SupportedAlgorithm(value="NONE", label="No MDN"),
        ],
    )
