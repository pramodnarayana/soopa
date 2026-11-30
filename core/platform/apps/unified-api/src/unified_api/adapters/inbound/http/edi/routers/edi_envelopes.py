"""Tenant-scoped HTTP router for multi-standard EDI Envelopes (ANSI X12 & EDIFACT)."""

from __future__ import annotations

from edi.application.use_cases.edi_envelopes.create_edi_envelope_use_case import (
    CreateEdiEnvelopeCmd,
    CreateEdiEnvelopeUseCase,
)
from edi.application.use_cases.edi_envelopes.delete_edi_envelope_use_case import (
    DeleteEdiEnvelopeUseCase,
)
from edi.application.use_cases.edi_envelopes.list_edi_envelopes_use_case import (
    ListEdiEnvelopesUseCase,
)
from edi.application.use_cases.edi_envelopes.update_edi_envelope_use_case import (
    UpdateEdiEnvelopeCmd,
    UpdateEdiEnvelopeUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, Query, status
from identity.domain.authorization import Capability
from seedwork.domain.types import UNSET

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.edi.dtos.edi_envelopes import (
    CreateEdiEnvelopeRequest,
    EdiEnvelopeResponse,
    UpdateEdiEnvelopeRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/envelopes",
    tags=["EDI Envelopes"],
)

_REQUIRE_ROUTES_READ = Depends(
    RequireCapability(Capability.EDI_ROUTES_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_ROUTES_WRITE = Depends(
    RequireCapability(Capability.EDI_ROUTES_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


def _to_response(domain: EdiEnvelope) -> EdiEnvelopeResponse:
    return EdiEnvelopeResponse(
        id=domain.id,
        trading_partner_id=domain.trading_partner_id,
        name=domain.name,
        standard=domain.standard.value,
        version=domain.version,
        usage_indicator=domain.usage_indicator.value,
        interchange_sender_qualifier=domain.interchange_sender_qualifier,
        interchange_sender_id=domain.interchange_sender_id,
        interchange_receiver_qualifier=domain.interchange_receiver_qualifier,
        interchange_receiver_id=domain.interchange_receiver_id,
        gs_sender_id=domain.gs_sender_id,
        gs_receiver_id=domain.gs_receiver_id,
        syntax_identifier=domain.syntax_identifier,
        segment_terminator=domain.segment_terminator,
        element_separator=domain.element_separator,
        subelement_separator=domain.subelement_separator,
        created_at=domain.created_at,
        updated_at=domain.updated_at,
    )


@router.get(
    "",
    response_model=list[EdiEnvelopeResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_ROUTES_READ],
)
async def list_edi_envelopes(
    trading_partner_id: str | None = Query(None, description="Optional Trading Partner ID filter"),
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> list[EdiEnvelopeResponse]:
    """List EDI Envelopes for the current Tenant (optionally filtered by Trading Partner)."""
    async with uow:
        use_case = ListEdiEnvelopesUseCase(uow=uow)
        envelopes = await use_case.execute(tenant_id, trading_partner_id=trading_partner_id)
        return [_to_response(env) for env in envelopes]


@router.post(
    "",
    response_model=EdiEnvelopeResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def create_edi_envelope(
    request: CreateEdiEnvelopeRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> EdiEnvelopeResponse:
    """Create a new multi-standard EDI Envelope (ANSI X12 or EDIFACT)."""
    async with uow:
        use_case = CreateEdiEnvelopeUseCase(uow=uow)
        cmd = CreateEdiEnvelopeCmd(
            trading_partner_id=request.trading_partner_id,
            name=request.name,
            standard=request.standard,
            version=request.version,
            usage_indicator=request.usage_indicator,
            interchange_sender_qualifier=request.interchange_sender_qualifier,
            interchange_sender_id=request.interchange_sender_id,
            interchange_receiver_qualifier=request.interchange_receiver_qualifier,
            interchange_receiver_id=request.interchange_receiver_id,
            gs_sender_id=request.gs_sender_id,
            gs_receiver_id=request.gs_receiver_id,
            syntax_identifier=request.syntax_identifier,
            segment_terminator=request.segment_terminator,
            element_separator=request.element_separator,
            subelement_separator=request.subelement_separator,
        )
        create_res = await use_case.execute(tenant_id, cmd, idempotency_key=idempotency_key)
        if create_res.is_err:
            raise_http_for_edi_error(create_res.unwrap_err())
        aggregate = create_res.unwrap()
        await uow.commit()
        return _to_response(aggregate)


@router.patch(
    "/{envelope_id}",
    response_model=EdiEnvelopeResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def update_edi_envelope(
    envelope_id: str,
    request: UpdateEdiEnvelopeRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> EdiEnvelopeResponse:
    """Update an existing EDI Envelope."""
    async with uow:
        use_case = UpdateEdiEnvelopeUseCase(uow=uow)
        dump = request.model_dump(exclude_unset=True)
        cmd = UpdateEdiEnvelopeCmd(
            name=dump.get("name", UNSET),
            standard=dump.get("standard", UNSET),
            version=dump.get("version", UNSET),
            usage_indicator=dump.get("usage_indicator", UNSET),
            interchange_sender_qualifier=dump.get("interchange_sender_qualifier", UNSET),
            interchange_sender_id=dump.get("interchange_sender_id", UNSET),
            interchange_receiver_qualifier=dump.get("interchange_receiver_qualifier", UNSET),
            interchange_receiver_id=dump.get("interchange_receiver_id", UNSET),
            gs_sender_id=dump.get("gs_sender_id", UNSET),
            gs_receiver_id=dump.get("gs_receiver_id", UNSET),
            syntax_identifier=dump.get("syntax_identifier", UNSET),
            segment_terminator=dump.get("segment_terminator", UNSET),
            element_separator=dump.get("element_separator", UNSET),
            subelement_separator=dump.get("subelement_separator", UNSET),
        )
        upd_res = await use_case.execute(
            tenant_id, envelope_id, cmd, idempotency_key=idempotency_key
        )
        if upd_res.is_err:
            raise_http_for_edi_error(upd_res.unwrap_err())
        aggregate = upd_res.unwrap()
        await uow.commit()
        return _to_response(aggregate)


@router.delete(
    "/{envelope_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def delete_edi_envelope(
    envelope_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> None:
    """Soft-delete an unused EDI Envelope."""
    async with uow:
        use_case = DeleteEdiEnvelopeUseCase(uow=uow)
        del_res = await use_case.execute(tenant_id, envelope_id, idempotency_key=idempotency_key)
        if del_res.is_err:
            raise_http_for_edi_error(del_res.unwrap_err())
        await uow.commit()
