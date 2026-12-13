"""Tenant-agnostic HTTP boundary router for interactive EDI Tool validation & conversion."""

from __future__ import annotations

from edi.application.use_cases.edi_tools.transform_edi_tool_payload_use_case import (
    TransformEdiToolCommand,
    TransformEdiToolPayloadUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.ports.outbound.edi_ast_codec_port import EdiAstCodecPort
from fastapi import APIRouter, Depends
from identity.domain.authorization import Capability

from unified_api.adapters.inbound.http.dependencies.edi.services import get_edi_ast_codec
from unified_api.adapters.inbound.http.edi.dtos.edi_tools import (
    TransformRequest,
    TransformResponse,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(prefix="/edi-tools", tags=["EDI Tools"])

_REQUIRE_TRANSACTIONS_READ = Depends(
    RequireCapability(Capability.EDI_TRANSACTIONS_READ, app_slug=EDI_CONFIG_APP_ID)
)


@router.post(
    "/transform",
    response_model=TransformResponse,
    dependencies=[_REQUIRE_TRANSACTIONS_READ],
)
async def transform_payload(
    request: TransformRequest,
    codec: EdiAstCodecPort = Depends(get_edi_ast_codec),
) -> TransformResponse:
    use_case = TransformEdiToolPayloadUseCase(codec=codec)
    res = await use_case.execute(
        TransformEdiToolCommand(
            action=request.action,
            payload=request.payload,
            standard=request.standard,
            version=request.version,
            transaction_type=request.transaction_type,
        )
    )
    if res.is_err:
        raise_http_for_edi_error(res.unwrap_err())
    out = res.unwrap()
    return TransformResponse(
        result=out.result,
        valid=out.valid,
        error=out.error,
        detected_standard=out.detected_standard,
        detected_version=out.detected_version,
        detected_transaction_type=out.detected_transaction_type,
        api_payload=out.api_payload,
        business_json=out.business_json,
        business_api_payload=out.business_api_payload,
        normalized_edi_json=out.normalized_edi_json,
    )
