"""Tenant-scoped HTTP router for Trading Partner SFTP Connections."""

from __future__ import annotations

from edi.application.use_cases.sftp_connections.create_sftp_connection_use_case import (
    CreateSftpConnectionCmd,
    CreateSftpConnectionUseCase,
)
from edi.application.use_cases.sftp_connections.delete_sftp_connection_use_case import (
    DeleteSftpConnectionUseCase,
)
from edi.application.use_cases.sftp_connections.test_sftp_connection_use_case import (
    TestAdHocSftpParamsCmd,
    TestSftpConnectionUseCase,
)
from edi.application.use_cases.sftp_connections.update_sftp_connection_use_case import (
    UpdateSftpConnectionCmd,
    UpdateSftpConnectionUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.sftp_tester import SftpTesterPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, HTTPException, Query, status
from identity.domain.authorization import Capability
from secret_store.ports.secret_store_port import SecretStorePort
from security.ports.cipher_port import CipherPort
from seedwork.domain.types import UNSET

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.dependencies.edi.services import (
    get_field_encryption,
    get_secret_store,
    get_sftp_tester,
)
from unified_api.adapters.inbound.http.edi.dtos.sftp_connections import (
    CreateSftpConnectionRequest,
    SftpConnectionResponse,
    TestConnectionResponse,
    TestSFTPConnectionRequest,
    UpdateSftpConnectionRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.edi.presenters import to_sftp_connection_response
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/sftp/connections",
    tags=["SFTP Connections"],
)

_REQUIRE_PARTNERS_READ = Depends(
    RequireCapability(Capability.EDI_PARTNERS_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_PARTNERS_WRITE = Depends(
    RequireCapability(Capability.EDI_PARTNERS_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


@router.get("", response_model=list[SftpConnectionResponse], dependencies=[_REQUIRE_PARTNERS_READ])
async def list_sftp_connections(
    trading_partner_id: str | None = Query(default=None),
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> list[SftpConnectionResponse]:
    async with uow:
        connections = await uow.sftp_connections.list_connections(
            tenant_id, trading_partner_id=trading_partner_id
        )
    return [to_sftp_connection_response(c) for c in connections]


@router.get(
    "/{connection_id}", response_model=SftpConnectionResponse, dependencies=[_REQUIRE_PARTNERS_READ]
)
async def get_sftp_connection(
    connection_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> SftpConnectionResponse:
    async with uow:
        conn = await uow.sftp_connections.get_by_id(tenant_id, connection_id)
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="SFTP connection not found."
        )
    return to_sftp_connection_response(conn)


@router.post(
    "",
    response_model=SftpConnectionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def create_sftp_connection(
    request: CreateSftpConnectionRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    field_encryption: CipherPort = Depends(get_field_encryption),
    secret_store: SecretStorePort = Depends(get_secret_store),
) -> SftpConnectionResponse:
    async with uow:
        use_case = CreateSftpConnectionUseCase(
            uow=uow,
            field_encryption=field_encryption,
            secret_store=secret_store,
        )
        res = await use_case.execute(
            tenant_id,
            CreateSftpConnectionCmd(
                trading_partner_id=request.trading_partner_id,
                name=request.name,
                environment=PartnerEnvironment(request.environment),
                host=request.host,
                port=request.port,
                username=request.username,
                host_key=request.host_key,
                inbound_remote_path=request.inbound_remote_path,
                outbound_remote_path=request.outbound_remote_path,
                password=request.password,
                private_key_pem=request.private_key_pem,
                active=request.active,
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        conn = res.unwrap()
        await uow.commit()
    return to_sftp_connection_response(conn)


@router.patch(
    "/{connection_id}",
    response_model=SftpConnectionResponse,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def update_sftp_connection(
    connection_id: str,
    request: UpdateSftpConnectionRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    field_encryption: CipherPort = Depends(get_field_encryption),
    secret_store: SecretStorePort = Depends(get_secret_store),
) -> SftpConnectionResponse:
    dump = request.model_dump(exclude_unset=True)
    env_val = (
        PartnerEnvironment(dump["environment"])
        if "environment" in dump and dump["environment"] is not None
        else UNSET
    )
    async with uow:
        use_case = UpdateSftpConnectionUseCase(
            uow=uow,
            field_encryption=field_encryption,
            secret_store=secret_store,
        )
        res = await use_case.execute(
            tenant_id,
            connection_id,
            UpdateSftpConnectionCmd(
                name=dump.get("name", UNSET),
                environment=env_val,
                host=dump.get("host", UNSET),
                port=dump.get("port", UNSET),
                username=dump.get("username", UNSET),
                host_key=dump.get("host_key", UNSET),
                inbound_remote_path=dump.get("inbound_remote_path", UNSET),
                outbound_remote_path=dump.get("outbound_remote_path", UNSET),
                password=dump.get("password", UNSET),
                private_key_pem=dump.get("private_key_pem", UNSET),
                active=dump.get("active", UNSET),
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        conn = res.unwrap()
        await uow.commit()
    return to_sftp_connection_response(conn)


@router.delete(
    "/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def delete_sftp_connection(
    connection_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    secret_store: SecretStorePort = Depends(get_secret_store),
) -> None:
    async with uow:
        use_case = DeleteSftpConnectionUseCase(uow=uow, secret_store=secret_store)
        res = await use_case.execute(tenant_id, connection_id, idempotency_key=idempotency_key)
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        await uow.commit()


@router.post("/test", response_model=TestConnectionResponse, dependencies=[_REQUIRE_PARTNERS_WRITE])
async def test_sftp_parameters(
    request: TestSFTPConnectionRequest,
    _tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    field_encryption: CipherPort = Depends(get_field_encryption),
    secret_store: SecretStorePort = Depends(get_secret_store),
    sftp_tester: SftpTesterPort = Depends(get_sftp_tester),
) -> TestConnectionResponse:
    """Tests ad-hoc SFTP connection parameters (never accepts raw vault references)."""
    use_case = TestSftpConnectionUseCase(
        uow=uow,
        sftp_tester=sftp_tester,
        field_encryption=field_encryption,
        secret_store=secret_store,
    )
    res = await use_case.execute_ad_hoc(
        TestAdHocSftpParamsCmd(
            host=request.host,
            port=request.port,
            username=request.username,
            password=request.password,
            private_key_pem=request.private_key_pem,
        )
    )
    if res.is_err:
        raise_http_for_edi_error(res.unwrap_err())
    out = res.unwrap()
    return TestConnectionResponse(success=out.success, reason=out.reason)


@router.post(
    "/{connection_id}/test",
    response_model=TestConnectionResponse,
    dependencies=[_REQUIRE_PARTNERS_WRITE],
)
async def test_existing_sftp_connection(
    connection_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    field_encryption: CipherPort = Depends(get_field_encryption),
    secret_store: SecretStorePort = Depends(get_secret_store),
    sftp_tester: SftpTesterPort = Depends(get_sftp_tester),
) -> TestConnectionResponse:
    """Tests an existing tenant-scoped SFTP connection using stored credentials."""
    async with uow:
        use_case = TestSftpConnectionUseCase(
            uow=uow,
            sftp_tester=sftp_tester,
            field_encryption=field_encryption,
            secret_store=secret_store,
        )
        res = await use_case.execute_saved(tenant_id, connection_id)
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        out = res.unwrap()
    return TestConnectionResponse(success=out.success, reason=out.reason)
