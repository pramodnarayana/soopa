from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

import structlog
from seedwork import generate_id
from seedwork.domain.exceptions import Result
from seedwork.id_registry import SystemIdPrefix
from strace.domain import TraceBulkReplayResultDTO, TraceReplayResultDTO

from edi.application.use_cases.trace._stage_resolution import (
    flush_anchor_trace_events,
    resolve_stage_business_jsons,
    resolve_stage_edi_jsons,
    resolve_stage_edi_message,
)
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import EdiError, TraceNotFoundEdiError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import OutboundPayloadFormat, ReplayCheckpoint, ReplayMode
from edi.domain.transaction.record_base import EdiRecordBase
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class EdiStageReplayRequest:
    tenant_id: str
    trace_id: str
    actor: str


@dataclass(frozen=True, kw_only=True)
class EdiBulkStageReplayRequest:
    tenant_id: str
    trace_ids: tuple[str, ...]
    actor: str
    command_key: str | None = None


class EdiStageReplayProcessorPort(Protocol):
    """Polymorphic Strategy Port for EDI pipeline checkpoint replay."""

    async def replay(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
    ) -> Result[TraceReplayResultDTO, EdiError]: ...

    async def bulk_replay(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiBulkStageReplayRequest,
    ) -> Result[TraceBulkReplayResultDTO, EdiError]: ...


async def _record_standard_replay_audit(
    uow: DataPlaneUnitOfWorkPort,
    *,
    parent_anchor: EdiRecordBase | None,
    child_anchor: EdiRecordBase,
    checkpoint: ReplayCheckpoint,
    actor: str,
    parent_trace_id: str,
    new_trace_id: str,
) -> None:
    """Record parent `REPLAY_REQUESTED` and child `RECEIVED` audit events with structured metadata."""
    if parent_anchor is not None:
        parent_anchor.record_replay_requested(
            checkpoint=checkpoint,
            mode=ReplayMode.STANDARD,
            actor=actor,
            new_trace_id=new_trace_id,
        )
        await flush_anchor_trace_events(uow, parent_anchor)
    child_anchor.record_received(
        actor=actor,
        replay_mode=ReplayMode.STANDARD.value,
        checkpoint=checkpoint.value,
        parent_trace_id=parent_trace_id,
        original_trace_id=child_anchor.original_trace_id,
    )


def _to_trace_replay_result(
    cloned: EdiMessage | EdiJson | BusinessJson,
    *,
    fallback_trace_id: str,
    stage: ReplayCheckpoint,
) -> TraceReplayResultDTO:
    return TraceReplayResultDTO(
        original_trace_id=cloned.original_trace_id or fallback_trace_id,
        parent_trace_id=cloned.parent_trace_id or fallback_trace_id,
        new_trace_id=cloned.trace_id,
        stage=stage.value,
        replay_count=cloned.replay_count,
        correlation_id=cloned.correlation_id,
    )


async def _load_bulk_replay_messages(
    uow: DataPlaneUnitOfWorkPort,
    tenant_id: str,
    unique_trace_ids: tuple[str, ...],
) -> Result[Sequence[EdiMessage], EdiError]:
    originals = await uow.edi_messages.get_edi_messages_by_traces(tenant_id, unique_trace_ids)
    if len(originals) != len(unique_trace_ids):
        found_ids = {m.trace_id for m in originals}
        missing = [tid for tid in unique_trace_ids if tid not in found_ids]
        return Result.fail(TraceNotFoundEdiError.for_trace_id(missing[0]))
    return Result.ok(originals)


