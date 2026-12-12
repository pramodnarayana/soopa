"""FastAPI dependencies and perimeter tenant guard for Integration Platform API routers."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from typing import Annotated

import structlog
from database.olap.ports.olap_client_port import OlapClientPort
from database.olap.provider import OlapProvider
from database.provider import DatabaseProvider
from database.router import DatabaseRouterPort
from fastapi import Depends, HTTPException, Path, Request, status
from identity.adapters.inbound.http.require_authorization import http_status_for_authz_reason
from identity.domain.constants import CANONICAL_TENANT_ID_PREFIXES
from identity.domain.dtos import AuthzRequest, PrincipalContext
from identity.domain.identity_context import IdentityContext
from identity.ports.outbound.authorization_engine_port import AuthzRuntimePort
from ip.engine.application.api_provider_port import IpApiProviderPort
from ip.engine.application.use_cases.connections.connection_entity_use_cases import (
    AddConnectionEntityUseCase,
    ListConnectionEntitiesUseCase,
    RemoveConnectionEntityUseCase,
    ResetConnectionEntityCheckpointUseCase,
    UpdateConnectionEntityUseCase,
)
from ip.engine.application.use_cases.connections.discover_catalog_use_case import (
    DiscoverCatalogUseCase,
)
from ip.engine.application.use_cases.connections.token_manager_service import (
    TokenManagerService,
)
from ip.engine.application.use_cases.ingestion.ingest_connection_webhook_use_case import (
    IngestConnectionWebhookUseCase,
)
from ip.engine.application.use_cases.ingestion.receive_push_use_case import (
    ReceivePushExecutorFactory,
    ReceivePushExecutorPort,
    ReceivePushUseCase,
)
from ip.engine.application.use_cases.ingestion.sync_run_use_cases import (
    CancelSyncRunUseCase,
    GetSyncRunUseCase,
    ListSyncRunsUseCase,
    TriggerSyncRunUseCase,
)
from ip.engine.application.use_cases.replay.stage_replay_processor import StageReplayProcessorPort
from ip.engine.domain.authorization import IP_APP_SLUG, IpPermission
from ip.engine.domain.enums import PipelineStage
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.catalog_registry_port import (
    CatalogConnectorMapping,
    CatalogRegistryPort,
)
from ip.engine.ports.outbound.columnar_batch_processor_port import ColumnarBatchProcessorPort
from ip.engine.ports.outbound.connector_port import ConnectorPort
from ip.engine.ports.outbound.inbound_ack_port import InboundAckPort
from ip.engine.ports.outbound.inbound_payload_decoder_port import InboundPayloadDecoderPort
from ip.engine.ports.outbound.inbound_verifier_port import InboundVerifierPort
from ip.engine.ports.outbound.interval_rollup_repository_port import IntervalRollupRepositoryPort
from ip.engine.ports.outbound.stitch_catalog_registry_port import (
    StitchCatalogRegistryPort,
    StitchShardGatewayPort,
)
from ip.engine.ports.outbound.tenant_repository_port import TenantRepositoryPort
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.token_refresh_lock_port import (
    OAuth2TokenRefresherPort,
    TokenRefreshLockPort,
)
from ip.engine.ports.outbound.transformer_port import StreamNormalizerRegistryPort
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
    IpTenantResolverPort,
)
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from security.ports.cipher_port import CipherPort
from sqlalchemy.ext.asyncio import AsyncSession
from storage.config import PlatformStorageSettings
from storage.ports.payload_storage_port import PayloadStoragePort
from storage.provider import StorageProvider

logger = structlog.get_logger(__name__)


def _get_api_provider(request: Request) -> IpApiProviderPort[AsyncSession, DatabaseRouterPort]:
    try:
        provider: IpApiProviderPort[AsyncSession, DatabaseRouterPort] | None = (
            request.app.state.ip_api_provider
        )
    except AttributeError:
        provider = None
    if provider is None:
        raise RuntimeError(
            "IpApiProviderPort is not initialized on app.state.ip_api_provider. "
            "Register routes via IpApiModule.register_routes(app) first."
        )
    return provider


async def get_ip_global_session(
    request: Request,
) -> AsyncGenerator[AsyncSession, None]:
    """Yields a request-scoped Control Plane GlobalSession from the host shell's DatabaseProvider."""
    db_provider: DatabaseProvider = request.app.state.db_provider
    async with db_provider.session() as session:
        yield session


