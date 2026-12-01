from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import structlog
from seedwork import generate_id
from seedwork.domain.exceptions import Result
from seedwork.id_registry import SystemIdPrefix
from strace.domain import TraceBulkReplayResultDTO, TraceReplayResultDTO

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import EdiError, TraceNotFoundEdiError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import ReplayCheckpoint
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


def _to_trace_replay_result(
    cloned: EdiMessage | EdiJson,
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
        original_json = await uow.edi_jsons.get_edi_json(
            request.trace_id, tenant_id=request.tenant_id
        )

        logger.info(
            "replay_transform.lookup",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            found_msg=original_msg is not None,
            found_json=original_json is not None,
        )

        if not original_msg and not original_json:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        direction = (
            original_msg.direction
            if original_msg
            else (original_json.direction if original_json else None)
        )

        logger.info(
            "replay_transform.started",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            actor=request.actor,
            direction=str(direction.value) if direction else None,
        )

        if direction == EdiDirection.INBOUND:
            source_msg = original_msg
            if not source_msg and original_json and original_json.parent_trace_id:
                source_msg = await uow.edi_messages.get_edi_message(
                    original_json.parent_trace_id, tenant_id=request.tenant_id
                )
            if not source_msg:
                return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))
            new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
            new_id = generate_id(DomainIdPrefix.EDI_MESSAGE.value)
            cloned_msg = source_msg.clone_for_transform_retry(new_id, new_trace_id)
            cloned_msg.mark_replay_triggered(request.actor)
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

        if direction == EdiDirection.OUTBOUND:
            source_json = original_json
            if not source_json and original_msg and original_msg.parent_trace_id:
                source_json = await uow.edi_jsons.get_edi_json(
                    original_msg.parent_trace_id, tenant_id=request.tenant_id
                )
            if not source_json:
                return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))
            new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
            new_id = generate_id(DomainIdPrefix.EDI_JSON.value)
            cloned_json = source_json.clone_for_transform_retry(new_id, new_trace_id)
            cloned_json.mark_replay_triggered(request.actor)
            cloned_json.request_transformation(
                trading_partner_id=cloned_json.trading_partner_id,
            )
            await uow.edi_jsons.save(cloned_json)
            return Result.ok(
                _to_trace_replay_result(
                    cloned_json,
                    fallback_trace_id=request.trace_id,
                    stage=ReplayCheckpoint.TRANSFORM,
                )
            )

        return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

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
        original_json = await uow.edi_jsons.get_edi_json(
            request.trace_id, tenant_id=request.tenant_id
        )

        logger.info(
            "replay_deliver.lookup",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            found_msg=original_msg is not None,
            found_json=original_json is not None,
        )

        if not original_msg and not original_json:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        direction = (
            original_msg.direction
            if original_msg
            else (original_json.direction if original_json else None)
        )

        logger.info(
            "replay_deliver.started",
            tenant_id=request.tenant_id,
            trace_id=request.trace_id,
            actor=request.actor,
            direction=str(direction.value) if direction else None,
        )

        if direction == EdiDirection.INBOUND:
            return await self._replay_inbound(uow, request, original_msg)
        if direction == EdiDirection.OUTBOUND:
            return await self._replay_outbound(uow, request, original_msg, original_json)
        return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

    async def _replay_inbound(
        self,
        uow: DataPlaneUnitOfWorkPort,
        request: EdiStageReplayRequest,
        original_msg: EdiMessage | None,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        source_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(
            request.trace_id, request.tenant_id
        )
        if not source_jsons and original_msg and original_msg.parent_trace_id:
            source_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(
                original_msg.parent_trace_id, request.tenant_id
            )
        if not source_jsons:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
        cloned_jsons: list[EdiJson] = []
        for index, source_json in enumerate(source_jsons):
            new_id = generate_id(DomainIdPrefix.EDI_JSON.value)
            cloned_json = source_json.clone_for_delivery_retry(new_id, new_trace_id)
            cloned_json.mark_replay_triggered(request.actor)
            if index == 0:
                cloned_json.request_delivery(
                    trading_partner_id=cloned_json.trading_partner_id,
                    transaction_type=cloned_json.transaction_type,
                )
            await uow.edi_jsons.save(cloned_json)
            cloned_jsons.append(cloned_json)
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
        original_json: EdiJson | None,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        source_msg = original_msg
        if not source_msg and original_json and original_json.parent_trace_id:
            source_msg = await uow.edi_messages.get_edi_message(
                original_json.parent_trace_id, tenant_id=request.tenant_id
            )
        if not source_msg:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(request.trace_id))

        new_trace_id = generate_id(SystemIdPrefix.TRACE.value)
        new_id = generate_id(DomainIdPrefix.EDI_MESSAGE.value)
        cloned_msg = source_msg.clone_for_delivery_retry(new_id, new_trace_id)
        cloned_msg.mark_replay_triggered(request.actor)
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
