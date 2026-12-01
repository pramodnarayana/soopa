from functools import lru_cache
from typing import Annotated, Protocol

from database.router import DatabaseRouterPort
from edi.application.use_cases.process_inbound_as2_message_use_case import (
    ProcessInboundAs2MessageUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.ports.outbound.crypto_service_port import CryptoServicePort
from edi.ports.outbound.tenant_port import TenantPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow_factory import DataPlaneUnitOfWorkFactoryPort
from fastapi import Depends, HTTPException, Request
from secret_store.ports.secret_store_port import SecretStorePort
from secret_store.provider import SecretStoreProvider
from storage.ports.payload_storage_port import PayloadStoragePort

from as2_server.settings import get_settings


class DataPlaneUoWFactoryBuilderProtocol(Protocol):
    def __call__(
        self,
        *,
        storage: PayloadStoragePort,
        resolver: TenantPort,
        db_router: DatabaseRouterPort,
    ) -> DataPlaneUnitOfWorkFactoryPort: ...


@lru_cache
def get_vault_service() -> SecretStorePort:
    settings = get_settings()
    return SecretStoreProvider.from_settings(
        settings.secrets,
        namespace=EDI_CONFIG_APP_ID,
        aws_settings=settings.aws,
    )


VaultDep = Annotated[SecretStorePort, Depends(get_vault_service)]


def get_receive_as2_use_case(
    request: Request,
    vault: VaultDep,
) -> ProcessInboundAs2MessageUseCase:
    """Dependency injection for the Host-routed Enterprise Inbound AS2 Use Case."""
    s3_storage: PayloadStoragePort | None = request.app.state.s3_storage
    if s3_storage is None:
        raise HTTPException(status_code=503, detail="S3 Storage not initialized")

    db_router: DatabaseRouterPort | None = request.app.state.db_router
    if db_router is None:
        raise HTTPException(status_code=503, detail="Database router not initialized")

    tenant_resolver: TenantPort | None = request.app.state.tenant_resolver
    if tenant_resolver is None:
        raise HTTPException(status_code=503, detail="Tenant resolver not initialized")

    tenant_slug_resolver: TenantSlugResolverPort | None = request.app.state.tenant_slug_resolver
    if tenant_slug_resolver is None:
        raise HTTPException(status_code=503, detail="Tenant slug resolver not initialized")

    crypto_service: CryptoServicePort | None = request.app.state.crypto_service
    if crypto_service is None:
        raise HTTPException(status_code=503, detail="Crypto service not initialized")

    dp_uow_factory_cls: DataPlaneUoWFactoryBuilderProtocol = request.app.state.dp_uow_factory_cls
    dp_factory = dp_uow_factory_cls(
        storage=s3_storage,
        resolver=tenant_resolver,
        db_router=db_router,
    )

    return ProcessInboundAs2MessageUseCase(
        dp_factory=dp_factory,
        secret_store=vault,
        crypto_service=crypto_service,
        tenant_slug_resolver=tenant_slug_resolver,
    )