def get_ip_control_plane_uow(
    request: Request,
    global_session: Annotated[AsyncSession, Depends(get_ip_global_session)],
) -> IpControlPlaneUnitOfWorkPort:
    """Resolves an IpControlPlaneUnitOfWorkPort bound to the request Control Plane session."""
    return _get_api_provider(request).create_control_plane_uow(global_session)


def get_tenant_repository(
    request: Request,
) -> TenantRepositoryPort:
    """Resolves a short-lived session-scoped TenantRepositoryPort from the host DatabaseProvider."""
    db_provider: DatabaseProvider = request.app.state.db_provider
    return _get_api_provider(request).create_scoped_tenant_repository(db_provider.session)


def get_ip_data_plane_uow_provider(request: Request) -> IpDataPlaneUnitOfWorkProviderPort:
    """Resolves the IpDataPlaneUnitOfWorkProviderPort bound to the centralized DatabaseRouter and IpTenantResolverPort."""
    provider = _get_api_provider(request)
    state = request.app.state
    db_router: DatabaseRouterPort = state.db_router
    try:
        resolver: IpTenantResolverPort | None = state.ip_tenant_resolver
    except AttributeError:
        resolver = None
    try:
        storage: TieredStoragePort | None = state.ip_tiered_storage
    except AttributeError:
        storage = None

    uow_provider, resolved_resolver, resolved_storage = provider.resolve_data_plane_uow_provider(
        db_router=db_router,
        resolver=resolver,
        storage=storage,
    )
    state.ip_tenant_resolver = resolved_resolver
    state.ip_tiered_storage = resolved_storage
    return uow_provider


def _resolve_ip_authz_runtime(
    request: Request,
) -> tuple[AuthzRuntimePort[AsyncSession] | None, DatabaseProvider | None]:
    try:
        app = request.app
    except KeyError:
        return None, None
    try:
        runtime: AuthzRuntimePort[AsyncSession] | None = app.state.identity_authz
    except AttributeError:
        runtime = None
    try:
        db_provider: DatabaseProvider | None = app.state.db_provider
    except AttributeError:
        db_provider = None
    return runtime, db_provider


def _resolve_principal(request: Request) -> PrincipalContext | None:
    try:
        principal: object = request.state.principal
    except AttributeError:
        principal = None
    if isinstance(principal, PrincipalContext):
        return principal
    scoped = request.scope.get("principal")
    return scoped if isinstance(scoped, PrincipalContext) else None


