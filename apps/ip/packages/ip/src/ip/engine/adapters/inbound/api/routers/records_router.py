"""Inbound HTTP router for inspecting Layer 1, Layer 2, Layer 3, Outbound, and GEM records with RBAC."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Response, status
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_data_plane_uow_provider,
    get_tiered_storage,
    require_canonical_records_read,
    require_raw_records_read,
    resolve_has_raw_records_read,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import ApiErrorHttpResponse, from_ip_error
from ip.engine.adapters.inbound.api.dtos.trace_dtos import (
    GlobalEntityMapHttpResponse,
    InboundRecordHttpResponse,
    NormalizedRecordHttpResponse,
    OutboundRecordHttpResponse,
    ReplicaRecordHttpResponse,
    map_gem_dto_to_http,
    map_inbound_record_to_http,
    map_normalized_record_to_http,
    map_outbound_record_to_http,
    map_replica_record_to_http,
)
from ip.engine.application.use_cases.gem.gem_crosswalk_use_cases import (
    ListGemEntriesQuery,
    ListGemEntriesUseCase,
)
from ip.engine.application.use_cases.records import (
    GetInboundRecordQuery,
    GetInboundRecordUseCase,
    GetNormalizedRecordQuery,
    GetNormalizedRecordUseCase,
    GetOutboundRecordQuery,
    GetOutboundRecordUseCase,
    GetReplicaRecordQuery,
    GetReplicaRecordUseCase,
    ListInboundRecordsQuery,
    ListInboundRecordsUseCase,
    ListNormalizedRecordsQuery,
    ListNormalizedRecordsUseCase,
    ListOutboundRecordsQuery,
    ListOutboundRecordsUseCase,
    ListReplicaRecordsQuery,
    ListReplicaRecordsUseCase,
)
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/records",
    tags=["Integration Platform - Records & GEM"],
)


@router.get(
    "/normalized",
    response_model=list[NormalizedRecordHttpResponse],
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def list_normalized_records(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_canonical_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    connection_id: Annotated[
        str | None, Query(description="Filter by source connection ID")
    ] = None,
    canonical_type: Annotated[
        str | None, Query(description="Filter by canonical entity type")
    ] = None,
    trace_id: Annotated[
        str | None, Query(description="Filter by trace ID (targeted via normalization_ledger)")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[NormalizedRecordHttpResponse] | Response:
    """Lists Layer 3 Normalized canonical records."""
    _ = context
    log = logger.bind(
        tenant_id=effective_tenant_id,
        connection_id=connection_id,
        canonical_type=canonical_type,
        trace_id=trace_id,
        limit=limit,
        offset=offset,
    )
    log.info("ip_list_normalized_records_http.received")

    use_case = ListNormalizedRecordsUseCase(uow_provider=uow_provider)
    result = await use_case.execute(
        ListNormalizedRecordsQuery(
            tenant_id=effective_tenant_id,
            connection_id=connection_id,
            canonical_type=canonical_type,
            trace_id=trace_id,
            limit=limit,
            offset=offset,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_list_normalized_records_http.failed", error_code=err.code.value)
        return from_ip_error(err)

    records = result.unwrap()
    log.info("ip_list_normalized_records_http.completed", count=len(records))
    return [map_normalized_record_to_http(r) for r in records]


@router.get(
    "/normalized/{record_id}",
    response_model=NormalizedRecordHttpResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def get_normalized_record(
    record_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_canonical_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    canonical_type: Annotated[
        str | None, Query(description="Optional canonical entity type hint for O(1) table lookup")
    ] = None,
) -> NormalizedRecordHttpResponse | Response:
    """Retrieves a single Layer 3 Normalized canonical record by ID."""
    _ = context
    log = logger.bind(
        tenant_id=effective_tenant_id,
        record_id=record_id,
        canonical_type=canonical_type,
    )
    use_case = GetNormalizedRecordUseCase(uow_provider=uow_provider)
    result = await use_case.execute(
        GetNormalizedRecordQuery(
            tenant_id=effective_tenant_id,
            record_id=record_id,
            canonical_type=canonical_type,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_get_normalized_record_http.failed", error_code=err.code.value)
        return from_ip_error(err)
    return map_normalized_record_to_http(result.unwrap())


@router.get(
    "/gem",
    response_model=list[GlobalEntityMapHttpResponse],
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def list_gem_records(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_canonical_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    source_connection_id: Annotated[
        str | None, Query(description="Filter by source connection ID")
    ] = None,
    entity_domain: Annotated[str | None, Query(description="Filter by entity domain")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[GlobalEntityMapHttpResponse] | Response:
    """Lists Global Entity Map (GEM) identity crosswalk records."""
    _ = context
    log = logger.bind(
        tenant_id=effective_tenant_id,
        source_connection_id=source_connection_id,
        entity_domain=entity_domain,
        limit=limit,
        offset=offset,
    )
    log.info("ip_list_gem_records_http.received")

    use_case = ListGemEntriesUseCase(uow_provider=uow_provider)
    result = await use_case.execute(
        ListGemEntriesQuery(
            tenant_id=effective_tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_connection_id,
            limit=limit,
            offset=offset,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_list_gem_records_http.failed", error_code=err.code.value)
        return from_ip_error(err)

    entries = result.unwrap()
    log.info("ip_list_gem_records_http.completed", count=len(entries))
    return [map_gem_dto_to_http(e) for e in entries]


@router.get(
    "/replica",
    response_model=list[ReplicaRecordHttpResponse],
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def list_replica_records(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_raw_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    connection_id: Annotated[str | None, Query(description="Filter by connection ID")] = None,
    stream: Annotated[str | None, Query(description="Filter by stream name")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ReplicaRecordHttpResponse] | Response:
    """Lists Layer 2 Universal Replica records (requires ip:records:raw:read)."""
    _ = context
    log = logger.bind(
        tenant_id=effective_tenant_id,
        connection_id=connection_id,
        stream=stream,
        limit=limit,
        offset=offset,
    )
    log.info("ip_list_replica_records_http.received")

    use_case = ListReplicaRecordsUseCase(uow_provider=uow_provider)
    result = await use_case.execute(
        ListReplicaRecordsQuery(
            tenant_id=effective_tenant_id,
            connection_id=connection_id,
            stream=stream,
            limit=limit,
            offset=offset,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_list_replica_records_http.failed", error_code=err.code.value)
        return from_ip_error(err)

    records = result.unwrap()
    log.info("ip_list_replica_records_http.completed", count=len(records))
    return [map_replica_record_to_http(r) for r in records]


@router.get(
    "/replica/{record_id}",
    response_model=ReplicaRecordHttpResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def get_replica_record(
    record_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_raw_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> ReplicaRecordHttpResponse | Response:
    """Retrieves a single Layer 2 Replica record by ID (requires ip:records:raw:read)."""
    _ = context
    use_case = GetReplicaRecordUseCase(uow_provider=uow_provider)
    result = await use_case.execute(
        GetReplicaRecordQuery(tenant_id=effective_tenant_id, record_id=record_id)
    )
    if result.is_err:
        err = result.unwrap_err()
        logger.error(
            "ip_get_replica_record_http.failed",
            tenant_id=effective_tenant_id,
            record_id=record_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    return map_replica_record_to_http(result.unwrap())


@router.get(
    "/inbound",
    response_model=list[InboundRecordHttpResponse],
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def list_inbound_records(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_raw_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    tiered_storage: Annotated[TieredStoragePort, Depends(get_tiered_storage)],
    connection_id: Annotated[str | None, Query(description="Filter by connection ID")] = None,
    stream_name: Annotated[str | None, Query(description="Filter by stream name")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    hydrate_payloads: Annotated[
        bool, Query(description="Hydrate offloaded S3 request/response bodies")
    ] = False,
) -> list[InboundRecordHttpResponse] | Response:
    """Lists Layer 1 Inbound Wire records (requires ip:records:raw:read)."""
    _ = context
    log = logger.bind(
        tenant_id=effective_tenant_id,
        connection_id=connection_id,
        stream_name=stream_name,
        limit=limit,
        offset=offset,
    )
    log.info("ip_list_inbound_records_http.received")

    use_case = ListInboundRecordsUseCase(
        uow_provider=uow_provider,
        tiered_storage=tiered_storage,
    )
    result = await use_case.execute(
        ListInboundRecordsQuery(
            tenant_id=effective_tenant_id,
            connection_id=connection_id,
            stream_name=stream_name,
            limit=limit,
            offset=offset,
            hydrate_payloads=hydrate_payloads,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_list_inbound_records_http.failed", error_code=err.code.value)
        return from_ip_error(err)

    records = result.unwrap()
    log.info("ip_list_inbound_records_http.completed", count=len(records))
    return [map_inbound_record_to_http(r, include_raw_wire=True) for r in records]


@router.get(
    "/inbound/{record_id}",
    response_model=InboundRecordHttpResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def get_inbound_record(
    record_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_raw_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    tiered_storage: Annotated[TieredStoragePort, Depends(get_tiered_storage)],
    hydrate_payloads: Annotated[
        bool, Query(description="Hydrate offloaded S3 request/response bodies")
    ] = False,
) -> InboundRecordHttpResponse | Response:
    """Retrieves a single Layer 1 Inbound wire record by ID (requires ip:records:raw:read)."""
    _ = context
    use_case = GetInboundRecordUseCase(
        uow_provider=uow_provider,
        tiered_storage=tiered_storage,
    )
    result = await use_case.execute(
        GetInboundRecordQuery(
            tenant_id=effective_tenant_id,
            record_id=record_id,
            hydrate_payloads=hydrate_payloads,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        logger.error(
            "ip_get_inbound_record_http.failed",
            tenant_id=effective_tenant_id,
            record_id=record_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    return map_inbound_record_to_http(result.unwrap(), include_raw_wire=True)


@router.get(
    "/outbound",
    response_model=list[OutboundRecordHttpResponse],
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def list_outbound_records(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_canonical_records_read)],
    can_read_raw: Annotated[bool, Depends(resolve_has_raw_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    tiered_storage: Annotated[TieredStoragePort, Depends(get_tiered_storage)],
    connection_id: Annotated[str | None, Query(description="Filter by connection ID")] = None,
    app_id: Annotated[str | None, Query(description="Filter by destination app ID")] = None,
    stream_name: Annotated[str | None, Query(description="Filter by stream name")] = None,
    record_status: Annotated[
        str | None, Query(alias="status", description="Filter by status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    hydrate_payloads: Annotated[
        bool, Query(description="Hydrate offloaded S3 payloads (requires ip:records:raw:read)")
    ] = False,
) -> list[OutboundRecordHttpResponse] | Response:
    """Lists Layer 5 Outbound Delivery records with fail-closed raw wire redaction."""
    _ = context
    effective_hydrate = hydrate_payloads and can_read_raw
    log = logger.bind(
        tenant_id=effective_tenant_id,
        connection_id=connection_id,
        app_id=app_id,
        stream_name=stream_name,
        record_status=record_status,
        limit=limit,
        offset=offset,
        can_read_raw=can_read_raw,
    )
    log.info("ip_list_outbound_records_http.received")

    use_case = ListOutboundRecordsUseCase(
        uow_provider=uow_provider,
        tiered_storage=tiered_storage,
    )
    result = await use_case.execute(
        ListOutboundRecordsQuery(
            tenant_id=effective_tenant_id,
            connection_id=connection_id,
            app_id=app_id,
            stream_name=stream_name,
            status=record_status,
            limit=limit,
            offset=offset,
            hydrate_payloads=effective_hydrate,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_list_outbound_records_http.failed", error_code=err.code.value)
        return from_ip_error(err)

    records = result.unwrap()
    log.info("ip_list_outbound_records_http.completed", count=len(records))
    return [map_outbound_record_to_http(r, include_raw_wire=can_read_raw) for r in records]


@router.get(
    "/outbound/{record_id}",
    response_model=OutboundRecordHttpResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def get_outbound_record(
    record_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_canonical_records_read)],
    can_read_raw: Annotated[bool, Depends(resolve_has_raw_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    tiered_storage: Annotated[TieredStoragePort, Depends(get_tiered_storage)],
    hydrate_payloads: Annotated[
        bool, Query(description="Hydrate offloaded S3 payloads (requires ip:records:raw:read)")
    ] = False,
) -> OutboundRecordHttpResponse | Response:
    """Retrieves a single Layer 5 Outbound delivery record by ID with raw wire redaction."""
    _ = context
    use_case = GetOutboundRecordUseCase(
        uow_provider=uow_provider,
        tiered_storage=tiered_storage,
    )
    result = await use_case.execute(
        GetOutboundRecordQuery(
            tenant_id=effective_tenant_id,
            record_id=record_id,
            hydrate_payloads=hydrate_payloads and can_read_raw,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        logger.error(
            "ip_get_outbound_record_http.failed",
            tenant_id=effective_tenant_id,
            record_id=record_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    return map_outbound_record_to_http(result.unwrap(), include_raw_wire=can_read_raw)
