from typing import cast

from edi.application.use_cases.process_api_edi_json_use_case import (
    ProcessApiEdiJsonCommand,
    ProcessApiEdiJsonUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.transaction.enums import OutboundPayloadFormat
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, status
from identity.domain.authorization import Capability
from seedwork.domain.types import JsonValue

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_data_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.edi.dtos.edi_json import (
    OutboundMessageRequest,
    OutboundMessageResponse,
    OutboundMessageStatus,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(prefix="/api/v1/edi_json", tags=["EDI JSON"])

_REQUIRE_TRANSACTIONS_WRITE = Depends(
    RequireCapability(Capability.EDI_TRANSACTIONS_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


@router.post(
    "",
    response_model=OutboundMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[_REQUIRE_TRANSACTIONS_WRITE],
)
async def submit_outbound_message(
    request: OutboundMessageRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
    idempotency_key: str | None = Depends(get_idempotency_key),
) -> OutboundMessageResponse:
    """
    Submits a JSON payload to be translated and transmitted via AS2.

    Authentication: Single API Token via Bearer Authorization
      Authorization: Bearer <client_id>_<client_secret>
    """
    service = ProcessApiEdiJsonUseCase(uow=uow)

    res = await service.process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=tenant_id,
            account_id=request.account_id,
            payload=cast(JsonValue, request.payload),
            transaction_type=request.transaction_type,
            payload_format=(
                OutboundPayloadFormat(request.payload_format)
                if request.payload_format is not None
                else None
            ),
            idempotency_key=idempotency_key,
        )
    )
    if res.is_err:
        raise_http_for_edi_error(res.unwrap_err())

    return OutboundMessageResponse(trace_id=res.unwrap(), status=OutboundMessageStatus.ACCEPTED)
