"""Shared application helpers for Canonical Business JSON projection and outbound batch loading."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.utils import generate_id

from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.domain.canonical import (
    CanonicalMappedDocument,
    CanonicalMapperRegistry,
    MapperNotRegistered,
)
from edi.domain.constants import CANONICAL_SCHEMA_VERSION
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import TraceNotFoundError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import MessageStatus, OutboundPayloadFormat
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

__all__ = [
    "CanonicalProjectionContext",
    "load_outbound_source_batch",
    "project_canonical_business_json",
]


@dataclass(frozen=True, kw_only=True)
class CanonicalProjectionContext:
    """Lineage and routing context shared when projecting an EDI AST doc to BusinessJson."""

    tenant_id: str
    trace_id: str
    direction: EdiDirection
    doc_index: int
    standard: str
    transaction_type: str
    standard_version: str | None = None
    trading_partner_id: str | None = None
    partner_account_id: str | None = None
    account_id: str | None = None
    account_name: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    routing_metadata: JsonValue | None = None
    log_prefix: str = "compute_transform"


async def project_canonical_business_json(
    *,
    uow: DataPlaneUnitOfWorkPort,
    canonical_registry: CanonicalMapperRegistry,
    extractor: MetadataExtractorService,
    ctx: CanonicalProjectionContext,
    ast_dict: JsonDict,
) -> None:
    """Project a single parsed Bots AST dict into a persisted `BusinessJson` row if supported."""
    map_res = canonical_registry.map_to_business_json(
        ctx.standard,
        ctx.transaction_type,
        ast_dict,
        standard_version=ctx.standard_version,
    )
    if map_res.is_err:
        err = map_res.unwrap_err()
        logger.error(
            "canonical_projection.failed",
            stage=ctx.log_prefix,
            trace_id=ctx.trace_id,
            doc_index=ctx.doc_index,
            transaction_type=ctx.transaction_type,
            error_code=err.code.value,
            reason=err.message,
        )
        failed_meta: JsonDict = {}
        if isinstance(ctx.routing_metadata, dict):
            failed_meta["_routing"] = dict(ctx.routing_metadata)
        await uow.business_jsons.save(
            BusinessJson(
                id=generate_id(DomainIdPrefix.BUSINESS_JSON.value),
                trace_id=ctx.trace_id,
                tenant_id=ctx.tenant_id,
                direction=ctx.direction,
                doc_index=ctx.doc_index,
                document_type="unknown",
                schema_version=CANONICAL_SCHEMA_VERSION,
                trading_partner_id=ctx.trading_partner_id,
                partner_account_id=ctx.partner_account_id,
                account_id=ctx.account_id,
                account_name=ctx.account_name,
                transaction_type=ctx.transaction_type,
                standard=ctx.standard,
                business_metadata=failed_meta,
                payload={},
                status=MessageStatus.FAILED,
                status_message=err.message[:255],
                error_code=err.code.value,
                error_details=dict(err.details),
                replay_count=ctx.replay_count,
                parent_trace_id=ctx.parent_trace_id,
                original_trace_id=ctx.original_trace_id or ctx.trace_id,
            )
        )
        return

    outcome = map_res.unwrap()
    if isinstance(outcome, MapperNotRegistered):
        return
    if isinstance(outcome, CanonicalMappedDocument):
        search_meta = extractor.extract_from_mapped_document(outcome)
        if isinstance(ctx.routing_metadata, dict):
            search_meta["_routing"] = dict(ctx.routing_metadata)
        await uow.business_jsons.save(
            BusinessJson(
                id=generate_id(DomainIdPrefix.BUSINESS_JSON.value),
                trace_id=ctx.trace_id,
                tenant_id=ctx.tenant_id,
                direction=ctx.direction,
                doc_index=ctx.doc_index,
                document_type=outcome.document_type,
                schema_version=outcome.schema_version,
                trading_partner_id=ctx.trading_partner_id,
                partner_account_id=ctx.partner_account_id,
                account_id=ctx.account_id,
                account_name=ctx.account_name,
                transaction_type=outcome.transaction_type,
                standard=outcome.standard.value,
                business_metadata=search_meta,
                payload=outcome.payload,
                status=MessageStatus.PARSED,
                replay_count=ctx.replay_count,
                parent_trace_id=ctx.parent_trace_id,
                original_trace_id=ctx.original_trace_id or ctx.trace_id,
            )
        )


async def load_outbound_source_batch(
    uow: DataPlaneUnitOfWorkPort,
    trace_id: str,
    *,
    source_format: str | None,
) -> tuple[list[BusinessJson], list[EdiJson], str]:
    """Load persisted `1 row = 1 doc` outbound source batch according to `source_format`."""
    if source_format == OutboundPayloadFormat.BUSINESS_JSON.value:
        biz_rows = await uow.business_jsons.get_by_trace_id(trace_id)
        if not biz_rows:
            raise TraceNotFoundError(trace_id)
        return biz_rows, [], OutboundPayloadFormat.BUSINESS_JSON.value

    edi_rows = await uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id)
    if edi_rows:
        return [], edi_rows, OutboundPayloadFormat.EDI_JSON.value

    if source_format is None:
        biz_rows = await uow.business_jsons.get_by_trace_id(trace_id)
        if biz_rows:
            return biz_rows, [], OutboundPayloadFormat.BUSINESS_JSON.value

    raise TraceNotFoundError(trace_id)
