"""Concrete SQLAlchemy Repository for Canonical BusinessJson Data-Plane records."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import structlog
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope
from seedwork.utils import generate_id
from sqlalchemy import and_, or_, select, update

from database.exceptions import DuplicateEntityError
from edi.adapters.outbound.database.data_plane.stage_repository_base import (
    DataPlaneStageSqlAlchemyRepository,
)
from edi.adapters.outbound.database.models.data_plane import BusinessJson as OrmBusinessJson
from edi.adapters.outbound.database.payload_hydration import hydrate_json_payload
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import IdempotencyConflictError
from edi.domain.routing.enums import Direction, EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.enums import MessageStatus
from edi.ports.outbound.business_json_repository import BusinessJsonRepositoryPort

logger = structlog.get_logger(__name__)


class SqlAlchemyBusinessJsonRepository(
    DataPlaneStageSqlAlchemyRepository, BusinessJsonRepositoryPort
):
    """Explicit dot-mapped repository for Canonical BusinessJson records."""

    @staticmethod
    def _to_domain_model(
        record: OrmBusinessJson,
        hydrated_payload: JsonValue | None = None,
    ) -> BusinessJson:
        raw_payload = hydrated_payload if hydrated_payload is not None else record.payload
        if raw_payload is not None and not isinstance(raw_payload, dict):
            logger.error(
                "business_json.invalid_payload_type",
                record_id=str(record.id),
                trace_id=str(record.trace_id),
                tenant_id=str(record.tenant_id),
                actual_type=type(raw_payload).__name__,
            )
            payload_dict: JsonDict | None = None
        else:
            payload_dict = raw_payload
        return BusinessJson(
            id=str(record.id),
            trace_id=str(record.trace_id),
            tenant_id=str(record.tenant_id),
            direction=Direction(record.direction) if record.direction else Direction.OUTBOUND,
            doc_index=record.doc_index,
            document_type=str(record.document_type),
            schema_version=str(record.schema_version),
            status=MessageStatus(record.status) if record.status else MessageStatus.PENDING,
            created_at=record.created_at,
            updated_at=record.updated_at,
            status_message=record.status_message,
            error_code=record.error_code,
            error_details=record.error_details,
            trading_partner_id=record.trading_partner_id,
            partner_account_id=record.partner_account_id,
            account_id=record.account_id,
            account_name=record.account_name,
            transaction_type=record.transaction_type,
            standard=record.standard,
            business_metadata=record.business_metadata,
            payload=payload_dict,
            storage_uri=record.storage_uri,
            replay_count=record.replay_count,
            parent_trace_id=record.parent_trace_id,
            original_trace_id=record.original_trace_id,
        )

    @staticmethod
    def _to_orm_record(aggregate: BusinessJson) -> OrmBusinessJson:
        record_id = (
            aggregate.id if aggregate.id else generate_id(DomainIdPrefix.BUSINESS_JSON.value)
        )
        return OrmBusinessJson(
            id=record_id,
            trace_id=aggregate.trace_id,
            tenant_id=aggregate.tenant_id,
            direction=aggregate.direction.value
            if aggregate.direction
            else Direction.OUTBOUND.value,
            doc_index=aggregate.doc_index,
            document_type=aggregate.document_type,
            schema_version=aggregate.schema_version,
            status=aggregate.status.value if aggregate.status else MessageStatus.PENDING.value,
            status_message=aggregate.status_message,
            error_code=aggregate.error_code,
            error_details=aggregate.error_details,
            trading_partner_id=aggregate.trading_partner_id,
            partner_account_id=aggregate.partner_account_id,
            account_id=aggregate.account_id,
            account_name=aggregate.account_name,
            transaction_type=aggregate.transaction_type,
            standard=aggregate.standard,
            business_metadata=aggregate.business_metadata,
            payload=aggregate.payload,
            storage_uri=aggregate.storage_uri,
            replay_count=aggregate.replay_count,
            parent_trace_id=aggregate.parent_trace_id,
            original_trace_id=aggregate.original_trace_id,
        )

    @staticmethod
    def _update_record_from_domain(record: OrmBusinessJson, aggregate: BusinessJson) -> None:
        if aggregate.direction:
            record.direction = aggregate.direction.value
        record.doc_index = aggregate.doc_index
        record.document_type = aggregate.document_type
        record.schema_version = aggregate.schema_version
        if aggregate.status:
            record.status = aggregate.status.value
        record.status_message = aggregate.status_message
        record.error_code = aggregate.error_code
        record.error_details = aggregate.error_details
        record.trading_partner_id = aggregate.trading_partner_id
        record.partner_account_id = aggregate.partner_account_id
        record.account_id = aggregate.account_id
        record.account_name = aggregate.account_name
        record.transaction_type = aggregate.transaction_type
        record.standard = aggregate.standard
        record.business_metadata = aggregate.business_metadata
        record.payload = aggregate.payload
        record.storage_uri = aggregate.storage_uri
        record.replay_count = aggregate.replay_count
        record.parent_trace_id = aggregate.parent_trace_id
        record.original_trace_id = aggregate.original_trace_id

    async def save(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]:
        if aggregate.trace_id:
            stmt = (
                select(OrmBusinessJson)
                .where(
                    OrmBusinessJson.tenant_id == aggregate.tenant_id,
                    OrmBusinessJson.trace_id == aggregate.trace_id,
                    OrmBusinessJson.direction == aggregate.direction.value,
                    OrmBusinessJson.doc_index == aggregate.doc_index,
                )
                .limit(1)
            )
            existing_record = (await self.session.execute(stmt)).scalar_one_or_none()
            if existing_record is not None:
                self._update_record_from_domain(existing_record, aggregate)
                await self.flush()
                return await self._drain_stage_events(aggregate)

        record = self._to_orm_record(aggregate)
        try:
            async with self.session.begin_nested():
                await self.session.merge(record)
                await self.flush()
        except DuplicateEntityError as exc:
            raise IdempotencyConflictError(
                f"BusinessJson with idempotency key already exists: {exc}"
            ) from exc
        return await self._drain_stage_events(aggregate)

    async def flush_events(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]:
        return await self._drain_stage_events(aggregate)

    async def get_by_id(self, tenant_id: str, business_json_id: str) -> BusinessJson | None:
        stmt = (
            select(OrmBusinessJson)
            .where(
                OrmBusinessJson.tenant_id == tenant_id,
                OrmBusinessJson.id == str(business_json_id),
            )
            .limit(1)
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        if record is None:
            return None
        payload = await hydrate_json_payload(self.storage, record.storage_uri, record.payload)
        return self._to_domain_model(record, payload)

    async def get_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[BusinessJson]:
        stmt = (
            select(OrmBusinessJson)
            .where(OrmBusinessJson.trace_id == str(trace_id))
            .order_by(OrmBusinessJson.doc_index.asc(), OrmBusinessJson.created_at.asc())
        )
        if tenant_id:
            stmt = stmt.where(OrmBusinessJson.tenant_id == tenant_id)
        records = (await self.session.execute(stmt)).scalars().all()
        if not records:
            return []

        hydrated = await asyncio.gather(
            *(hydrate_json_payload(self.storage, r.storage_uri, r.payload) for r in records)
        )
        return [
            self._to_domain_model(record, payload)
            for record, payload in zip(records, hydrated, strict=True)
        ]

    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> BusinessJson | None:
        stmt = (
            select(OrmBusinessJson)
            .where(
                OrmBusinessJson.tenant_id == tenant_id,
                OrmBusinessJson.business_metadata.op("@>")({"_idempotency_key": idempotency_key}),
            )
            .limit(1)
        )
        record = (await self.session.execute(stmt)).scalars().first()
        if record is None:
            return None
        payload = await hydrate_json_payload(self.storage, record.storage_uri, record.payload)
        return self._to_domain_model(record, payload)

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[BusinessJson]:
        stmt = (
            select(OrmBusinessJson)
            .where(
                OrmBusinessJson.tenant_id == tenant_id,
                or_(
                    OrmBusinessJson.original_trace_id == original_trace_id,
                    OrmBusinessJson.trace_id == original_trace_id,
                ),
                OrmBusinessJson.direction == direction.value,
            )
            .order_by(OrmBusinessJson.created_at.asc(), OrmBusinessJson.doc_index.asc())
            .limit(min(max(1, limit), 200))
        )
        records = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(record) for record in records]

    async def update_routing_metadata(
        self,
        trace_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        account_id: str | None = None,
        account_name: str | None = None,
        standard: str | None = None,
        doc_index: int | None = None,
        record_id: str | None = None,
    ) -> None:
        values: dict[str, object] = {}
        if trading_partner_id is not None:
            values["trading_partner_id"] = trading_partner_id
        if partner_account_id is not None:
            values["partner_account_id"] = partner_account_id
        if account_id is not None:
            values["account_id"] = account_id
        if account_name is not None:
            values["account_name"] = account_name
        if standard is not None:
            values["standard"] = standard
        if not values:
            return

        stmt = update(OrmBusinessJson).where(OrmBusinessJson.trace_id == str(trace_id))
        if doc_index is not None:
            stmt = stmt.where(OrmBusinessJson.doc_index == doc_index)
        if record_id is not None:
            stmt = stmt.where(OrmBusinessJson.id == str(record_id))
        await self.session.execute(stmt.values(**values))

    async def update_status(
        self,
        trace_id: str,
        status: MessageStatus,
        *,
        status_message: str | None = None,
        error_code: str | None = None,
        error_details: JsonDict | None = None,
    ) -> None:
        values: dict[str, object] = {"status": status.value}
        if status not in (MessageStatus.FAILED, MessageStatus.ERROR):
            values["status_message"] = status_message
            values["error_code"] = error_code
            values["error_details"] = error_details
        else:
            if status_message is not None:
                values["status_message"] = status_message
            if error_code is not None:
                values["error_code"] = error_code
            if error_details is not None:
                values["error_details"] = error_details
        stmt = (
            update(OrmBusinessJson)
            .where(OrmBusinessJson.trace_id == str(trace_id))
            .values(**values)
        )
        await self.session.execute(stmt)

    async def update_non_failed_status(self, trace_id: str, status: MessageStatus) -> None:
        stmt = (
            update(OrmBusinessJson)
            .where(
                OrmBusinessJson.trace_id == str(trace_id),
                OrmBusinessJson.status.notin_(
                    (MessageStatus.FAILED.value, MessageStatus.ERROR.value)
                ),
            )
            .values(status=status.value)
        )
        await self.session.execute(stmt)

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        if not trace_ids:
            return
        trace_id_strs = [str(tid) for tid in trace_ids]
        stmt = (
            update(OrmBusinessJson)
            .where(
                and_(
                    OrmBusinessJson.tenant_id == tenant_id,
                    OrmBusinessJson.trace_id.in_(trace_id_strs),
                )
            )
            .values(replay_count=OrmBusinessJson.replay_count + 1)
        )
        await self.session.execute(stmt)