async def require_tenant_member(
    request: Request,
    tenant_repo: Annotated[TenantRepositoryPort, Depends(get_tenant_repository)],
    tenant_id: Annotated[str, Path(...)],
) -> IdentityContext:
    """Enforces authenticated tenant membership for tenant-scoped IP routes."""
    try:
        identity: IdentityContext | None = request.state.identity
    except AttributeError:
        identity = None
    if identity is None:
        logger.error("ip_tenant_authentication_missing", requested_tenant_id=tenant_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="TENANT_GUARD_AUTH_REQUIRED",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if identity.is_platform_admin:
        mapped = identity.tenant_mapping.get(tenant_id)
        if mapped:
            canonical_tenant_id = str(mapped)
        elif tenant_id.startswith(CANONICAL_TENANT_ID_PREFIXES):
            canonical_tenant_id = tenant_id
        else:
            tenant_summary = await tenant_repo.get_by_idp_realm(tenant_id)
            canonical_tenant_id = tenant_summary.id if tenant_summary is not None else tenant_id
        request.state.identity = identity
        request.state.ucp_tenant_id = canonical_tenant_id
        return identity

    if tenant_id in identity.authorized_tenants or identity.tenant_id == tenant_id:
        canonical_tenant_id = str(identity.tenant_mapping.get(tenant_id, tenant_id))
        request.state.identity = identity
        request.state.ucp_tenant_id = canonical_tenant_id
        return identity

    canonical_tenant_id = str(identity.tenant_mapping.get(tenant_id, tenant_id))
    authz_runtime, db_provider = _resolve_ip_authz_runtime(request)
    if authz_runtime is not None and db_provider is not None:
        async with db_provider.session() as session:
            if await authz_runtime.has_hierarchical_tenant_access(
                session=session,
                user_id=identity.subject,
                target_tenant_id=canonical_tenant_id,
            ):
                request.state.identity = identity
                request.state.ucp_tenant_id = canonical_tenant_id
                return identity

    logger.error(
        "ip_tenant_authorization_failed",
        requested_tenant_id=tenant_id,
        context_tenant_id=identity.tenant_id,
        authorized_tenants=sorted(identity.authorized_tenants),
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"User does not belong to tenant {tenant_id}.",
    )


def get_effective_ucp_tenant_id(
    request: Request,
    tenant_id: Annotated[str, Path(...)],
    _identity: Annotated[IdentityContext, Depends(require_tenant_member)],
) -> str:
    """Returns the canonical UCP tenant ID resolved by the perimeter tenant guard."""
    try:
        resolved: str | None = request.state.ucp_tenant_id
    except AttributeError:
        resolved = None
    if isinstance(resolved, str) and resolved.strip():
        return resolved.strip()
    return tenant_id


async def resolve_tenant_id_by_slug(
    request: Request,
    tenant_repo: Annotated[TenantRepositoryPort, Depends(get_tenant_repository)],
    tenant_slug: Annotated[str, Path(...)],
) -> str:
    """Resolves `{tenant_slug}` to canonical `tenant_id` for slug-addressed ingress routes."""
    tenant_summary = await tenant_repo.get_by_slug(tenant_slug)
    resolved_id = tenant_summary.id if tenant_summary is not None else None

    try:
        identity: IdentityContext | None = request.state.identity
    except AttributeError:
        identity = None

    if (
        identity is not None
        and not identity.is_platform_admin
        and (
            resolved_id is None
            or (
                resolved_id not in identity.authorized_tenants and identity.tenant_id != resolved_id
            )
        )
    ):
        has_hierarchical_access = False
        if resolved_id is not None:
            candidate_tid = str(identity.tenant_mapping.get(resolved_id, resolved_id))
            authz_runtime, db_provider = _resolve_ip_authz_runtime(request)
            if authz_runtime is not None and db_provider is not None:
                async with db_provider.session() as session:
                    has_hierarchical_access = await authz_runtime.has_hierarchical_tenant_access(
                        session=session,
                        user_id=identity.subject,
                        target_tenant_id=candidate_tid,
                    )
        if not has_hierarchical_access:
            logger.error(
                "ip_tenant_slug_authorization_failed",
                requested_tenant_slug=tenant_slug,
                context_tenant_id=identity.tenant_id,
                authorized_tenants=sorted(identity.authorized_tenants),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"User does not belong to tenant '{tenant_slug}'.",
            )

    if resolved_id is None:
        logger.error("ip_tenant_slug_not_found", requested_tenant_slug=tenant_slug)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant '{tenant_slug}' was not found.",
        )

    canonical_tenant_id = (
        str(identity.tenant_mapping.get(resolved_id, resolved_id))
        if identity is not None
        else resolved_id
    )
    request.state.ucp_tenant_id = canonical_tenant_id
    return canonical_tenant_id


