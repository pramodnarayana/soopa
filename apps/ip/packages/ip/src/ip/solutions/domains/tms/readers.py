"""CanonicalReaderPort adapters for TMS Logistics tables (`tms_loads`, `tms_carriers`)."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.normalization.registries import CanonicalReaderRegistry
from ip.engine.ports.outbound.canonical_reader_port import CanonicalReaderPort
from ip.solutions.domains.tms.canonical import TmsEntityType, TmsIdPrefix
from ip.solutions.domains.tms.models import TmsCarrierRecord, TmsLoadRecord


def _require_async_session(session: object) -> AsyncSession:
    if not isinstance(session, AsyncSession):
        raise TypeError(
            f"SqlAlchemyTmsCanonicalReader requires AsyncSession, got {type(session).__name__}"
        )
    return session


def _load_to_normalized_record(orm: TmsLoadRecord) -> NormalizedRecord:
    return NormalizedRecord(
        id=orm.id,
        tenant_id=orm.tenant_id,
        trace_id=orm.trace_id,
        correlation_id=orm.correlation_id,
        parent_trace_id=orm.parent_trace_id,
        original_trace_id=orm.original_trace_id,
        replay_count=orm.replay_count,
        connection_id=orm.source_connection_id,
        canonical_type=TmsEntityType.TMS_LOAD.value,
        source_id=orm.load_reference_number,
        canonical_data={
            "load_reference_number": orm.load_reference_number,
            "carrier_scac": orm.carrier_scac,
            "origin_city": orm.origin_city,
            "origin_state": orm.origin_state,
            "destination_city": orm.destination_city,
            "destination_state": orm.destination_state,
            "status": orm.status,
            "total_weight_lbs": orm.total_weight_lbs,
            "freight_charge_usd": float(orm.freight_charge_usd),
            "pickup_scheduled_at": (
                orm.pickup_scheduled_at.isoformat() if orm.pickup_scheduled_at else None
            ),
            "delivery_scheduled_at": (
                orm.delivery_scheduled_at.isoformat() if orm.delivery_scheduled_at else None
            ),
            "canonical_id": orm.id,
        },
        normalized_at=orm.updated_at,
    )


def _carrier_to_normalized_record(orm: TmsCarrierRecord) -> NormalizedRecord:
    return NormalizedRecord(
        id=orm.id,
        tenant_id=orm.tenant_id,
        trace_id=orm.trace_id,
        correlation_id=orm.correlation_id,
        parent_trace_id=orm.parent_trace_id,
        original_trace_id=orm.original_trace_id,
        replay_count=orm.replay_count,
        connection_id=orm.source_connection_id,
        canonical_type=TmsEntityType.TMS_CARRIER.value,
        source_id=orm.scac_code,
        canonical_data={
            "scac_code": orm.scac_code,
            "carrier_name": orm.carrier_name,
            "dot_number": orm.dot_number,
            "mc_number": orm.mc_number,
            "safety_rating": orm.safety_rating,
            "status": orm.status,
            "canonical_id": orm.id,
        },
        normalized_at=orm.updated_at,
    )


class SqlAlchemyTmsLoadCanonicalReader(CanonicalReaderPort):
    """Reads normalized `TMS_LOAD` entities directly from `public.tms_loads`."""

    @property
    def canonical_type(self) -> str:
        return TmsEntityType.TMS_LOAD.value

    @property
    def id_prefix(self) -> str:
        return TmsIdPrefix.TMS_LOAD.value

    async def get_by_id(
        self,
        session: object,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        async_session = _require_async_session(session)
        stmt = (
            select(TmsLoadRecord)
            .where(TmsLoadRecord.tenant_id == tenant_id, TmsLoadRecord.id == record_id)
            .limit(1)
        )
        orm = (await async_session.execute(stmt)).scalars().first()
        return _load_to_normalized_record(orm) if orm is not None else None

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
        stmt = select(TmsLoadRecord).where(
            TmsLoadRecord.tenant_id == tenant_id,
            TmsLoadRecord.id.in_(tuple(record_ids)),
        )
        if connection_id is not None:
            stmt = stmt.where(TmsLoadRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(TmsLoadRecord.updated_at.desc(), TmsLoadRecord.id.desc())
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_load_to_normalized_record(r) for r in rows]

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
            select(TmsLoadRecord)
            .where(TmsLoadRecord.tenant_id == tenant_id, TmsLoadRecord.trace_id == trace_id)
            .order_by(TmsLoadRecord.updated_at.desc(), TmsLoadRecord.id.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_load_to_normalized_record(r) for r in rows]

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
        stmt = select(TmsLoadRecord).where(TmsLoadRecord.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(TmsLoadRecord.source_connection_id == connection_id)
        stmt = (
            stmt.order_by(TmsLoadRecord.updated_at.desc(), TmsLoadRecord.id.desc())
            .offset(offset)
            .limit(limit)
        )
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_load_to_normalized_record(r) for r in rows]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(TmsLoadRecord).where(
            TmsLoadRecord.tenant_id == tenant_id,
            TmsLoadRecord.load_reference_number == source_id,
        )
        if connection_id is not None:
            stmt = stmt.where(TmsLoadRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(TmsLoadRecord.updated_at.desc())
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_load_to_normalized_record(r) for r in rows]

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
        stmt = select(TmsLoadRecord).where(
            TmsLoadRecord.tenant_id == tenant_id,
            TmsLoadRecord.source_connection_id == connection_id,
            TmsLoadRecord.status != "DELETED",
        )
        if after_source_id is not None:
            stmt = stmt.where(TmsLoadRecord.load_reference_number > after_source_id)
        stmt = stmt.order_by(TmsLoadRecord.load_reference_number.asc()).limit(limit)
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_load_to_normalized_record(r) for r in rows]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        if not natural_keys:
            return {}
        async_session = _require_async_session(session)
        col: InstrumentedAttribute[str] | InstrumentedAttribute[str | None]
        if natural_key_field in ("load_reference_number", "reference_number", "load_id"):
            col = TmsLoadRecord.load_reference_number
        elif natural_key_field == "carrier_scac":
            col = TmsLoadRecord.carrier_scac
        else:
            return {}
        stmt = (
            select(col, TmsLoadRecord.load_reference_number)
            .distinct(col)
            .where(
                TmsLoadRecord.tenant_id == tenant_id,
                TmsLoadRecord.source_connection_id == connection_id,
                TmsLoadRecord.status != "DELETED",
                col.in_(list(natural_keys)),
            )
            .order_by(col.asc(), TmsLoadRecord.updated_at.desc(), TmsLoadRecord.id.asc())
        )
        rows = (await async_session.execute(stmt)).all()
        return {str(key): str(src_id) for key, src_id in rows if key is not None}


class SqlAlchemyTmsCarrierCanonicalReader(CanonicalReaderPort):
    """Reads normalized `TMS_CARRIER` entities directly from `public.tms_carriers`."""

    @property
    def canonical_type(self) -> str:
        return TmsEntityType.TMS_CARRIER.value

    @property
    def id_prefix(self) -> str:
        return TmsIdPrefix.TMS_CARRIER.value

    async def get_by_id(
        self,
        session: object,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        async_session = _require_async_session(session)
        stmt = (
            select(TmsCarrierRecord)
            .where(TmsCarrierRecord.tenant_id == tenant_id, TmsCarrierRecord.id == record_id)
            .limit(1)
        )
        orm = (await async_session.execute(stmt)).scalars().first()
        return _carrier_to_normalized_record(orm) if orm is not None else None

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
        stmt = select(TmsCarrierRecord).where(
            TmsCarrierRecord.tenant_id == tenant_id,
            TmsCarrierRecord.id.in_(tuple(record_ids)),
        )
        if connection_id is not None:
            stmt = stmt.where(TmsCarrierRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(TmsCarrierRecord.updated_at.desc(), TmsCarrierRecord.id.desc())
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_carrier_to_normalized_record(r) for r in rows]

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
            select(TmsCarrierRecord)
            .where(TmsCarrierRecord.tenant_id == tenant_id, TmsCarrierRecord.trace_id == trace_id)
            .order_by(TmsCarrierRecord.updated_at.desc(), TmsCarrierRecord.id.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_carrier_to_normalized_record(r) for r in rows]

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
        stmt = select(TmsCarrierRecord).where(TmsCarrierRecord.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(TmsCarrierRecord.source_connection_id == connection_id)
        stmt = (
            stmt.order_by(TmsCarrierRecord.updated_at.desc(), TmsCarrierRecord.id.desc())
            .offset(offset)
            .limit(limit)
        )
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_carrier_to_normalized_record(r) for r in rows]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        async_session = _require_async_session(session)
        stmt = select(TmsCarrierRecord).where(
            TmsCarrierRecord.tenant_id == tenant_id,
            TmsCarrierRecord.scac_code == source_id,
        )
        if connection_id is not None:
            stmt = stmt.where(TmsCarrierRecord.source_connection_id == connection_id)
        stmt = stmt.order_by(TmsCarrierRecord.updated_at.desc())
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_carrier_to_normalized_record(r) for r in rows]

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
        stmt = select(TmsCarrierRecord).where(
            TmsCarrierRecord.tenant_id == tenant_id,
            TmsCarrierRecord.source_connection_id == connection_id,
            TmsCarrierRecord.status != "DELETED",
        )
        if after_source_id is not None:
            stmt = stmt.where(TmsCarrierRecord.scac_code > after_source_id)
        stmt = stmt.order_by(TmsCarrierRecord.scac_code.asc()).limit(limit)
        rows = (await async_session.execute(stmt)).scalars().all()
        return [_carrier_to_normalized_record(r) for r in rows]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        if not natural_keys:
            return {}
        async_session = _require_async_session(session)
        col: InstrumentedAttribute[str] | InstrumentedAttribute[str | None]
        if natural_key_field in ("scac_code", "scac"):
            col = TmsCarrierRecord.scac_code
        elif natural_key_field == "dot_number":
            col = TmsCarrierRecord.dot_number
        elif natural_key_field == "mc_number":
            col = TmsCarrierRecord.mc_number
        else:
            return {}
        stmt = (
            select(col, TmsCarrierRecord.scac_code)
            .distinct(col)
            .where(
                TmsCarrierRecord.tenant_id == tenant_id,
                TmsCarrierRecord.source_connection_id == connection_id,
                TmsCarrierRecord.status != "DELETED",
                col.in_(list(natural_keys)),
            )
            .order_by(col.asc(), TmsCarrierRecord.updated_at.desc(), TmsCarrierRecord.id.asc())
        )
        rows = (await async_session.execute(stmt)).all()
        return {str(key): str(src_id) for key, src_id in rows if key is not None}


def register_tms_canonical_readers(
    registry: CanonicalReaderRegistry[CanonicalReaderPort],
) -> None:
    """Register TMS Load and Carrier CanonicalReaderPort implementations."""
    registry.register(SqlAlchemyTmsLoadCanonicalReader())
    registry.register(SqlAlchemyTmsCarrierCanonicalReader())


__all__ = [
    "SqlAlchemyTmsCarrierCanonicalReader",
    "SqlAlchemyTmsLoadCanonicalReader",
    "register_tms_canonical_readers",
]