class TransformStageReplayProcessor:
    """Immutable replay processor for the TRANSFORM checkpoint."""

    async def replay(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        original_msg = await uow.edi_messages.get_edi_message(
            request.trace_id, tenant_id=request.tenant_id
        )
        original_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(
            request.trace_id, tenant_id=request.tenant_id
        )
        original_biz_jsons = await uow.business_jsons.get_by_trace_id(
            request.trace_id, tenant_id=request.tenant_id
        )
        original_json = original_jsons[0] if original_jsons else None
        original_biz = original_biz_jsons[0] if original_biz_jsons else None

        logger.info(
            "replay_transform.lookup",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            found_msg=original_msg is not None,
            found_json=original_json is not None,
            found_business_json=original_biz is not None,
        )

        if not original_msg and not original_json and not original_biz:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        direction = (
            original_msg.direction
            if original_msg
            else (
                original_json.direction
                if original_json
                else (original_biz.direction if original_biz else None)
            )
        )

        logger.info(
            "replay_transform.started",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            actor=request.actor,
            direction=str(direction.value) if direction else None,
        )

        if direction == EdiDirection.INBOUND:
            return await self._replay_inbound(uow, request, original_msg, original_json)
        if direction == EdiDirection.OUTBOUND:
            return await self._replay_outbound(
                uow, request, original_msg, original_jsons, original_biz_jsons
            )

        return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

    async def _replay_inbound(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
        original_msg: EdiMessage | None,
        original_json: EdiJson | None,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        _ = original_json
        source_msg = original_msg
        anchor_on_clicked = None
        if source_msg is None:
            source_msg, anchor_on_clicked = await resolve_stage_edi_message(
                uow, request.trace_id, tenant_id=request.tenant_id
            )
        if not source_msg:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))
        clicked_replay_count = (
            anchor_on_clicked.replay_count
            if anchor_on_clicked is not None
            else source_msg.replay_count
        )
        new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
        new_id = generate_id(DomainIdPrefix.EDI_MESSAGE.value)
        cloned_msg = source_msg.clone_for_transform_retry(new_id, new_trace_id)
        cloned_msg = replace(
            cloned_msg,
            parent_trace_id=request.trace_id,
            replay_count=clicked_replay_count + 1,
        )
        await _record_standard_replay_audit(
            uow,
            parent_anchor=anchor_on_clicked or source_msg,
            child_anchor=cloned_msg,
            checkpoint=ReplayCheckpoint.TRANSFORM,
            actor=request.actor,
            parent_trace_id=request.trace_id,
            new_trace_id=new_trace_id,
        )
        cloned_msg.request_transformation(
            trading_partner_id=cloned_msg.trading_partner_id,
            sender_id=cloned_msg.sender_id,
            receiver_id=cloned_msg.receiver_id,
            edi_message_id=cloned_msg.id,
        )
        await uow.edi_messages.save(cloned_msg)
        return Result.ok(
            _to_trace_replay_result(
                cloned_msg,
                fallback_trace_id=request.trace_id,
                stage=ReplayCheckpoint.TRANSFORM,
            )
        )

    async def _replay_outbound(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
        original_msg: EdiMessage | None,
        original_jsons: Sequence[EdiJson],
        original_biz_jsons: Sequence[BusinessJson],
    ) -> Result[TraceReplayResultDTO, EdiError]:
        _ = original_msg
        source_jsons = list(original_jsons)
        anchor_edi = None
        if not source_jsons:
            source_jsons, anchor_edi = await resolve_stage_edi_jsons(
                uow, request.trace_id, tenant_id=request.tenant_id
            )
        if source_jsons:
            clicked_replay_count = (
                anchor_edi.replay_count if anchor_edi is not None else source_jsons[0].replay_count
            )
            new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
            cloned_jsons: list[EdiJson] = []
            for idx, source_json in enumerate(source_jsons):
                cloned_json = source_json.clone_for_transform_retry(
                    generate_id(DomainIdPrefix.EDI_JSON.value), new_trace_id
                )
                cloned_json = replace(
                    cloned_json,
                    parent_trace_id=request.trace_id,
                    replay_count=clicked_replay_count + 1,
                )
                if idx == 0:
                    await _record_standard_replay_audit(
                        uow,
                        parent_anchor=anchor_edi or source_jsons[0],
                        child_anchor=cloned_json,
                        checkpoint=ReplayCheckpoint.TRANSFORM,
                        actor=request.actor,
                        parent_trace_id=request.trace_id,
                        new_trace_id=new_trace_id,
                    )
                    cloned_json.request_transformation(
                        trading_partner_id=cloned_json.trading_partner_id,
                        source_format=OutboundPayloadFormat.EDI_JSON.value,
                    )
                await uow.edi_jsons.save(cloned_json)
                cloned_jsons.append(cloned_json)
            return Result.ok(
                _to_trace_replay_result(
                    cloned_jsons[0],
                    fallback_trace_id=request.trace_id,
                    stage=ReplayCheckpoint.TRANSFORM,
                )
            )

        source_biz_jsons = list(original_biz_jsons)
        anchor_biz = None
        if not source_biz_jsons:
            source_biz_jsons, anchor_biz = await resolve_stage_business_jsons(
                uow, request.trace_id, tenant_id=request.tenant_id
            )
        if not source_biz_jsons:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))
        clicked_replay_count = (
            anchor_biz.replay_count if anchor_biz is not None else source_biz_jsons[0].replay_count
        )
        new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
        cloned_biz_list: list[BusinessJson] = []
        for idx, source_biz in enumerate(source_biz_jsons):
            cloned_biz = source_biz.clone_for_transform_retry(
                generate_id(DomainIdPrefix.BUSINESS_JSON.value), new_trace_id
            )
            cloned_biz = replace(
                cloned_biz,
                parent_trace_id=request.trace_id,
                replay_count=clicked_replay_count + 1,
            )
            if idx == 0:
                await _record_standard_replay_audit(
                    uow,
                    parent_anchor=anchor_biz or source_biz_jsons[0],
                    child_anchor=cloned_biz,
                    checkpoint=ReplayCheckpoint.TRANSFORM,
                    actor=request.actor,
                    parent_trace_id=request.trace_id,
                    new_trace_id=new_trace_id,
                )
                cloned_biz.request_transformation(
                    trading_partner_id=cloned_biz.trading_partner_id,
                    source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
                )
            await uow.business_jsons.save(cloned_biz)
            cloned_biz_list.append(cloned_biz)
        return Result.ok(
            _to_trace_replay_result(
                cloned_biz_list[0],
                fallback_trace_id=request.trace_id,
                stage=ReplayCheckpoint.TRANSFORM,
            )
        )

    async def bulk_replay(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiBulkStageReplayRequest,
    ) -> Result[TraceBulkReplayResultDTO, EdiError]:
        unique_trace_ids = tuple(dict.fromkeys(request.trace_ids))
        if not unique_trace_ids:
            return Result.ok(
                TraceBulkReplayResultDTO(
                    stage=ReplayCheckpoint.TRANSFORM.value,
                    replayed_count=0,
                    succeeded_trace_ids=(),
                    new_trace_ids=(),
                    failed_items=(),
                )
            )

        loaded = await _load_bulk_replay_messages(uow, request.tenant_id, unique_trace_ids)
        if loaded.is_err:
            return Result.fail(loaded.unwrap_err())
        originals = loaded.unwrap()

        logger.info(
            "bulk_replay_transform.started",
            tenant_id=request.tenant_id,
            count=len(request.trace_ids),
            actor=request.actor,
        )

        for index, original in enumerate(originals):
            idempotency_key = (
                f"{request.command_key}_{index}"
                if request.command_key
                else generate_id(SystemIdPrefix.IDEMPOTENCY)
            )
            original.prepare_bulk_transform_replay(
                actor=request.actor,
                idempotency_key=idempotency_key,
            )
            await asyncio.sleep(0)

        await uow.edi_messages.save_all(originals)
        await uow.edi_messages.increment_replay_count(request.tenant_id, unique_trace_ids)
        await uow.edi_jsons.increment_replay_count(request.tenant_id, unique_trace_ids)
        await uow.business_jsons.increment_replay_count(request.tenant_id, unique_trace_ids)
        return Result.ok(
            TraceBulkReplayResultDTO(
                stage=ReplayCheckpoint.TRANSFORM.value,
                replayed_count=len(originals),
                succeeded_trace_ids=tuple(original.trace_id for original in originals),
                new_trace_ids=(),
                failed_items=(),
            )
        )