def require_ip_permission(
    permission: IpPermission,
) -> Callable[[Request, IdentityContext, str], Awaitable[IdentityContext]]:
    """FastAPI dependency factory enforcing a specific discrete IP resource permission.

    Delegates strictly to the host shell's 4-Layer Local PDP (`app_slug="ip"`), enforcing
    IP app subscription gating, token revocation, hierarchical ltree RBAC, explicit DENY,
    Step-Up MFA, ABAC, and ReBAC. Fails closed with `503 Service Unavailable` whenever
    the PDP runtime is unavailable.
    """

    async def _dependency(
        request: Request,
        identity: Annotated[IdentityContext, Depends(require_tenant_member)],
        effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    ) -> IdentityContext:
        return await enforce_ip_permission(
            request=request,
            identity=identity,
            canonical_tenant_id=effective_tenant_id,
            permission=permission,
        )

    return _dependency


async def enforce_ip_permission(
    request: Request,
    identity: IdentityContext,
    canonical_tenant_id: str,
    permission: IpPermission,
) -> IdentityContext:
    """Enforces an IP capability via the 4-Layer Local PDP (strict fail-closed 503/401/403)."""
    authz_runtime, db_provider = _resolve_ip_authz_runtime(request)
    principal = _resolve_principal(request)
    if authz_runtime is None or db_provider is None or principal is None:
        logger.error(
            "ip_authz_pdp_unavailable",
            path=request.url.path,
            tenant_id=canonical_tenant_id,
            required_permission=permission.value,
            has_authz_runtime=authz_runtime is not None,
            has_db_provider=db_provider is not None,
            has_principal=principal is not None,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTHZ_UNAVAILABLE",
                "obligations": [],
            },
        )
    client_ip = request.client.host if request.client is not None else None
    async with db_provider.session() as session:
        engine = authz_runtime.build_engine(session)
        decision = await engine.evaluate(
            AuthzRequest(
                principal=principal,
                app_slug=IP_APP_SLUG,
                action=permission.value,
                tenant_id=canonical_tenant_id,
                client_ip=client_ip,
            )
        )
    if not decision.is_allowed:
        status_code = http_status_for_authz_reason(decision.reason_code)
        headers = (
            {"WWW-Authenticate": "Bearer"} if status_code == status.HTTP_401_UNAUTHORIZED else None
        )
        raise HTTPException(
            status_code=status_code,
            detail={
                "code": decision.reason_code.value,
                "obligations": [ob.value for ob in decision.obligations],
            },
            headers=headers,
        )
    return identity


async def evaluate_ip_permission(
    request: Request,
    identity: IdentityContext,
    canonical_tenant_id: str,
    permission: IpPermission,
) -> bool:
    """Evaluates whether the current caller holds an optional IP permission (strict fail-closed)."""
    _ = identity
    authz_runtime, db_provider = _resolve_ip_authz_runtime(request)
    principal = _resolve_principal(request)
    if authz_runtime is None or db_provider is None or principal is None:
        logger.error(
            "ip_authz_pdp_unavailable_for_optional_capability",
            path=request.url.path,
            tenant_id=canonical_tenant_id,
            permission=permission.value,
            has_authz_runtime=authz_runtime is not None,
            has_db_provider=db_provider is not None,
            has_principal=principal is not None,
        )
        return False
    client_ip = request.client.host if request.client is not None else None
    async with db_provider.session() as session:
        engine = authz_runtime.build_engine(session)
        decision = await engine.evaluate(
            AuthzRequest(
                principal=principal,
                app_slug=IP_APP_SLUG,
                action=permission.value,
                tenant_id=canonical_tenant_id,
                client_ip=client_ip,
            )
        )
    return bool(decision.is_allowed)


async def resolve_has_raw_records_read(
    request: Request,
    identity: Annotated[IdentityContext, Depends(require_tenant_member)],
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
) -> bool:
    """FastAPI dependency returning whether the caller may inspect raw wire headers, bodies, and L2 replicas."""
    return await evaluate_ip_permission(
        request,
        identity,
        effective_tenant_id,
        IpPermission.IP_RECORDS_RAW_READ,
    )


