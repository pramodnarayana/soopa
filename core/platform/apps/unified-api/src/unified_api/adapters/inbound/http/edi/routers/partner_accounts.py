"""Tenant-scoped HTTP router for EDI Partner Accounts (pure agreed TMS business identities)."""

from __future__ import annotations

from edi.application.use_cases.partner_accounts import (
    CreatePartnerAccountCmd,
    CreatePartnerAccountUseCase,
    DeletePartnerAccountUseCase,
    ListPartnerAccountsUseCase,
    UpdatePartnerAccountCmd,
    UpdatePartnerAccountUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, Query, status
from identity.domain.authorization import Capability
from seedwork.domain.types import UNSET

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.edi.dtos.partner_accounts import (
    CreatePartnerAccountRequest,
    PartnerAccountResponse,
    UpdatePartnerAccountRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/accounts",
    tags=["EDI Partner Accounts"],
)

_REQUIRE_PARTNERS_READ = Depends(
    RequireCapability(Capability.EDI_PARTNERS_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_PARTNERS_WRITE = Depends(
    RequireCapability(Capability.EDI_PARTNERS_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


def _to_response(domain: PartnerAccount) -> PartnerAccountResponse:
    return PartnerAccountResponse(
        id=domain.id,
        tenant_id=domain.tenant_id,
        trading_partner_id=domain.trading_partner_id,
        account_id=domain.account_id,
        name=domain.name,
        status=domain.status.value,
        created_at=domain.created_at,
        updated_at=domain.updated_at,
    )


@router.get(
    "",
    response_model=list[PartnerAccountResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_PARTNERS_READ],
)
async def list_partner_accounts(
    trading_partner_id: str | None = Query(None, description="Optional Trading Partner ID filter"),
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> list[PartnerAccountResponse]:
    """List Partner Accounts for the current Tenant (optionally filtered by Trading Partner)."""
    async with uow:
        use_case = ListPartnerAccountsUseCase(uow=uow)
        accounts = await use_case.execute(tenant_id, trading_partner_id=trading_partner_id)
        return [_to_response(acct) for acct in accounts]


@router.post(
    "",
    response_model=PartnerAccountResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def create_partner_account(
    request: CreatePartnerAccountRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> PartnerAccountResponse:
    """Create a new Partner Account under a Trading Partner."""
    async with uow:
        use_case = CreatePartnerAccountUseCase(uow=uow)
        cmd = CreatePartnerAccountCmd(
            trading_partner_id=request.trading_partner_id,
            account_id=request.account_id,
            name=request.name,
            status=request.status,
        )
        create_res = await use_case.execute(tenant_id, cmd, idempotency_key=idempotency_key)
        if create_res.is_err:
            raise_http_for_edi_error(create_res.unwrap_err())
        aggregate = create_res.unwrap()
        await uow.commit()
        return _to_response(aggregate)


@router.patch(
    "/{partner_account_id}",
    response_model=PartnerAccountResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def update_partner_account(
    partner_account_id: str,
    request: UpdatePartnerAccountRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> PartnerAccountResponse:
    """Update an existing Partner Account."""
    async with uow:
        use_case = UpdatePartnerAccountUseCase(uow=uow)
        dump = request.model_dump(exclude_unset=True)
        cmd = UpdatePartnerAccountCmd(
            account_id=dump.get("account_id", UNSET),
            name=dump.get("name", UNSET),
            status=dump.get("status", UNSET),
        )
        upd_res = await use_case.execute(
            tenant_id, partner_account_id, cmd, idempotency_key=idempotency_key
        )
        if upd_res.is_err:
            raise_http_for_edi_error(upd_res.unwrap_err())
        aggregate = upd_res.unwrap()
        await uow.commit()
        return _to_response(aggregate)


@router.delete(
    "/{partner_account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def delete_partner_account(
    partner_account_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> None:
    """Soft-delete an unused Partner Account."""
    async with uow:
        use_case = DeletePartnerAccountUseCase(uow=uow)
        del_res = await use_case.execute(
            tenant_id, partner_account_id, idempotency_key=idempotency_key
        )
        if del_res.is_err:
            raise_http_for_edi_error(del_res.unwrap_err())
        await uow.commit()