class DeliveryStageReplayProcessor:
    """Immutable replay processor for the DELIVERY checkpoint."""

    async def replay(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        original_msg = await uow.edi_messages.get_edi_message(
            request.trace_id, tenant_id=request.tenant_id
        )
        original_json: EdiJson | None = None
        original_biz: BusinessJson | None = None
        if original_msg is None:
            original_json = await uow.edi_jsons.get_edi_json(
                request.trace_id, tenant_id=request.tenant_id
            )
            if original_json is None:
                original_biz_jsons = await uow.business_jsons.get_by_trace_id(
                    request.trace_id, tenant_id=request.tenant_id
                )
                original_biz = original_biz_jsons[0] if original_biz_jsons else None

        logger.info(
            "replay_deliver.lookup",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            found_msg=original_msg is not None,
            found_json=original_json is not None,
            found_business_json=original_biz is not None,
        )

        if not original_msg and not original_json and not original_biz:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        direction = (
            original_msg.direction
            if original_msg
            else (
                original_json.direction
                if original_json
                else (original_biz.direction if original_biz else None)
            )
        )

        logger.info(
            "replay_deliver.started",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            actor=request.actor,
            direction=str(direction.value) if direction else None,
        )

        if direction == EdiDirection.INBOUND:
            return await self._replay_inbound(uow, request)
        if direction == EdiDirection.OUTBOUND:
            return await self._replay_outbound(uow, request, original_msg)
        return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

    async def _replay_inbound(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        source_jsons, anchor_edi = await resolve_stage_edi_jsons(
            uow, request.trace_id, tenant_id=request.tenant_id
        )
        if not source_jsons:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        source_biz_jsons, _ = await resolve_stage_business_jsons(
            uow, request.trace_id, tenant_id=request.tenant_id
        )

        clicked_replay_count = (
            anchor_edi.replay_count if anchor_edi is not None else source_jsons[0].replay_count
        )
        new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
        cloned_jsons: list[EdiJson] = []
        for index, source_json in enumerate(source_jsons):
            new_id = generate_id(DomainIdPrefix.EDI_JSON.value)
            cloned_json = source_json.clone_for_delivery_retry(new_id, new_trace_id)
            cloned_json = replace(
                cloned_json,
                parent_trace_id=request.trace_id,
                replay_count=clicked_replay_count + 1,
            )
            if index == 0:
                await _record_standard_replay_audit(
                    uow,
                    parent_anchor=anchor_edi or source_jsons[0],
                    child_anchor=cloned_json,
                    checkpoint=ReplayCheckpoint.DELIVERY,
                    actor=request.actor,
                    parent_trace_id=request.trace_id,
                    new_trace_id=new_trace_id,
                )
                cloned_json.request_delivery(
                    trading_partner_id=cloned_json.trading_partner_id,
                    transaction_type=cloned_json.transaction_type,
                )
            await uow.edi_jsons.save(cloned_json)
            cloned_jsons.append(cloned_json)

        for source_biz in source_biz_jsons:
            cloned_biz = source_biz.clone_for_delivery_retry(
                generate_id(DomainIdPrefix.BUSINESS_JSON.value), new_trace_id
            )
            cloned_biz = replace(
                cloned_biz,
                parent_trace_id=request.trace_id,
                replay_count=clicked_replay_count + 1,
            )
            await uow.business_jsons.save(cloned_biz)

        return Result.ok(
            _to_trace_replay_result(
                cloned_jsons[0],
                fallback_trace_id=request.trace_id,
                stage=ReplayCheckpoint.DELIVERY,
            )
        )

    async def _replay_outbound(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
        original_msg: EdiMessage | None,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        source_msg = original_msg
        anchor_on_clicked = None
        if source_msg is None:
            source_msg, anchor_on_clicked = await resolve_stage_edi_message(
                uow, request.trace_id, tenant_id=request.tenant_id
            )
        if not source_msg:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        clicked_replay_count = (
            anchor_on_clicked.replay_count
            if anchor_on_clicked is not None
            else source_msg.replay_count
        )
        new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
        new_id = generate_id(DomainIdPrefix.EDI_MESSAGE.value)
        cloned_msg = source_msg.clone_for_delivery_retry(new_id, new_trace_id)
        cloned_msg = replace(
            cloned_msg,
            parent_trace_id=request.trace_id,
            replay_count=clicked_replay_count + 1,
        )
        await _record_standard_replay_audit(
            uow,
            parent_anchor=anchor_on_clicked or source_msg,
            child_anchor=cloned_msg,
            checkpoint=ReplayCheckpoint.DELIVERY,
            actor=request.actor,
            parent_trace_id=request.trace_id,
            new_trace_id=new_trace_id,
        )
        cloned_msg.request_delivery(
            trading_partner_id=cloned_msg.trading_partner_id,
            transaction_type=cloned_msg.transaction_type,
        )
        await uow.edi_messages.save(cloned_msg)
        return Result.ok(
            _to_trace_replay_result(
                cloned_msg,
                fallback_trace_id=request.trace_id,
                stage=ReplayCheckpoint.DELIVERY,
            )
        )

    async def bulk_replay(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiBulkStageReplayRequest,
    ) -> Result[TraceBulkReplayResultDTO, EdiError]:
        unique_trace_ids = tuple(dict.fromkeys(request.trace_ids))
        if not unique_trace_ids:
            return Result.ok(
                TraceBulkReplayResultDTO(
                    stage=ReplayCheckpoint.DELIVERY.value,
                    replayed_count=0,
                    succeeded_trace_ids=(),
                    new_trace_ids=(),
                    failed_items=(),
                )
            )

        loaded = await _load_bulk_replay_messages(uow, request.tenant_id, unique_trace_ids)
        if loaded.is_err:
            return Result.fail(loaded.unwrap_err())
        originals = loaded.unwrap()

        logger.info(
            "bulk_replay_deliver.started",
            tenant_id=request.tenant_id,
            count=len(request.trace_ids),
            actor=request.actor,
        )

        for index, original in enumerate(originals):
            idempotency_key = (
                f"{request.command_key}_{index}"
                if request.command_key
                else generate_id(SystemIdPrefix.IDEMPOTENCY)
            )
            original.prepare_bulk_delivery_replay(
                actor=request.actor,
                idempotency_key=idempotency_key,
            )
            await asyncio.sleep(0)

        await uow.edi_messages.save_all(originals)
        await uow.edi_messages.increment_replay_count(request.tenant_id, unique_trace_ids)
        return Result.ok(
            TraceBulkReplayResultDTO(
                stage=ReplayCheckpoint.DELIVERY.value,
                replayed_count=len(originals),
                succeeded_trace_ids=tuple(original.trace_id for original in originals),
                new_trace_ids=(),
                failed_items=(),
            )
        )


def build_default_edi_stage_replay_processors() -> Mapping[
    ReplayCheckpoint, EdiStageReplayProcessorPort
]:
    """Composition factory assembling polymorphic EDI stage replay processors."""
    return {
        ReplayCheckpoint.TRANSFORM: TransformStageReplayProcessor(),
        ReplayCheckpoint.DELIVERY: DeliveryStageReplayProcessor(),
    }


__all__ = [
    "DeliveryStageReplayProcessor",
    "EdiBulkStageReplayRequest",
    "EdiStageReplayProcessorPort",
    "EdiStageReplayRequest",
    "TransformStageReplayProcessor",
    "build_default_edi_stage_replay_processors",
]