async def resolve_has_canonical_records_read(
    request: Request,
    identity: Annotated[IdentityContext, Depends(require_tenant_member)],
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
) -> bool:
    """FastAPI dependency returning whether the caller may inspect L3 normalized canonical records."""
    return await evaluate_ip_permission(
        request,
        identity,
        effective_tenant_id,
        IpPermission.IP_RECORDS_CANONICAL_READ,
    )


require_raw_records_read = require_ip_permission(IpPermission.IP_RECORDS_RAW_READ)
require_canonical_records_read = require_ip_permission(IpPermission.IP_RECORDS_CANONICAL_READ)
require_traces_read = require_ip_permission(IpPermission.IP_TRACES_READ)
require_flows_read = require_ip_permission(IpPermission.IP_FLOWS_READ)
require_flows_write = require_ip_permission(IpPermission.IP_FLOWS_WRITE)
require_sync_trigger = require_ip_permission(IpPermission.IP_SYNC_TRIGGER)


def get_catalog_registry(request: Request) -> CatalogRegistryPort:
    """Resolves a CatalogRegistryPort configured according to IP engine settings."""
    return _get_api_provider(request).get_catalog_registry()


def get_connectors(
    registry: Annotated[CatalogRegistryPort, Depends(get_catalog_registry)],
) -> Mapping[str, ConnectorPort]:
    """Resolves a Mapping[str, ConnectorPort] backed by CatalogRegistryPort."""
    return CatalogConnectorMapping(registry)


def get_cipher(request: Request) -> CipherPort:
    """Resolves the platform CipherPort."""
    return _get_api_provider(request).get_cipher()


def get_tiered_storage(request: Request) -> TieredStoragePort:
    """Resolves the TieredStoragePort backed by platform S3 PayloadStoragePort."""
    return _get_api_provider(request).get_tiered_storage()


def get_inbound_verifier(request: Request) -> InboundVerifierPort:
    """Resolves the InboundVerifierPort for L1 push webhook verification."""
    return _get_api_provider(request).get_inbound_verifier()


def get_inbound_decoder(request: Request) -> InboundPayloadDecoderPort:
    """Resolves the InboundPayloadDecoderPort for L1 push webhook payload decoding."""
    return _get_api_provider(request).get_inbound_decoder()


def get_inbound_ack(request: Request) -> InboundAckPort:
    """Resolves the InboundAckPort for L1 push webhook acknowledgments."""
    return _get_api_provider(request).get_inbound_ack()


def get_token_refresh_lock(request: Request) -> TokenRefreshLockPort:
    """Resolves the TokenRefreshLockPort from application state."""
    state = request.app.state
    try:
        lock: TokenRefreshLockPort | None = state.ip_token_refresh_lock
    except AttributeError:
        lock = None
    if lock is None:
        try:
            db_router: DatabaseRouterPort | None = state.db_router
        except AttributeError:
            db_router = None
        lock = _get_api_provider(request).create_token_refresh_lock(db_router=db_router)
        state.ip_token_refresh_lock = lock
    return lock


def get_token_refresher(request: Request) -> OAuth2TokenRefresherPort:
    """Resolves the OAuth2TokenRefresherPort configured with IP settings from application state."""
    state = request.app.state
    try:
        refresher: OAuth2TokenRefresherPort | None = state.ip_token_refresher
    except AttributeError:
        refresher = None
    if refresher is None:
        refresher = _get_api_provider(request).create_token_refresher()
        state.ip_token_refresher = refresher
    return refresher


def get_token_manager(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    cipher: Annotated[CipherPort, Depends(get_cipher)],
    token_refresher: Annotated[OAuth2TokenRefresherPort, Depends(get_token_refresher)],
    lock_port: Annotated[TokenRefreshLockPort, Depends(get_token_refresh_lock)],
) -> TokenManagerService:
    """Resolves the configured TokenManagerService for OAuth2 token freshness across IP operations."""
    return TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        token_refresher=token_refresher,
        lock_port=lock_port,
    )


