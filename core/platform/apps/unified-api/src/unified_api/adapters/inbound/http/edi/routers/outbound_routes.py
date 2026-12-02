"""Tenant-scoped HTTP router for EDI Outbound Routes."""

from __future__ import annotations

from edi.application.use_cases.outbound_routes import (
    CreateOutboundRouteCmd,
    CreateOutboundRouteUseCase,
    DeleteOutboundRouteUseCase,
    ListOutboundRoutesUseCase,
    OutboundRouteReadModel,
    UpdateOutboundRouteCmd,
    UpdateOutboundRouteUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.routing.enums import EdiDirection
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, Query, status
from identity.domain.authorization import Capability
from seedwork.domain.types import UNSET

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.edi.dtos.common import (
    RouteResponse,
    RouteUpdateStatusResponse,
)
from unified_api.adapters.inbound.http.edi.dtos.outbound_routes import (
    CreateOutboundRouteRequest,
    OutboundRouteItem,
    UpdateOutboundRouteRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/outbound-routes",
    tags=["Outbound Routes"],
)

_REQUIRE_ROUTES_READ = Depends(
    RequireCapability(Capability.EDI_ROUTES_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_ROUTES_WRITE = Depends(
    RequireCapability(Capability.EDI_ROUTES_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


def _to_item(view: OutboundRouteReadModel) -> OutboundRouteItem:
    domain = view.route
    dest_type = view.connection_type.value if view.connection_type else "Unknown"
    return OutboundRouteItem(
        route_id=domain.id,
        name=domain.name or "",
        destination_type=dest_type,
        destination_name=view.destination_name,
        trading_partner_id=domain.trading_partner_id,
        partner_account_id=domain.partner_account_id,
        transaction_type=domain.transaction_type,
        edi_envelope_id=domain.edi_envelope_id,
        as2_connection_id=domain.as2_connection_id,
        sftp_connection_id=domain.sftp_connection_id,
        active=domain.active,
    )


@router.get(
    "",
    response_model=list[OutboundRouteItem],
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_ROUTES_READ],
)
async def list_outbound_routes(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> list[OutboundRouteItem]:
    """List all Outbound Routes for the current Tenant."""
    async with uow:
        use_case = ListOutboundRoutesUseCase(uow=uow)
        routes = await use_case.execute(tenant_id, limit, offset)
        return [_to_item(r) for r in routes]


@router.post(
    "",
    response_model=RouteResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def create_outbound_route(
    request: CreateOutboundRouteRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> RouteResponse:
    """Creates a new Outbound Route for the current Tenant."""
    async with uow:
        use_case = CreateOutboundRouteUseCase(uow=uow)
        cmd = CreateOutboundRouteCmd(
            name=request.name,
            trading_partner_id=request.trading_partner_id,
            partner_account_id=request.partner_account_id,
            transaction_type=request.transaction_type,
            edi_envelope_id=request.edi_envelope_id,
            as2_connection_id=request.as2_connection_id,
            sftp_connection_id=request.sftp_connection_id,
        )
        create_res = await use_case.execute(tenant_id, cmd, idempotency_key=idempotency_key)
        if create_res.is_err:
            raise_http_for_edi_error(create_res.unwrap_err())
        entity = create_res.unwrap()
        await uow.commit()

        return RouteResponse(
            route_id=entity.id,
            tenant_id=entity.tenant_id,
            direction=EdiDirection.OUTBOUND.value,
        )


@router.patch(
    "/{route_id}",
    response_model=RouteUpdateStatusResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_ROUTES_WRITE],
)
async def update_outbound_route(
    route_id: str,
    request: UpdateOutboundRouteRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> RouteUpdateStatusResponse:
    """Updates an Outbound Route for the current Tenant."""
    async with uow:
        use_case = UpdateOutboundRouteUseCase(uow=uow)
        fields_set = request.model_fields_set
        cmd = UpdateOutboundRouteCmd(
            trading_partner_id=(
                request.trading_partner_id if "trading_partner_id" in fields_set else UNSET
            ),
            partner_account_id=(
                request.partner_account_id if "partner_account_id" in fields_set else UNSET
            ),
            name=request.name if "name" in fields_set else UNSET,
            transaction_type=(
                request.transaction_type if "transaction_type" in fields_set else UNSET
            ),
            edi_envelope_id=request.edi_envelope_id if "edi_envelope_id" in fields_set else UNSET,
            as2_connection_id=(
                request.as2_connection_id if "as2_connection_id" in fields_set else UNSET
            ),
            sftp_connection_id=(
                request.sftp_connection_id if "sftp_connection_id" in fields_set else UNSET
            ),
            active=(
                request.active if "active" in fields_set and request.active is not None else UNSET
            ),
        )
        upd_res = await use_case.execute(tenant_id, route_id, cmd, idempotency_key=idempotency_key)
        if upd_res.is_err:
            raise_http_for_edi_error(upd_res.unwrap_err())
        await uow.commit()
    return RouteUpdateStatusResponse()


@router.delete(
    "/{route_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_REQUIRE_ROUTES_WRITE]
)
async def delete_outbound_route(
    route_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> None:
    """Deletes an Outbound Route for the current Tenant."""
    async with uow:
        use_case = DeleteOutboundRouteUseCase(uow=uow)
        del_res = await use_case.execute(tenant_id, route_id, idempotency_key=idempotency_key)
        if del_res.is_err:
            raise_http_for_edi_error(del_res.unwrap_err())
        await uow.commit()
