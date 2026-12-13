"""Tenant-scoped HTTP router for EDI Inbound Routes."""

from __future__ import annotations

from edi.application.use_cases.inbound_routes.create_inbound_route_use_case import (
    CreateInboundRouteCmd,
    CreateInboundRouteUseCase,
)
from edi.application.use_cases.inbound_routes.delete_inbound_route_use_case import (
    DeleteInboundRouteUseCase,
)
from edi.application.use_cases.inbound_routes.list_inbound_routes_use_case import (
    InboundRouteReadModel,
    ListInboundRoutesUseCase,
)
from edi.application.use_cases.inbound_routes.update_inbound_route_use_case import (
    UpdateInboundRouteCmd,
    UpdateInboundRouteUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.content_match_rule import (
    ContentMatchRule,
    JsonPathRule,
    SegmentQualifierRule,
    normalize_rule_transaction_type,
)
from edi.domain.routing.enums import EdiDirection, ProcessingMode
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, status
from identity.domain.authorization import Capability
from seedwork.domain.types import UNSET
from seedwork.utils import trim

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.edi.dtos.common import (
    RouteResponse,
    RouteUpdateStatusResponse,
)
from unified_api.adapters.inbound.http.edi.dtos.inbound_routes import (
    ContentMatchRulePayload,
    CreateInboundRouteRequest,
    InboundRouteItem,
    JsonPathRulePayload,
    SegmentQualifierRulePayload,
    UpdateInboundRouteRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/inbound-routes",
    tags=["Inbound Routes"],
)

_REQUIRE_ROUTES_READ = Depends(
    RequireCapability(Capability.EDI_ROUTES_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_ROUTES_WRITE = Depends(
    RequireCapability(Capability.EDI_ROUTES_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


def _payload_to_rule(payload: ContentMatchRulePayload | None) -> ContentMatchRule | None:
    if payload is None:
        return None
    if isinstance(payload, SegmentQualifierRulePayload):
        qual_elem = trim(payload.qualifier_element)
        return SegmentQualifierRule(
            transaction_type=normalize_rule_transaction_type(payload.transaction_type),
            segment=payload.segment.strip().upper(),
            qualifier_element=qual_elem.upper() if qual_elem else None,
            qualifier_value=trim(payload.qualifier_value),
            value_element=payload.value_element.strip().upper(),
            equals=payload.equals.strip(),
        )
    return JsonPathRule(
        transaction_type=normalize_rule_transaction_type(payload.transaction_type),
        path=payload.path.strip(),
        equals=payload.equals.strip(),
    )


def _rule_to_payload(rule: ContentMatchRule | None) -> ContentMatchRulePayload | None:
    if rule is None:
        return None
    if isinstance(rule, SegmentQualifierRule):
        return SegmentQualifierRulePayload(
            transaction_type=rule.transaction_type,
            segment=rule.segment,
            qualifier_element=rule.qualifier_element,
            qualifier_value=rule.qualifier_value,
            value_element=rule.value_element,
            equals=rule.equals,
        )
    return JsonPathRulePayload(
        transaction_type=rule.transaction_type,
        path=rule.path,
        equals=rule.equals,
    )


def _to_item(view: InboundRouteReadModel) -> InboundRouteItem:
    domain = view.route
    dest_type = view.connection_type.value if view.connection_type else "Unknown"
    return InboundRouteItem(
        route_id=domain.id,
        name=domain.name or "",
        destination_type=dest_type,
        destination_name=view.destination_name,
        trading_partner_id=domain.trading_partner_id,
        partner_account_id=domain.partner_account_id,
        webhook_id=domain.webhook_id,
        as2_connection_id=domain.as2_connection_id,
        sftp_connection_id=domain.sftp_connection_id,
        active=domain.active,
        isa_sender_id=domain.isa_sender_id,
        isa_receiver_id=domain.isa_receiver_id,
        gs_sender_id=domain.gs_sender_id,
        gs_receiver_id=domain.gs_receiver_id,
        transaction_type=domain.transaction_type or WILDCARD_TRANSACTION_TYPE,
        content_match_rule=_rule_to_payload(domain.content_match_rule),
        processing_mode=(
            domain.processing_mode.value
            if domain.processing_mode
            else ProcessingMode.TRANSFORM.value
        ),
        functional_ack_mode=(
            domain.functional_ack_mode.value if domain.functional_ack_mode is not None else None
        ),
        webhook_payload_format=domain.webhook_payload_format.value,
    )


@router.get(
    "",
    response_model=list[InboundRouteItem],
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_ROUTES_READ],
)
async def list_inbound_routes(
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> list[InboundRouteItem]:
    """List all Inbound Routes for the current Tenant."""
    async with uow:
        use_case = ListInboundRoutesUseCase(uow=uow)
        routes = await use_case.list_inbound_routes(tenant_id)
        return [_to_item(r) for r in routes]


@router.post(
    "",
    response_model=RouteResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def create_inbound_route(
    request: CreateInboundRouteRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> RouteResponse:
    """Creates a new Inbound Route for the current Tenant."""
    async with uow:
        use_case = CreateInboundRouteUseCase(uow=uow)
        cmd = CreateInboundRouteCmd(
            name=request.name,
            trading_partner_id=request.trading_partner_id,
            partner_account_id=request.partner_account_id,
            isa_sender_id=request.isa_sender_id,
            isa_receiver_id=request.isa_receiver_id,
            gs_sender_id=request.gs_sender_id,
            gs_receiver_id=request.gs_receiver_id,
            transaction_type=request.transaction_type,
            content_match_rule=_payload_to_rule(request.content_match_rule),
            processing_mode=request.processing_mode,
            webhook_id=request.webhook_id,
            as2_connection_id=request.as2_connection_id,
            sftp_connection_id=request.sftp_connection_id,
            functional_ack_mode=request.functional_ack_mode,
            webhook_payload_format=request.webhook_payload_format,
        )
        create_res = await use_case.create_inbound_route(
            tenant_id, cmd, idempotency_key=idempotency_key
        )
        if create_res.is_err:
            raise_http_for_edi_error(create_res.unwrap_err())
        entity = create_res.unwrap()
        await uow.commit()

        return RouteResponse(
            route_id=entity.id,
            tenant_id=entity.tenant_id,
            direction=EdiDirection.INBOUND.value,
        )


@router.patch(
    "/{route_id}",
    response_model=RouteUpdateStatusResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def update_inbound_route(
    route_id: str,
    request: UpdateInboundRouteRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> RouteUpdateStatusResponse:
    """Updates an Inbound Route for the current Tenant."""
    async with uow:
        use_case = UpdateInboundRouteUseCase(uow=uow)
        fields_set = request.model_fields_set
        cmd = UpdateInboundRouteCmd(
            name=request.name if "name" in fields_set else UNSET,
            trading_partner_id=(
                request.trading_partner_id if "trading_partner_id" in fields_set else UNSET
            ),
            partner_account_id=(
                request.partner_account_id if "partner_account_id" in fields_set else UNSET
            ),
            isa_sender_id=request.isa_sender_id if "isa_sender_id" in fields_set else UNSET,
            isa_receiver_id=request.isa_receiver_id if "isa_receiver_id" in fields_set else UNSET,
            gs_sender_id=request.gs_sender_id if "gs_sender_id" in fields_set else UNSET,
            gs_receiver_id=request.gs_receiver_id if "gs_receiver_id" in fields_set else UNSET,
            transaction_type=(
                request.transaction_type if "transaction_type" in fields_set else UNSET
            ),
            content_match_rule=(
                _payload_to_rule(request.content_match_rule)
                if "content_match_rule" in fields_set
                else UNSET
            ),
            processing_mode=(request.processing_mode if "processing_mode" in fields_set else UNSET),
            webhook_id=request.webhook_id if "webhook_id" in fields_set else UNSET,
            as2_connection_id=(
                request.as2_connection_id if "as2_connection_id" in fields_set else UNSET
            ),
            sftp_connection_id=(
                request.sftp_connection_id if "sftp_connection_id" in fields_set else UNSET
            ),
            functional_ack_mode=(
                request.functional_ack_mode if "functional_ack_mode" in fields_set else UNSET
            ),
            webhook_payload_format=(
                request.webhook_payload_format if "webhook_payload_format" in fields_set else UNSET
            ),
            active=(
                request.active if "active" in fields_set and request.active is not None else UNSET
            ),
        )
        upd_res = await use_case.update_inbound_route(
            tenant_id, route_id, cmd, idempotency_key=idempotency_key
        )
        if upd_res.is_err:
            raise_http_for_edi_error(upd_res.unwrap_err())
        await uow.commit()
    return RouteUpdateStatusResponse()


@router.delete(
    "/{route_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_REQUIRE_ROUTES_WRITE]
)
async def delete_inbound_route(
    route_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> None:
    """Deletes an Inbound Route for the current Tenant."""
    async with uow:
        use_case = DeleteInboundRouteUseCase(uow=uow)
        del_res = await use_case.delete_inbound_route(
            tenant_id, route_id, idempotency_key=idempotency_key
        )
        if del_res.is_err:
            raise_http_for_edi_error(del_res.unwrap_err())
        await uow.commit()