def get_list_connection_entities_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> ListConnectionEntitiesUseCase:
    """Resolves ListConnectionEntitiesUseCase hydrated with Data Plane watermarks."""
    return ListConnectionEntitiesUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_add_connection_entity_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> AddConnectionEntityUseCase:
    """Resolves AddConnectionEntityUseCase bound to Control Plane UoW and Data Plane hydration."""
    return AddConnectionEntityUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_update_connection_entity_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> UpdateConnectionEntityUseCase:
    """Resolves UpdateConnectionEntityUseCase bound to Control Plane UoW and Data Plane hydration."""
    return UpdateConnectionEntityUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_remove_connection_entity_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> RemoveConnectionEntityUseCase:
    """Resolves RemoveConnectionEntityUseCase with Data Plane active-run guard."""
    return RemoveConnectionEntityUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_reset_connection_entity_checkpoint_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> ResetConnectionEntityCheckpointUseCase:
    """Resolves ResetConnectionEntityCheckpointUseCase targeting Data Plane sync watermarks."""
    return ResetConnectionEntityCheckpointUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_discover_catalog_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    cipher: Annotated[CipherPort, Depends(get_cipher)],
    connectors: Annotated[Mapping[str, ConnectorPort], Depends(get_connectors)],
    token_manager: Annotated[TokenManagerService, Depends(get_token_manager)],
    normalizer_registry: Annotated[StreamNormalizerRegistryPort, Depends(get_normalizer_registry)],
) -> DiscoverCatalogUseCase:
    """Resolves DiscoverCatalogUseCase bound to request-scoped Control Plane dependencies."""
    return DiscoverCatalogUseCase(
        uow=cp_uow,
        cipher=cipher,
        connectors=connectors,
        token_manager=token_manager,
        normalizer_registry=normalizer_registry,
    )


def get_trigger_sync_run_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> TriggerSyncRunUseCase:
    """Resolves TriggerSyncRunUseCase queuing runs strictly in the Tenant Data Plane."""
    return TriggerSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_list_sync_runs_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> ListSyncRunsUseCase:
    """Resolves ListSyncRunsUseCase reading runs from the Tenant Data Plane."""
    return ListSyncRunsUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_get_sync_run_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> GetSyncRunUseCase:
    """Resolves GetSyncRunUseCase reading a run from the Tenant Data Plane."""
    return GetSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_cancel_sync_run_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> CancelSyncRunUseCase:
    """Resolves CancelSyncRunUseCase cancelling active Data Plane runs."""
    return CancelSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
    )


def get_receive_push_executor_factory(
    tiered_storage: Annotated[TieredStoragePort, Depends(get_tiered_storage)],
    verifier: Annotated[InboundVerifierPort, Depends(get_inbound_verifier)],
    decoder: Annotated[InboundPayloadDecoderPort, Depends(get_inbound_decoder)],
    ack: Annotated[InboundAckPort, Depends(get_inbound_ack)],
) -> ReceivePushExecutorFactory:
    """Resolves a factory creating ReceivePushExecutorPort instances for Data Plane UoWs."""

    def _create_push_executor(dp_uow: IpDataPlaneUnitOfWorkPort) -> ReceivePushExecutorPort:
        return ReceivePushUseCase(
            uow=dp_uow,
            tiered_storage=tiered_storage,
            verifier=verifier,
            decoder=decoder,
            ack=ack,
        )

    return _create_push_executor


def get_ingest_connection_webhook_use_case(
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    push_executor_factory: Annotated[
        ReceivePushExecutorFactory, Depends(get_receive_push_executor_factory)
    ],
) -> IngestConnectionWebhookUseCase:
    """Resolves IngestConnectionWebhookUseCase orchestrating L1 webhook ingestion."""
    return IngestConnectionWebhookUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
        push_executor_factory=push_executor_factory,
    )


