from __future__ import annotations

import asyncio
from collections.abc import Sequence

import structlog
from seedwork.events import EventEnvelope
from seedwork.utils import generate_id
from sqlalchemy import and_, case, or_, select, update

from database.exceptions import DuplicateEntityError
from database.outbox_serializer import serialize_domain_event
from edi.adapters.outbound.database.data_plane.stage_repository_base import (
    DataPlaneStageSqlAlchemyRepository,
    event_idempotency_key,
)
from edi.adapters.outbound.database.models.data_plane import DataPlaneOutbox
from edi.adapters.outbound.database.models.data_plane import EdiMessage as OrmEdiMessage
from edi.adapters.outbound.database.payload_hydration import hydrate_edi_data
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiOutboxSource
from edi.domain.routing.enums import Direction, EdiDirection
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus, RecordStatus
from edi.domain.transaction.functional_ack_parser import (
    build_control_number_candidates,
    outbound_message_matches_ack,
)
from edi.ports.outbound.edi_message_repository import EdiMessageRepositoryPort

logger = structlog.get_logger(__name__)


class SqlAlchemyEdiMessageRepository(DataPlaneStageSqlAlchemyRepository, EdiMessageRepositoryPort):
    @staticmethod
    def _to_domain_model(record: OrmEdiMessage, hydrated_edi_data: str | None = None) -> EdiMessage:
        """Explicit ORM -> Domain mapper for EdiMessage."""
        return EdiMessage(
            id=str(record.id),
            tenant_id=str(record.tenant_id),
            trace_id=str(record.trace_id),
            direction=Direction(record.direction),
            status=RecordStatus(record.status),
            created_at=record.created_at,
            updated_at=record.updated_at,
            format_standard=record.format_standard,
            transaction_type=record.transaction_type,
            connection_type=record.connection_type,
            sender_id=record.sender_id,
            receiver_id=record.receiver_id,
            gs_sender_id=record.gs_sender_id,
            gs_receiver_id=record.gs_receiver_id,
            as2_sender_id=record.as2_sender_id,
            as2_receiver_id=record.as2_receiver_id,
            message_id=record.message_id,
            mdn_id=record.mdn_id,
            mdn_mode=record.mdn_mode,
            mdn_response=record.mdn_response,
            file_name=record.file_name,
            content_type=record.content_type,
            signature_algorithm=record.signature_algorithm,
            encryption_algorithm=record.encryption_algorithm,
            status_message=record.status_message,
            error_code=record.error_code,
            error_details=record.error_details,
            state=record.state,
            msg_headers=record.msg_headers,
            edi_data=hydrated_edi_data if hydrated_edi_data is not None else record.edi_data,
            trading_partner_id=record.trading_partner_id,
            as2_connection_id=record.as2_connection_id,
            storage_uri=record.storage_uri,
            interchange_control_no=record.interchange_control_no,
            envelope_version=record.envelope_version,
            usage_indicator=record.usage_indicator,
            file_size_bytes=record.file_size_bytes,
            replay_count=record.replay_count,
            parent_trace_id=record.parent_trace_id,
            original_trace_id=record.original_trace_id,
        )

    @staticmethod
    def _to_orm_record(aggregate: EdiMessage) -> OrmEdiMessage:
        """Explicit Domain -> ORM mapper for EdiMessage."""
        record_id = aggregate.id if aggregate.id else generate_id(DomainIdPrefix.EDI_MESSAGE.value)
        return OrmEdiMessage(
            id=record_id,
            trace_id=aggregate.trace_id,
            tenant_id=aggregate.tenant_id,
            direction=aggregate.direction.value if aggregate.direction else None,
            status=aggregate.status.value if aggregate.status else None,
            format_standard=aggregate.format_standard,
            transaction_type=aggregate.transaction_type,
            connection_type=aggregate.connection_type,
            sender_id=aggregate.sender_id,
            receiver_id=aggregate.receiver_id,
            gs_sender_id=aggregate.gs_sender_id,
            gs_receiver_id=aggregate.gs_receiver_id,
            as2_sender_id=aggregate.as2_sender_id,
            as2_receiver_id=aggregate.as2_receiver_id,
            message_id=aggregate.message_id,
            mdn_id=aggregate.mdn_id,
            mdn_mode=aggregate.mdn_mode,
            mdn_response=aggregate.mdn_response,
            file_name=aggregate.file_name,
            content_type=aggregate.content_type,
            signature_algorithm=aggregate.signature_algorithm,
            encryption_algorithm=aggregate.encryption_algorithm,
            status_message=aggregate.status_message,
            error_code=aggregate.error_code,
            error_details=aggregate.error_details,
            state=aggregate.state,
            msg_headers=aggregate.msg_headers,
            trading_partner_id=aggregate.trading_partner_id,
            as2_connection_id=aggregate.as2_connection_id,
            edi_data=aggregate.edi_data,
            storage_uri=aggregate.storage_uri,
            interchange_control_no=aggregate.interchange_control_no,
            envelope_version=aggregate.envelope_version,
            usage_indicator=aggregate.usage_indicator,
            file_size_bytes=aggregate.file_size_bytes,
            replay_count=aggregate.replay_count,
            parent_trace_id=aggregate.parent_trace_id,
            original_trace_id=aggregate.original_trace_id,
        )

    @staticmethod
    def _update_record_from_domain(record: OrmEdiMessage, aggregate: EdiMessage) -> None:
        """Explicit Domain -> ORM mutation mapper for EdiMessage."""
        if aggregate.direction:
            record.direction = aggregate.direction.value
        if aggregate.status:
            record.status = aggregate.status.value
        record.format_standard = aggregate.format_standard
        record.transaction_type = aggregate.transaction_type
        record.connection_type = aggregate.connection_type
        record.sender_id = aggregate.sender_id
        record.receiver_id = aggregate.receiver_id
        record.gs_sender_id = aggregate.gs_sender_id
        record.gs_receiver_id = aggregate.gs_receiver_id
        record.as2_sender_id = aggregate.as2_sender_id
        record.as2_receiver_id = aggregate.as2_receiver_id
        record.message_id = aggregate.message_id
        record.mdn_id = aggregate.mdn_id
        record.mdn_mode = aggregate.mdn_mode
        record.mdn_response = aggregate.mdn_response
        record.file_name = aggregate.file_name
        record.content_type = aggregate.content_type
        record.signature_algorithm = aggregate.signature_algorithm
        record.encryption_algorithm = aggregate.encryption_algorithm
        record.status_message = aggregate.status_message
        record.error_code = aggregate.error_code
        record.error_details = aggregate.error_details
        record.state = aggregate.state
        record.msg_headers = aggregate.msg_headers
        record.trading_partner_id = aggregate.trading_partner_id
        record.as2_connection_id = aggregate.as2_connection_id
        record.edi_data = aggregate.edi_data
        record.storage_uri = aggregate.storage_uri
        record.interchange_control_no = aggregate.interchange_control_no
        record.envelope_version = aggregate.envelope_version
        record.usage_indicator = aggregate.usage_indicator
        record.file_size_bytes = aggregate.file_size_bytes
        record.replay_count = aggregate.replay_count
        record.parent_trace_id = aggregate.parent_trace_id
        record.original_trace_id = aggregate.original_trace_id

    async def update_edi_message_metadata(
        self,
        trace_id: str,
        gs_sender_id: str | None,
        gs_receiver_id: str | None,
        transaction_type: str | None,
    ) -> None:
        stmt = (
            update(OrmEdiMessage)
            .where(OrmEdiMessage.trace_id == str(trace_id))
            .values(
                gs_sender_id=gs_sender_id,
                gs_receiver_id=gs_receiver_id,
            )
        )
        if transaction_type is not None:
            stmt = stmt.values(transaction_type=transaction_type)
        await self.session.execute(stmt)

    async def update_edi_message_status(self, trace_id: str, status: MessageStatus) -> None:
        stmt = (
            update(OrmEdiMessage)
            .where(OrmEdiMessage.trace_id == str(trace_id))
            .values(status=status.value)
        )
        await self.session.execute(stmt)

    async def update_outbound_delivery_metadata(self, aggregate: EdiMessage) -> None:
        conditions = [OrmEdiMessage.id == str(aggregate.id)]
        if aggregate.tenant_id:
            conditions.append(OrmEdiMessage.tenant_id == str(aggregate.tenant_id))
        stmt = (
            update(OrmEdiMessage)
            .where(*conditions)
            .values(
                status=aggregate.status.value if aggregate.status else None,
                connection_type=aggregate.connection_type,
                trading_partner_id=aggregate.trading_partner_id,
                as2_connection_id=aggregate.as2_connection_id,
                message_id=aggregate.message_id,
                as2_sender_id=aggregate.as2_sender_id,
                as2_receiver_id=aggregate.as2_receiver_id,
                mdn_id=aggregate.mdn_id,
                mdn_mode=aggregate.mdn_mode,
                mdn_response=aggregate.mdn_response,
                signature_algorithm=aggregate.signature_algorithm,
                encryption_algorithm=aggregate.encryption_algorithm,
                status_message=aggregate.status_message,
                error_code=aggregate.error_code,
                error_details=aggregate.error_details,
                state=aggregate.state,
                msg_headers=aggregate.msg_headers,
                file_name=aggregate.file_name,
                content_type=aggregate.content_type,
                envelope_version=aggregate.envelope_version,
                usage_indicator=aggregate.usage_indicator,
                interchange_control_no=aggregate.interchange_control_no,
            )
        )
        await self.session.execute(stmt)

    async def save(self, aggregate: EdiMessage) -> Sequence[EventEnvelope]:
        await self.session.merge(self._to_orm_record(aggregate))
        return await self._drain_stage_events(aggregate)

    async def flush_events(self, aggregate: EdiMessage) -> Sequence[EventEnvelope]:
        return await self._drain_stage_events(aggregate)

    async def save_all(self, aggregates: Sequence[EdiMessage]) -> Sequence[EventEnvelope]:
        records: list[OrmEdiMessage] = []
        pending_outbox: list[tuple[DataPlaneOutbox, EventEnvelope]] = []

        for aggregate in aggregates:
            records.append(self._to_orm_record(aggregate))
            event_count = len(aggregate.domain_events)
            for index, event in enumerate(aggregate.domain_events):
                event_id = generate_id(DomainIdPrefix.EDI_DP_OUTBOX.value)
                idempotency_key = event_idempotency_key(
                    event.idempotency_key,
                    index=index,
                    event_count=event_count,
                )
                payload_dict = serialize_domain_event(event)
                tenant_id = event.get_routing_tenant_id() or aggregate.tenant_id
                pending_outbox.append(
                    (
                        DataPlaneOutbox(
                            id=event_id,
                            tenant_id=tenant_id,
                            idempotency_key=idempotency_key,
                            event_type=event.event_name,
                            payload=payload_dict,
                        ),
                        EventEnvelope(
                            id=event_id,
                            source=EdiOutboxSource.EDI_DATA_PLANE,
                            tenant_id=tenant_id,
                            event_type=event.event_name,
                            payload=payload_dict,
                            idempotency_key=idempotency_key,
                        ),
                    )
                )

        for record in records:
            await self.session.merge(record)

        envelopes: list[EventEnvelope] = []
        for outbox_record, envelope in pending_outbox:
            try:
                async with self.session.begin_nested():
                    self.session.add(outbox_record)
                    await self.flush()
                envelopes.append(envelope)
            except DuplicateEntityError:
                logger.info(
                    "edi_stage_outbox_event_deduplicated",
                    idempotency_key=outbox_record.idempotency_key,
                    event_type=outbox_record.event_type,
                    tenant_id=outbox_record.tenant_id,
                )

        for aggregate in aggregates:
            await self._persist_trace_events(aggregate)
            aggregate.clear_domain_events()

        return envelopes

    async def get_edi_message(
        self, trace_id: str, tenant_id: str | None = None
    ) -> EdiMessage | None:
        stmt = (
            select(OrmEdiMessage)
            .where(OrmEdiMessage.trace_id == str(trace_id))
            .order_by(OrmEdiMessage.created_at.desc())
            .limit(1)
        )
        if tenant_id:
            stmt = stmt.where(OrmEdiMessage.tenant_id == tenant_id)
        result = await self.session.execute(stmt)
        record = result.scalar_one_or_none()
        if not record:
            return None

        hydrated_payload = await hydrate_edi_data(self.storage, record.storage_uri, record.edi_data)
        return self._to_domain_model(record, hydrated_payload)

    async def find_outbound_for_ack_reconciliation(
        self,
        *,
        tenant_id: str,
        control_number: str,
        trading_partner_id: str | None = None,
        functional_group_id: str | None = None,
    ) -> EdiMessage | None:
        base_filters = [
            OrmEdiMessage.tenant_id == tenant_id,
            OrmEdiMessage.direction == EdiDirection.OUTBOUND.value,
            OrmEdiMessage.status.notin_((MessageStatus.FAILED.value, MessageStatus.ERROR.value)),
        ]
        if trading_partner_id:
            base_filters.append(OrmEdiMessage.trading_partner_id == trading_partner_id)

        delivered_priority = case(
            (
                OrmEdiMessage.status.in_(
                    (MessageStatus.DELIVERED.value, MessageStatus.SUCCESS.value)
                ),
                0,
            ),
            else_=1,
        )

        candidates = build_control_number_candidates(control_number)
        if candidates:
            indexed_stmt = (
                select(OrmEdiMessage)
                .where(*base_filters, OrmEdiMessage.interchange_control_no.in_(candidates))
                .order_by(delivered_priority, OrmEdiMessage.created_at.desc())
                .limit(20)
            )
            indexed_records = (await self.session.execute(indexed_stmt)).scalars().all()
            for record in indexed_records:
                hydrated = await hydrate_edi_data(self.storage, record.storage_uri, record.edi_data)
                if outbound_message_matches_ack(
                    hydrated,
                    record.interchange_control_no,
                    control_number=control_number,
                    functional_group_id=functional_group_id,
                ):
                    return self._to_domain_model(record, hydrated)

        # Fallback covers legacy NULL rows as well as X12 interchanges where GS06 != ISA13.
        fallback_stmt = (
            select(OrmEdiMessage)
            .where(*base_filters)
            .order_by(delivered_priority, OrmEdiMessage.created_at.desc())
            .limit(100)
        )
        fallback_records = (await self.session.execute(fallback_stmt)).scalars().all()
        for record in fallback_records:
            hydrated = await hydrate_edi_data(self.storage, record.storage_uri, record.edi_data)
            if outbound_message_matches_ack(
                hydrated,
                record.interchange_control_no,
                control_number=control_number,
                functional_group_id=functional_group_id,
            ):
                return self._to_domain_model(record, hydrated)
        return None

    async def get_edi_messages_by_traces(
        self, tenant_id: str, trace_ids: Sequence[str]
    ) -> Sequence[EdiMessage]:
        if not trace_ids:
            return []

        stmt = (
            select(OrmEdiMessage)
            .distinct(OrmEdiMessage.trace_id)
            .where(
                and_(
                    OrmEdiMessage.trace_id.in_([str(tid) for tid in trace_ids]),
                    OrmEdiMessage.tenant_id == tenant_id,
                )
            )
            .order_by(OrmEdiMessage.trace_id, OrmEdiMessage.created_at.desc())
        )
        result = await self.session.execute(stmt)
        records = result.scalars().all()
        if not records:
            return []

        hydrated_payloads = await asyncio.gather(
            *(hydrate_edi_data(self.storage, r.storage_uri, r.edi_data) for r in records)
        )
        return [
            self._to_domain_model(record, payload)
            for record, payload in zip(records, hydrated_payloads, strict=True)
        ]

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        if not trace_ids:
            return
        trace_id_strs = [str(tid) for tid in trace_ids]
        stmt = (
            update(OrmEdiMessage)
            .where(
                and_(
                    OrmEdiMessage.tenant_id == tenant_id,
                    OrmEdiMessage.trace_id.in_(trace_id_strs),
                )
            )
            .values(replay_count=OrmEdiMessage.replay_count + 1)
        )
        await self.session.execute(stmt)

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[EdiMessage]:
        stmt = (
            select(OrmEdiMessage)
            .where(
                OrmEdiMessage.tenant_id == tenant_id,
                or_(
                    OrmEdiMessage.original_trace_id == original_trace_id,
                    OrmEdiMessage.trace_id == original_trace_id,
                ),
                OrmEdiMessage.direction == direction.value,
            )
            .order_by(OrmEdiMessage.created_at.asc())
            .limit(min(max(1, limit), 200))
        )
        result = await self.session.execute(stmt)
        records = result.scalars().all()
        return [self._to_domain_model(record) for record in records]
