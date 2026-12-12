"""CanonicalReaderPort adapters for Energy Smart Grid MDM tables (`mdm_meter_readings`, `mdm_service_points`, `mdm_billing_readings`)."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.normalization.registries import CanonicalReaderRegistry
from ip.engine.ports.outbound.canonical_reader_port import (
    CanonicalReaderPort,
    CanonicalReaderRegistryPort,
)
from ip.solutions.domains.energy.canonical import (
    EnergyEntityType,
    EnergyIdPrefix,
    MeterReadingQualityFlag,
    ServicePointStatus,
)
from ip.solutions.domains.energy.models import (
    MdmBillingReadingRecord,
    MdmMeterReadingRecord,
    MdmServicePointRecord,
)


def _meter_reading_to_normalized_record(orm: MdmMeterReadingRecord) -> NormalizedRecord:
    """Transforms an MdmMeterReadingRecord ORM row into an engine NormalizedRecord projection."""
    return NormalizedRecord(
        id=orm.id,
        tenant_id=orm.tenant_id,
        trace_id=orm.trace_id,
        correlation_id=orm.correlation_id,
        parent_trace_id=orm.parent_trace_id,
        original_trace_id=orm.original_trace_id,
        replay_count=orm.replay_count,
        connection_id=orm.source_connection_id,
        canonical_type=EnergyEntityType.MDM_METER_READING.value,
        source_id=orm.source_id or orm.meter_serial_number,
        canonical_data={
            "meter_serial_number": orm.meter_serial_number,
            "service_point_id": orm.service_point_id,
            "reading_timestamp": orm.reading_timestamp.isoformat(),
            "interval_minutes": orm.interval_minutes,
            "kwh_delivered": orm.kwh_delivered,
            "kwh_received": orm.kwh_received,
            "voltage_avg": orm.voltage_avg,
            "quality_flag": orm.quality_flag,
            "canonical_id": orm.id,
            "normalizer_id": orm.normalizer_id,
        },
        normalized_at=orm.recorded_at,
    )


def _service_point_to_normalized_record(orm: MdmServicePointRecord) -> NormalizedRecord:
    """Transforms an MdmServicePointRecord ORM row into an engine NormalizedRecord projection."""
    return NormalizedRecord(
        id=orm.id,
        tenant_id=orm.tenant_id,
        trace_id=orm.trace_id,
        correlation_id=orm.correlation_id,
        parent_trace_id=orm.parent_trace_id,
        original_trace_id=orm.original_trace_id,
        replay_count=orm.replay_count,
        connection_id=orm.source_connection_id,
        canonical_type=EnergyEntityType.MDM_SERVICE_POINT.value,
        source_id=orm.service_point_external_id,
        canonical_data={
            "service_point_external_id": orm.service_point_external_id,
            "meter_serial_number": orm.meter_serial_number,
            "customer_external_id": orm.customer_external_id,
            "service_address": orm.service_address,
            "grid_region": orm.grid_region,
            "status": orm.status,
            "canonical_id": orm.id,
            "normalizer_id": orm.normalizer_id,
        },
        normalized_at=orm.updated_at,
    )


def _require_async_session(session: object) -> AsyncSession:
    if not isinstance(session, AsyncSession):
        raise TypeError(
            f"SqlAlchemyCanonicalReader requires AsyncSession, got {type(session).__name__}"
        )
    return session


class SqlAlchemyMeterReadingCanonicalReader(CanonicalReaderPort):
    """Reads normalized `MDM_METER_READING` entities directly from `public.mdm_meter_readings`."""

    @property
    def canonical_type(self) -> str:
        return EnergyEntityType.MDM_METER_READING.value

    @property
    def id_prefix(self) -> str:
        return EnergyIdPrefix.MDM_READING.value

    async def get_by_id(
        self,
        session: object,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        async_session = _require_async_session(session)
        stmt = (
            select(MdmMeterReadingRecord)
            .where(
                MdmMeterReadingRecord.tenant_id == tenant_id,
                MdmMeterReadingRecord.id == record_id,
            )
            .order_by(MdmMeterReadingRecord.reading_timestamp.desc())
            .limit(1)
        )
        res = await async_session.execute(stmt)
        orm = res.scalars().first()
        return _meter_reading_to_normalized_record(orm) if orm is not None else None

    async def get_by_ids(
        self,
        session: object,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        if not record_ids:
            return ()
        async_session = _require_async_session(session)
        stmt = select(MdmMeterReadingRecord).where(
            MdmMeterReadingRecord.tenant_id == tenant_id,
            MdmMeterReadingRecord.id.in_(tuple(record_ids)),
        )
        if connection_id is not None:
            stmt = stmt.where(MdmMeterReadingRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(
            MdmMeterReadingRecord.recorded_at.desc(),
            MdmMeterReadingRecord.id.desc(),
        )
        res = await async_session.execute(stmt)
        return [_meter_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def get_by_trace_id(
        self,
        session: object,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = (
            select(MdmMeterReadingRecord)
            .where(
                MdmMeterReadingRecord.tenant_id == tenant_id,
                MdmMeterReadingRecord.trace_id == trace_id,
            )
            .order_by(
                MdmMeterReadingRecord.recorded_at.desc(),
                MdmMeterReadingRecord.id.desc(),
            )
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        res = await async_session.execute(stmt)
        return [_meter_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def list_records(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmMeterReadingRecord).where(MdmMeterReadingRecord.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(MdmMeterReadingRecord.source_connection_id == connection_id)
        stmt = (
            stmt.order_by(
                MdmMeterReadingRecord.recorded_at.desc(),
                MdmMeterReadingRecord.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        res = await async_session.execute(stmt)
        return [_meter_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmMeterReadingRecord).where(
            MdmMeterReadingRecord.tenant_id == tenant_id,
            MdmMeterReadingRecord.source_id == source_id,
        )
        if connection_id is not None:
            stmt = stmt.where(MdmMeterReadingRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(MdmMeterReadingRecord.recorded_at.desc())
        res = await async_session.execute(stmt)
        return [_meter_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def list_latest_by_connection_chunk(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmMeterReadingRecord).where(
            MdmMeterReadingRecord.tenant_id == tenant_id,
            MdmMeterReadingRecord.source_connection_id == connection_id,
            MdmMeterReadingRecord.quality_flag != MeterReadingQualityFlag.TOMBSTONED.value,
        )
        if after_source_id is not None:
            stmt = stmt.where(MdmMeterReadingRecord.source_id > after_source_id)
        stmt = (
            stmt.distinct(MdmMeterReadingRecord.source_id)
            .order_by(
                MdmMeterReadingRecord.source_id.asc(),
                MdmMeterReadingRecord.recorded_at.desc(),
                MdmMeterReadingRecord.id.asc(),
            )
            .limit(limit)
        )
        res = await async_session.execute(stmt)
        return [_meter_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        async_session = _require_async_session(session)
        col_map = {
            "source_id": MdmMeterReadingRecord.source_id,
            "meter_serial_number": MdmMeterReadingRecord.meter_serial_number,
            "service_point_id": MdmMeterReadingRecord.service_point_id,
        }
        key_col = col_map.get(natural_key_field)
        if key_col is None or not natural_keys:
            return {}
        stmt = (
            select(key_col, MdmMeterReadingRecord.source_id)
            .distinct(key_col)
            .where(
                MdmMeterReadingRecord.tenant_id == tenant_id,
                MdmMeterReadingRecord.source_connection_id == connection_id,
                MdmMeterReadingRecord.quality_flag != MeterReadingQualityFlag.TOMBSTONED.value,
                key_col.in_(tuple(natural_keys)),
            )
            .order_by(
                key_col.asc(),
                MdmMeterReadingRecord.recorded_at.desc(),
                MdmMeterReadingRecord.id.asc(),
            )
        )
        res = await async_session.execute(stmt)
        return {
            str(k).strip(): str(src)
            for k, src in res.all()
            if isinstance(k, str) and k.strip() and isinstance(src, str)
        }


class SqlAlchemyServicePointCanonicalReader(CanonicalReaderPort):
    """Reads normalized `MDM_SERVICE_POINT` entities directly from `public.mdm_service_points`."""

    @property
    def canonical_type(self) -> str:
        return EnergyEntityType.MDM_SERVICE_POINT.value

    @property
    def id_prefix(self) -> str:
        return EnergyIdPrefix.MDM_SERVICE_POINT.value

    async def get_by_id(
        self,
        session: object,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        async_session = _require_async_session(session)
        stmt = select(MdmServicePointRecord).where(
            MdmServicePointRecord.tenant_id == tenant_id,
            MdmServicePointRecord.id == record_id,
        )
        res = await async_session.execute(stmt)
        orm = res.scalar_one_or_none()
        return _service_point_to_normalized_record(orm) if orm is not None else None

    async def get_by_ids(
        self,
        session: object,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        if not record_ids:
            return ()
        async_session = _require_async_session(session)
        stmt = select(MdmServicePointRecord).where(
            MdmServicePointRecord.tenant_id == tenant_id,
            MdmServicePointRecord.id.in_(tuple(record_ids)),
        )
        if connection_id is not None:
            stmt = stmt.where(MdmServicePointRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(
            MdmServicePointRecord.updated_at.desc(),
            MdmServicePointRecord.id.desc(),
        )
        res = await async_session.execute(stmt)
        return [_service_point_to_normalized_record(sp) for sp in res.scalars().all()]

    async def get_by_trace_id(
        self,
        session: object,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = (
            select(MdmServicePointRecord)
            .where(
                MdmServicePointRecord.tenant_id == tenant_id,
                MdmServicePointRecord.trace_id == trace_id,
            )
            .order_by(
                MdmServicePointRecord.updated_at.desc(),
                MdmServicePointRecord.id.desc(),
            )
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        res = await async_session.execute(stmt)
        return [_service_point_to_normalized_record(sp) for sp in res.scalars().all()]

    async def list_records(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmServicePointRecord).where(MdmServicePointRecord.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(MdmServicePointRecord.source_connection_id == connection_id)
        stmt = (
            stmt.order_by(
                MdmServicePointRecord.updated_at.desc(),
                MdmServicePointRecord.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        res = await async_session.execute(stmt)
        return [_service_point_to_normalized_record(sp) for sp in res.scalars().all()]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmServicePointRecord).where(
            MdmServicePointRecord.tenant_id == tenant_id,
            MdmServicePointRecord.service_point_external_id == source_id,
        )
        if connection_id is not None:
            stmt = stmt.where(MdmServicePointRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(MdmServicePointRecord.updated_at.desc())
        res = await async_session.execute(stmt)
        return [_service_point_to_normalized_record(sp) for sp in res.scalars().all()]

    async def list_latest_by_connection_chunk(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmServicePointRecord).where(
            MdmServicePointRecord.tenant_id == tenant_id,
            MdmServicePointRecord.source_connection_id == connection_id,
            MdmServicePointRecord.status != ServicePointStatus.DELETED.value,
        )
        if after_source_id is not None:
            stmt = stmt.where(MdmServicePointRecord.service_point_external_id > after_source_id)
        stmt = (
            stmt.distinct(MdmServicePointRecord.service_point_external_id)
            .order_by(
                MdmServicePointRecord.service_point_external_id.asc(),
                MdmServicePointRecord.updated_at.desc(),
                MdmServicePointRecord.id.asc(),
            )
            .limit(limit)
        )
        res = await async_session.execute(stmt)
        return [_service_point_to_normalized_record(sp) for sp in res.scalars().all()]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        async_session = _require_async_session(session)
        col_map = {
            "service_point_external_id": MdmServicePointRecord.service_point_external_id,
            "meter_serial_number": MdmServicePointRecord.meter_serial_number,
            "customer_external_id": MdmServicePointRecord.customer_external_id,
            "service_address": MdmServicePointRecord.service_address,
        }
        key_col = col_map.get(natural_key_field)
        if key_col is None or not natural_keys:
            return {}
        stmt = (
            select(key_col, MdmServicePointRecord.service_point_external_id)
            .distinct(key_col)
            .where(
                MdmServicePointRecord.tenant_id == tenant_id,
                MdmServicePointRecord.source_connection_id == connection_id,
                MdmServicePointRecord.status != ServicePointStatus.DELETED.value,
                key_col.in_(tuple(natural_keys)),
            )
            .order_by(
                key_col.asc(),
                MdmServicePointRecord.updated_at.desc(),
                MdmServicePointRecord.id.asc(),
            )
        )
        res = await async_session.execute(stmt)
        return {
            str(k).strip(): str(src)
            for k, src in res.all()
            if isinstance(k, str) and k.strip() and isinstance(src, str)
        }


def _billing_reading_to_normalized_record(orm: MdmBillingReadingRecord) -> NormalizedRecord:
    """Transforms an MdmBillingReadingRecord ORM row into an engine NormalizedRecord projection."""
    return NormalizedRecord(
        id=orm.id,
        tenant_id=orm.tenant_id,
        trace_id=orm.trace_id,
        correlation_id=orm.correlation_id,
        parent_trace_id=orm.parent_trace_id,
        original_trace_id=orm.original_trace_id,
        replay_count=orm.replay_count,
        connection_id=orm.source_connection_id,
        canonical_type=EnergyEntityType.MDM_BILLING_READING.value,
        source_id=orm.reading_id,
        canonical_data={
            "reading_id": orm.reading_id,
            "meter_serial_number": orm.meter_serial_number,
            "service_point_id": orm.service_point_id,
            "reading_timestamp": orm.reading_timestamp.isoformat(),
            "kwh_delivered": orm.kwh_delivered,
            "quality_flag": orm.quality_flag,
            "canonical_id": orm.id,
            "normalizer_id": orm.normalizer_id,
        },
        normalized_at=orm.recorded_at,
    )


class SqlAlchemyBillingReadingCanonicalReader(CanonicalReaderPort):
    """Reads normalized `MDM_BILLING_READING` entities directly from `public.mdm_billing_readings`."""

    @property
    def canonical_type(self) -> str:
        return EnergyEntityType.MDM_BILLING_READING.value

    @property
    def id_prefix(self) -> str:
        return EnergyIdPrefix.MDM_BILLING_READING.value

    async def get_by_id(
        self,
        session: object,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        async_session = _require_async_session(session)
        stmt = (
            select(MdmBillingReadingRecord)
            .where(
                MdmBillingReadingRecord.tenant_id == tenant_id,
                MdmBillingReadingRecord.id == record_id,
            )
            .order_by(MdmBillingReadingRecord.reading_timestamp.desc())
            .limit(1)
        )
        res = await async_session.execute(stmt)
        orm = res.scalars().first()
        return _billing_reading_to_normalized_record(orm) if orm is not None else None

    async def get_by_ids(
        self,
        session: object,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        if not record_ids:
            return ()
        async_session = _require_async_session(session)
        stmt = select(MdmBillingReadingRecord).where(
            MdmBillingReadingRecord.tenant_id == tenant_id,
            MdmBillingReadingRecord.id.in_(tuple(record_ids)),
        )
        if connection_id is not None:
            stmt = stmt.where(MdmBillingReadingRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(
            MdmBillingReadingRecord.recorded_at.desc(),
            MdmBillingReadingRecord.id.desc(),
        )
        res = await async_session.execute(stmt)
        return [_billing_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def get_by_trace_id(
        self,
        session: object,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = (
            select(MdmBillingReadingRecord)
            .where(
                MdmBillingReadingRecord.tenant_id == tenant_id,
                MdmBillingReadingRecord.trace_id == trace_id,
            )
            .order_by(
                MdmBillingReadingRecord.recorded_at.desc(),
                MdmBillingReadingRecord.id.desc(),
            )
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        res = await async_session.execute(stmt)
        return [_billing_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def list_records(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmBillingReadingRecord).where(MdmBillingReadingRecord.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(MdmBillingReadingRecord.source_connection_id == connection_id)
        stmt = (
            stmt.order_by(
                MdmBillingReadingRecord.recorded_at.desc(),
                MdmBillingReadingRecord.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        res = await async_session.execute(stmt)
        return [_billing_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmBillingReadingRecord).where(
            MdmBillingReadingRecord.tenant_id == tenant_id,
            MdmBillingReadingRecord.reading_id == source_id,
        )
        if connection_id is not None:
            stmt = stmt.where(MdmBillingReadingRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(MdmBillingReadingRecord.recorded_at.desc())
        res = await async_session.execute(stmt)
        return [_billing_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def list_latest_by_connection_chunk(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(MdmBillingReadingRecord).where(
            MdmBillingReadingRecord.tenant_id == tenant_id,
            MdmBillingReadingRecord.source_connection_id == connection_id,
            MdmBillingReadingRecord.quality_flag != MeterReadingQualityFlag.TOMBSTONED.value,
        )
        if after_source_id is not None:
            stmt = stmt.where(MdmBillingReadingRecord.reading_id > after_source_id)
        stmt = (
            stmt.distinct(MdmBillingReadingRecord.reading_id)
            .order_by(
                MdmBillingReadingRecord.reading_id.asc(),
                MdmBillingReadingRecord.recorded_at.desc(),
                MdmBillingReadingRecord.id.asc(),
            )
            .limit(limit)
        )
        res = await async_session.execute(stmt)
        return [_billing_reading_to_normalized_record(r) for r in res.scalars().all()]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        async_session = _require_async_session(session)
        col_map = {
            "reading_id": MdmBillingReadingRecord.reading_id,
            "meter_serial_number": MdmBillingReadingRecord.meter_serial_number,
            "service_point_id": MdmBillingReadingRecord.service_point_id,
        }
        key_col = col_map.get(natural_key_field)
        if key_col is None or not natural_keys:
            return {}
        stmt = (
            select(key_col, MdmBillingReadingRecord.reading_id)
            .distinct(key_col)
            .where(
                MdmBillingReadingRecord.tenant_id == tenant_id,
                MdmBillingReadingRecord.source_connection_id == connection_id,
                MdmBillingReadingRecord.quality_flag != MeterReadingQualityFlag.TOMBSTONED.value,
                key_col.in_(tuple(natural_keys)),
            )
            .order_by(
                key_col.asc(),
                MdmBillingReadingRecord.recorded_at.desc(),
                MdmBillingReadingRecord.id.asc(),
            )
        )
        res = await async_session.execute(stmt)
        return {
            str(k).strip(): str(src)
            for k, src in res.all()
            if isinstance(k, str) and k.strip() and isinstance(src, str)
        }


def register_energy_canonical_readers(
    registry: CanonicalReaderRegistryPort,
) -> None:
    """Register Energy Smart Grid MDM canonical readers (`MDM_METER_READING`, `MDM_SERVICE_POINT`, `MDM_BILLING_READING`)."""
    registry.register(SqlAlchemyMeterReadingCanonicalReader())
    registry.register(SqlAlchemyServicePointCanonicalReader())
    registry.register(SqlAlchemyBillingReadingCanonicalReader())


def create_default_canonical_reader_registry() -> CanonicalReaderRegistry[CanonicalReaderPort]:
    """Create and populate a CanonicalReaderRegistry with the Energy MDM canonical readers."""
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    register_energy_canonical_readers(registry)
    return registry


__all__ = [
    "SqlAlchemyBillingReadingCanonicalReader",
    "SqlAlchemyMeterReadingCanonicalReader",
    "SqlAlchemyServicePointCanonicalReader",
    "create_default_canonical_reader_registry",
    "register_energy_canonical_readers",
]