def get_normalizer_registry(request: Request) -> StreamNormalizerRegistryPort:
    """Provides the app-scoped StreamNormalizerRegistryPort from application state."""
    state = request.app.state
    try:
        registry: StreamNormalizerRegistryPort | None = state.ip_normalizer_registry
    except AttributeError:
        registry = None
    if registry is None:
        registry = _get_api_provider(request).create_normalizer_registry()
        state.ip_normalizer_registry = registry
    return registry


def get_stitch_catalog_registry(request: Request) -> StitchCatalogRegistryPort:
    """Provides the app-scoped StitchCatalogRegistryPort from application state."""
    state = request.app.state
    try:
        registry: StitchCatalogRegistryPort | None = state.ip_stitch_catalog
    except AttributeError:
        registry = None
    if registry is None:
        catalog = _get_api_provider(request).create_stitch_catalog_registry()
        state.ip_stitch_catalog = catalog
        return catalog
    return registry


def get_workflow_definition_registry(request: Request) -> WorkflowDefinitionRegistryPort:
    """Provides the app-scoped WorkflowDefinitionRegistryPort from application state."""
    state = request.app.state
    try:
        registry: WorkflowDefinitionRegistryPort | None = state.ip_workflow_definitions
    except AttributeError:
        registry = None
    if registry is None:
        registry = _get_api_provider(request).create_workflow_definition_registry()
        state.ip_workflow_definitions = registry
    return registry


def get_handler_registry(request: Request) -> HandlerRegistryPort:
    """Provides the app-scoped HandlerRegistryPort from application state."""
    state = request.app.state
    try:
        registry: HandlerRegistryPort | None = state.ip_handler_registry
    except AttributeError:
        registry = None
    if registry is None:
        registry = _get_api_provider(request).create_handler_registry()
        state.ip_handler_registry = registry
    return registry


def get_blueprint_registry(request: Request) -> BlueprintRegistryPort:
    """Provides the app-scoped BlueprintRegistryPort from application state."""
    state = request.app.state
    try:
        registry: BlueprintRegistryPort | None = state.ip_blueprint_registry
    except AttributeError:
        registry = None
    if registry is None:
        registry = _get_api_provider(request).create_blueprint_registry()
        state.ip_blueprint_registry = registry
    return registry


def get_stitch_shard_gateway(
    request: Request,
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    stitch_catalog: Annotated[StitchCatalogRegistryPort, Depends(get_stitch_catalog_registry)],
    definition_registry: Annotated[
        WorkflowDefinitionRegistryPort, Depends(get_workflow_definition_registry)
    ],
) -> StitchShardGatewayPort:
    """Provides a shard-aware gateway for dispatching canonical events and querying Stitch runs."""
    db_router: DatabaseRouterPort = request.app.state.db_router
    return _get_api_provider(request).create_stitch_shard_gateway(
        db_router=db_router,
        dp_uow_provider=dp_uow_provider,
        stitch_catalog=stitch_catalog,
        definition_registry=definition_registry,
    )


async def get_diagnostic_stitch_shard_gateway(
    request: Request,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    definition_registry: Annotated[
        WorkflowDefinitionRegistryPort, Depends(get_workflow_definition_registry)
    ],
) -> StitchShardGatewayPort:
    """Provides a shard gateway hydrated from Control Plane Stitches for diagnostic dispatch."""
    api_provider = _get_api_provider(request)
    diagnostic_catalog = api_provider.create_stitch_catalog_registry()
    for existing in diagnostic_catalog.list_stitches(tenant_id=effective_tenant_id):
        diagnostic_catalog.unregister_stitch(
            tenant_id=effective_tenant_id,
            stitch_id=existing.id,
        )
    async with uow:
        stitches = await uow.stitches.list_by_tenant(tenant_id=effective_tenant_id)
    for stitch in stitches:
        diagnostic_catalog.register_stitch(stitch)

    db_router: DatabaseRouterPort = request.app.state.db_router
    return api_provider.create_stitch_shard_gateway(
        db_router=db_router,
        dp_uow_provider=dp_uow_provider,
        stitch_catalog=diagnostic_catalog,
        definition_registry=definition_registry,
    )


