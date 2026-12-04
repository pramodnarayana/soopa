"""Shared Stitch reference and built-in handler invariant validators."""

from __future__ import annotations

from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.constants import BUILT_IN_MAPPED_DELIVERY_HANDLER_ID
from ip.engine.domain.exceptions import (
    ConnectionNotFoundError,
    IpError,
    IpErrorCode,
    MappingSpecNotFoundError,
    Result,
)
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort


def validate_built_in_mapped_delivery_requirements(
    *,
    target_workflow_id: str,
    target_connection_id: str | None,
    mapping_spec_id: str | None,
) -> Result[None, IpError]:
    """Enforces required target connection and MappingSpec for `ip.deliver_mapped_record`."""
    if target_workflow_id != BUILT_IN_MAPPED_DELIVERY_HANDLER_ID:
        return Result.ok(None)
    if mapping_spec_id is None:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"Built-in handler '{BUILT_IN_MAPPED_DELIVERY_HANDLER_ID}' "
                    "requires a non-empty mapping_spec_id."
                ),
                http_status=422,
                details={"target_workflow_id": target_workflow_id},
            )
        )
    if target_connection_id is None:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"Built-in handler '{BUILT_IN_MAPPED_DELIVERY_HANDLER_ID}' "
                    "requires a non-empty target_connection_id."
                ),
                http_status=422,
                details={"target_workflow_id": target_workflow_id},
            )
        )
    return Result.ok(None)


async def validate_target_connection_in_uow(
    uow: IpControlPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    target_connection_id: str,
) -> Result[None, IpError]:
    """Verifies a Stitch's target connection exists for the tenant and is ACTIVE."""
    conn = await uow.connections.get_by_id(target_connection_id)
    if conn is None or conn.tenant_id != tenant_id:
        return Result.err(ConnectionNotFoundError.for_id(target_connection_id))
    if conn.status != ConnectionStatus.ACTIVE:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"Target connection '{target_connection_id}' is not ACTIVE "
                    f"(current status: {conn.status.value})."
                ),
                http_status=422,
                details={
                    "target_connection_id": target_connection_id,
                    "status": conn.status.value,
                },
            )
        )
    return Result.ok(None)


async def validate_mapping_spec_in_uow(
    uow: IpControlPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    mapping_spec_id: str,
    canonical_event_type: str,
    target_connection_id: str | None,
) -> Result[None, IpError]:
    """Verifies a Stitch's MappingSpec exists, is active, and matches event/target connection."""
    spec = await uow.mapping_specs.get_by_id(
        tenant_id=tenant_id,
        mapping_spec_id=mapping_spec_id,
    )
    if spec is None:
        return Result.err(MappingSpecNotFoundError.for_id(mapping_spec_id))
    if not spec.is_active:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=f"MappingSpec '{mapping_spec_id}' is not active.",
                http_status=422,
                details={"mapping_spec_id": mapping_spec_id},
            )
        )
    if target_connection_id is not None and spec.target_connection_id != target_connection_id:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"MappingSpec '{mapping_spec_id}' targets connection "
                    f"'{spec.target_connection_id}', not '{target_connection_id}'."
                ),
                http_status=422,
                details={
                    "mapping_spec_id": mapping_spec_id,
                    "spec_target_connection_id": spec.target_connection_id,
                    "stitch_target_connection_id": target_connection_id,
                },
            )
        )
    if spec.source_type != canonical_event_type:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"MappingSpec '{mapping_spec_id}' source_type '{spec.source_type}' "
                    f"does not match Stitch canonical_event_type '{canonical_event_type}'."
                ),
                http_status=422,
                details={
                    "mapping_spec_id": mapping_spec_id,
                    "spec_source_type": spec.source_type,
                    "canonical_event_type": canonical_event_type,
                },
            )
        )
    return Result.ok(None)


__all__ = [
    "validate_built_in_mapped_delivery_requirements",
    "validate_mapping_spec_in_uow",
    "validate_target_connection_in_uow",
]
