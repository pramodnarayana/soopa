"""Tenant-scoped HTTP router for bilateral AS2 Connections."""

from __future__ import annotations

from edi.application.use_cases.as2_connections.create_as2_connection_use_case import (
    CreateAs2ConnectionCmd,
    CreateAs2ConnectionUseCase,
)
from edi.application.use_cases.as2_connections.delete_as2_connection_use_case import (
    DeleteAs2ConnectionUseCase,
)
from edi.application.use_cases.as2_connections.rotate_as2_connection_certificate_use_case import (
    RotateAs2ConnectionCertCmd,
    RotateAs2ConnectionCertificateUseCase,
)
from edi.application.use_cases.as2_connections.test_as2_connection_use_case import (
    TestAs2ConnectionCmd,
    TestAs2ConnectionUseCase,
)
from edi.application.use_cases.as2_connections.update_as2_connection_use_case import (
    UpdateAs2ConnectionCmd,
    UpdateAs2ConnectionUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.as2_tester import AS2TesterPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, HTTPException, Query, status
from identity.domain.authorization import Capability
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.types import UNSET

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_control_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.headers import get_idempotency_key
from unified_api.adapters.inbound.http.dependencies.edi.services import (
    get_as2_tester,
    get_certificate_inspector,
    get_secret_store,
)
from unified_api.adapters.inbound.http.edi.dtos.as2_connections import (
    As2ConnectionResponse,
    CreateAs2ConnectionRequest,
    RotateAs2ConnectionCertRequest,
    TestAS2ConnectionRequest,
    TestAS2ConnectionResponse,
    UpdateAs2ConnectionRequest,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.edi.presenters import to_as2_connection_response
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/edi/as2/connections",
    tags=["AS2 Connections"],
)

_REQUIRE_AS2_READ = Depends(RequireCapability(Capability.EDI_AS2_READ, app_slug=EDI_CONFIG_APP_ID))
_REQUIRE_AS2_WRITE = Depends(
    RequireCapability(Capability.EDI_AS2_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


@router.get("", response_model=list[As2ConnectionResponse], dependencies=[_REQUIRE_AS2_READ])
async def list_as2_connections(
    trading_partner_id: str | None = Query(default=None),
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> list[As2ConnectionResponse]:
    async with uow:
        connections = await uow.as2_connections.list_connections(
            tenant_id, trading_partner_id=trading_partner_id
        )
    return [to_as2_connection_response(c, cert_inspector=cert_inspector) for c in connections]


@router.get(
    "/{connection_id}", response_model=As2ConnectionResponse, dependencies=[_REQUIRE_AS2_READ]
)
async def get_as2_connection(
    connection_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> As2ConnectionResponse:
    async with uow:
        conn = await uow.as2_connections.get_by_id(tenant_id, connection_id)
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="AS2 connection not found."
        )
    return to_as2_connection_response(conn, cert_inspector=cert_inspector)


@router.post(
    "",
    response_model=As2ConnectionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def create_as2_connection(
    request: CreateAs2ConnectionRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> As2ConnectionResponse:
    async with uow:
        use_case = CreateAs2ConnectionUseCase(uow=uow, certificate_inspector=cert_inspector)
        res = await use_case.execute(
            tenant_id,
            CreateAs2ConnectionCmd(
                trading_partner_id=request.trading_partner_id,
                local_profile_id=request.local_profile_id,
                name=request.name,
                environment=PartnerEnvironment(request.environment),
                remote_as2_id=request.remote_as2_id,
                remote_url=request.remote_url,
                remote_signing_cert_pem=request.remote_signing_cert_pem,
                remote_encryption_cert_pem=request.remote_encryption_cert_pem,
                encryption_algorithm=request.encryption_algorithm,
                signature_algorithm=request.signature_algorithm,
                mdn_mode=request.mdn_mode,
                mdn_signing_algorithm=request.mdn_signing_algorithm,
                async_mdn_url=request.async_mdn_url,
                compression_enabled=request.compression_enabled,
                require_signed_inbound=request.require_signed_inbound,
                require_encrypted_inbound=request.require_encrypted_inbound,
                active=request.active,
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        conn = res.unwrap()
        await uow.commit()
    return to_as2_connection_response(conn, cert_inspector=cert_inspector)


@router.patch(
    "/{connection_id}", response_model=As2ConnectionResponse, dependencies=[_REQUIRE_AS2_WRITE]
)
async def update_as2_connection(
    connection_id: str,
    request: UpdateAs2ConnectionRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> As2ConnectionResponse:
    dump = request.model_dump(exclude_unset=True)
    env_val = (
        PartnerEnvironment(dump["environment"])
        if "environment" in dump and dump["environment"] is not None
        else UNSET
    )
    async with uow:
        use_case = UpdateAs2ConnectionUseCase(uow=uow)
        res = await use_case.execute(
            tenant_id,
            connection_id,
            UpdateAs2ConnectionCmd(
                name=dump.get("name", UNSET),
                local_profile_id=dump.get("local_profile_id", UNSET),
                environment=env_val,
                remote_as2_id=dump.get("remote_as2_id", UNSET),
                remote_url=dump.get("remote_url", UNSET),
                encryption_algorithm=dump.get("encryption_algorithm", UNSET),
                signature_algorithm=dump.get("signature_algorithm", UNSET),
                mdn_mode=dump.get("mdn_mode", UNSET),
                mdn_signing_algorithm=dump.get("mdn_signing_algorithm", UNSET),
                async_mdn_url=dump.get("async_mdn_url", UNSET),
                compression_enabled=dump.get("compression_enabled", UNSET),
                require_signed_inbound=dump.get("require_signed_inbound", UNSET),
                require_encrypted_inbound=dump.get("require_encrypted_inbound", UNSET),
                active=dump.get("active", UNSET),
            ),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        conn = res.unwrap()
        await uow.commit()
    return to_as2_connection_response(conn, cert_inspector=cert_inspector)


@router.post(
    "/{connection_id}/rotate-certificate",
    response_model=As2ConnectionResponse,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def rotate_as2_connection_certificate(
    connection_id: str,
    request: RotateAs2ConnectionCertRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    cert_inspector: CertificateInspectorPort = Depends(get_certificate_inspector),
) -> As2ConnectionResponse:
    async with uow:
        use_case = RotateAs2ConnectionCertificateUseCase(
            uow=uow, certificate_inspector=cert_inspector
        )
        res = await use_case.execute(
            tenant_id,
            connection_id,
            RotateAs2ConnectionCertCmd(cert_pem=request.cert_pem, slot=request.slot),
            idempotency_key=idempotency_key,
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        conn = res.unwrap()
        await uow.commit()
    return to_as2_connection_response(conn, cert_inspector=cert_inspector)


@router.delete(
    "/{connection_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_REQUIRE_AS2_WRITE]
)
async def delete_as2_connection(
    connection_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    idempotency_key: str | None = Depends(get_idempotency_key),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
) -> None:
    async with uow:
        use_case = DeleteAs2ConnectionUseCase(uow=uow)
        res = await use_case.execute(tenant_id, connection_id, idempotency_key=idempotency_key)
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        await uow.commit()


@router.post(
    "/{connection_id}/test",
    response_model=TestAS2ConnectionResponse,
    dependencies=[_REQUIRE_AS2_WRITE],
)
async def test_as2_connection(
    connection_id: str,
    request: TestAS2ConnectionRequest | None = None,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: ControlPlaneUnitOfWorkPort = Depends(get_control_plane_uow),
    secret_store: SecretStorePort = Depends(get_secret_store),
    as2_tester: AS2TesterPort = Depends(get_as2_tester),
) -> TestAS2ConnectionResponse:
    """Sends a live signed/encrypted synthetic AS2 ping to the remote partner's endpoint."""
    async with uow:
        use_case = TestAs2ConnectionUseCase(
            uow=uow,
            secret_store=secret_store,
            as2_tester=as2_tester,
        )
        res = await use_case.execute(
            tenant_id,
            connection_id,
            TestAs2ConnectionCmd(custom_payload=request.custom_payload if request else None),
        )
        if res.is_err:
            raise_http_for_edi_error(res.unwrap_err())
        out = res.unwrap()

    return TestAS2ConnectionResponse(
        success=out.success,
        mdn_disposition=out.mdn_disposition,
        reason=out.reason,
        sent_payload=out.sent_payload,
        raw_mdn=out.raw_mdn,
    )