def get_ip_stage_replay_processors(
    request: Request,
) -> Mapping[PipelineStage, StageReplayProcessorPort]:
    """Assembles the isolated StageReplayProcessorPort strategies for inbound replay endpoints."""
    return _get_api_provider(request).get_stage_replay_processors()


def get_columnar_batch_processor(
    request: Request,
) -> ColumnarBatchProcessorPort:
    """Resolves the ColumnarBatchProcessorPort from the IP API Provider."""
    return _get_api_provider(request).get_columnar_batch_processor()


def get_interval_rollup_repository(
    request: Request,
) -> IntervalRollupRepositoryPort:
    """Resolves the IntervalRollupRepositoryPort from the IP API Provider."""
    state = request.app.state
    try:
        repo: IntervalRollupRepositoryPort | None = state.ip_interval_rollup_repository
    except AttributeError:
        repo = None
    if repo is None:
        repo = _get_api_provider(request).get_interval_rollup_repository()
        state.ip_interval_rollup_repository = repo
    return repo


def get_olap_client(request: Request) -> OlapClientPort:
    """Resolves OlapClientPort from application state or OlapProvider."""
    try:
        client: OlapClientPort | None = request.app.state.olap_client
    except AttributeError:
        client = None
    if client is None:
        client = OlapProvider.create_client()
        request.app.state.olap_client = client
    return client


def get_payload_storage(request: Request) -> PayloadStoragePort:
    """Resolves PayloadStoragePort from application state or centralized PlatformStorageSettings."""
    try:
        storage: PayloadStoragePort | None = request.app.state.payload_storage
    except AttributeError:
        storage = None
    if storage is None:
        storage = StorageProvider.from_settings(PlatformStorageSettings())
        request.app.state.payload_storage = storage
    return storage


__all__ = [
    "enforce_ip_permission",
    "evaluate_ip_permission",
    "get_add_connection_entity_use_case",
    "get_cancel_sync_run_use_case",
    "get_catalog_registry",
    "get_cipher",
    "get_columnar_batch_processor",
    "get_connectors",
    "get_diagnostic_stitch_shard_gateway",
    "get_discover_catalog_use_case",
    "get_effective_ucp_tenant_id",
    "get_get_sync_run_use_case",
    "get_handler_registry",
    "get_inbound_ack",
    "get_inbound_decoder",
    "get_inbound_verifier",
    "get_ingest_connection_webhook_use_case",
    "get_interval_rollup_repository",
    "get_ip_control_plane_uow",
    "get_ip_data_plane_uow_provider",
    "get_ip_global_session",
    "get_ip_stage_replay_processors",
    "get_list_connection_entities_use_case",
    "get_list_sync_runs_use_case",
    "get_normalizer_registry",
    "get_olap_client",
    "get_payload_storage",
    "get_receive_push_executor_factory",
    "get_remove_connection_entity_use_case",
    "get_reset_connection_entity_checkpoint_use_case",
    "get_stitch_catalog_registry",
    "get_stitch_shard_gateway",
    "get_tenant_repository",
    "get_tiered_storage",
    "get_token_manager",
    "get_token_refresh_lock",
    "get_token_refresher",
    "get_trigger_sync_run_use_case",
    "get_update_connection_entity_use_case",
    "get_workflow_definition_registry",
    "require_canonical_records_read",
    "require_flows_read",
    "require_flows_write",
    "require_ip_permission",
    "require_raw_records_read",
    "require_sync_trigger",
    "require_tenant_member",
    "require_traces_read",
    "resolve_has_canonical_records_read",
    "resolve_has_raw_records_read",
    "resolve_tenant_id_by_slug",
]
