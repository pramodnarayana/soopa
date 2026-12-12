"""Inbound HTTP router for Integration Platform Stage Replay."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    enforce_ip_permission,
    get_effective_ucp_tenant_id,
    get_ip_data_plane_uow_provider,
    get_ip_stage_replay_processors,
    require_flows_write,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import (
    ApiErrorHttpResponse,
    from_ip_error,
)
from ip.engine.adapters.inbound.api.dtos.replay_dtos import (
    BulkReplayHttpRequest,
    BulkReplayHttpResponse,
    ModifyAndReplayHttpRequest,
    ReplayStageHttpRequest,
    ReplayStageHttpResponse,
    map_bulk_replay_result_to_http,
    map_replay_result_to_http,
)
from ip.engine.application.use_cases.replay.bulk_replay_stage_use_case import (
    BulkReplayStageCommand,
    BulkReplayStageUseCase,
)
from ip.engine.application.use_cases.replay.modify_and_replay_use_case import (
    ModifyAndReplayCommand,
    ModifyAndReplayUseCase,
)
from ip.engine.application.use_cases.replay.replay_stage_use_case import (
    ReplayStage,
    ReplayStageCommand,
    ReplayStageUseCase,
)
from ip.engine.application.use_cases.replay.stage_replay_processor import StageReplayProcessorPort
from ip.engine.domain.authorization import IpPermission
from ip.engine.domain.enums import PipelineStage
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/traces",
    tags=["Integration Platform - Stage Replay"],
)


_REPLAY_STAGE_REQUIRED_PERMISSION: Mapping[ReplayStage, IpPermission] = {
    ReplayStage.RETRY_INGEST: IpPermission.IP_RECORDS_RAW_READ,
    ReplayStage.RETRY_NORMALIZE: IpPermission.IP_RECORDS_RAW_READ,
    ReplayStage.RETRY_STITCH: IpPermission.IP_RECORDS_CANONICAL_READ,
    ReplayStage.RETRY_DELIVER: IpPermission.IP_RECORDS_RAW_READ,
}


async def _enforce_replay_stage_permission(
    *,
    request: Request,
    identity: IdentityContext,
    effective_tenant_id: str,
    stage: ReplayStage,
) -> None:
    """Enforces fail-closed stage-specific record read RBAC prior to replay execution."""
    required_permission = _REPLAY_STAGE_REQUIRED_PERMISSION.get(stage)
    if required_permission is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "IP_REPLAY_STAGE_FORBIDDEN",
                "message": f"Replay stage '{stage.value}' is not authorized.",
            },
        )
    await enforce_ip_permission(
        request=request,
        identity=identity,
        canonical_tenant_id=effective_tenant_id,
        permission=required_permission,
    )


@router.post(
    "/bulk-replay",
    response_model=BulkReplayHttpResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_202_ACCEPTED,
)
async def bulk_replay_stages(
    http_request: Request,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    request: BulkReplayHttpRequest,
    context: Annotated[IdentityContext, Depends(require_flows_write)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    stage_processors: Annotated[
        Mapping[PipelineStage, StageReplayProcessorPort],
        Depends(get_ip_stage_replay_processors),
    ],
) -> BulkReplayHttpResponse | Response:
    """Bulk-replays up to 100 traces from the requested pipeline stage."""
    actor = context.subject or "USER"
    await _enforce_replay_stage_permission(
        request=http_request,
        identity=context,
        effective_tenant_id=effective_tenant_id,
        stage=request.stage,
    )
    log = logger.bind(
        tenant_id=effective_tenant_id,
        stage=request.stage.value,
        requested_count=len(request.trace_ids),
        actor=actor,
    )
    log.info("ip_bulk_replay_stages.received")

    use_case = BulkReplayStageUseCase(
        uow_provider=uow_provider,
        stage_processors=stage_processors,
    )
    result = await use_case.execute(
        BulkReplayStageCommand(
            tenant_id=effective_tenant_id,
            trace_ids=tuple(request.trace_ids),
            stage=request.stage,
            actor=actor,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_bulk_replay_stages.failed", error_code=err.code.value)
        return from_ip_error(err)

    dto = result.unwrap()
    log.info(
        "ip_bulk_replay_stages.accepted",
        replayed_count=dto.replayed_count,
        failed_count=len(dto.failed_items),
    )
    return map_bulk_replay_result_to_http(dto)


@router.post(
    "/{trace_id}/replay",
    response_model=ReplayStageHttpResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
        status.HTTP_409_CONFLICT: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_202_ACCEPTED,
)
async def replay_stage(
    trace_id: str,
    http_request: Request,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    request: ReplayStageHttpRequest,
    context: Annotated[IdentityContext, Depends(require_flows_write)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    stage_processors: Annotated[
        Mapping[PipelineStage, StageReplayProcessorPort],
        Depends(get_ip_stage_replay_processors),
    ],
) -> ReplayStageHttpResponse | Response:
    """Deterministically replays an Integration Platform trace from Ingest, Normalize, Stitch, or Deliver."""
    actor = context.subject or "USER"
    await _enforce_replay_stage_permission(
        request=http_request,
        identity=context,
        effective_tenant_id=effective_tenant_id,
        stage=request.stage,
    )
    log = logger.bind(
        tenant_id=effective_tenant_id,
        trace_id=trace_id,
        stage=request.stage.value,
        actor=actor,
    )
    log.info("ip_replay_stage.received")

    use_case = ReplayStageUseCase(
        uow_provider=uow_provider,
        stage_processors=stage_processors,
    )
    result = await use_case.execute(
        ReplayStageCommand(
            tenant_id=effective_tenant_id,
            trace_id=trace_id,
            stage=request.stage,
            actor=actor,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_replay_stage.failed", error_code=err.code.value, reason=err.message)
        return from_ip_error(err, trace_id=trace_id)

    dto = result.unwrap()
    log.info(
        "ip_replay_stage.accepted",
        new_trace_id=dto.new_trace_id,
        replay_count=dto.replay_count,
    )
    return map_replay_result_to_http(dto)


@router.post(
    "/{trace_id}/modify-and-replay",
    response_model=ReplayStageHttpResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ApiErrorHttpResponse},
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
        status.HTTP_409_CONFLICT: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_202_ACCEPTED,
)
async def modify_and_replay_stage(
    trace_id: str,
    http_request: Request,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    request: ModifyAndReplayHttpRequest,
    context: Annotated[IdentityContext, Depends(require_flows_write)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    stage_processors: Annotated[
        Mapping[PipelineStage, StageReplayProcessorPort],
        Depends(get_ip_stage_replay_processors),
    ],
) -> ReplayStageHttpResponse | Response:
    """Overrides an Ingest or Stitch payload and triggers a new immutable replay trace."""
    actor = context.subject or "USER"
    await _enforce_replay_stage_permission(
        request=http_request,
        identity=context,
        effective_tenant_id=effective_tenant_id,
        stage=request.stage,
    )

    log = logger.bind(
        tenant_id=effective_tenant_id,
        trace_id=trace_id,
        stage=request.stage.value,
        actor=actor,
    )
    log.info("ip_modify_and_replay_stage.received")

    use_case = ModifyAndReplayUseCase(
        uow_provider=uow_provider,
        stage_processors=stage_processors,
    )
    result = await use_case.execute(
        ModifyAndReplayCommand(
            tenant_id=effective_tenant_id,
            trace_id=trace_id,
            stage=request.stage,
            modified_payload=request.modified_payload,
            actor=actor,
            target_record_id=request.target_record_id,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error(
            "ip_modify_and_replay_stage.failed",
            error_code=err.code.value,
            reason=err.message,
        )
        return from_ip_error(err, trace_id=trace_id)

    dto = result.unwrap()
    log.info(
        "ip_modify_and_replay_stage.accepted",
        new_trace_id=dto.new_trace_id,
        replay_count=dto.replay_count,
    )
    return map_replay_result_to_http(dto)
