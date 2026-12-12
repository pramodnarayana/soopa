"""CanonicalWriterPort adapters for TMS Logistics tables (`tms_loads`, `tms_carriers`)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import structlog
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from ip.engine.domain.normalization.registries import CanonicalWriterRegistry
from ip.engine.ports.outbound.canonical_writer_port import CanonicalWriterPort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkPort
from ip.solutions.domains.numeric import to_finite_float
from ip.solutions.domains.tms.canonical import (
    CanonicalCarrierDTO,
    CanonicalLoadDTO,
    TmsEntityType,
    TmsIdPrefix,
)
from ip.solutions.domains.tms.ports import TMS_DOMAIN_REPOSITORY_KEY, TmsDomainRepositoryPort

logger = structlog.get_logger(__name__)

TmsRepoFactory = Callable[[IpDataPlaneUnitOfWorkPort], TmsDomainRepositoryPort | None]


def _default_tms_repo_factory(uow: IpDataPlaneUnitOfWorkPort) -> TmsDomainRepositoryPort | None:
    return uow.resolve_domain_repository(TMS_DOMAIN_REPOSITORY_KEY)


def _parse_optional_datetime(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


class SqlAlchemyTmsLoadCanonicalWriter(CanonicalWriterPort):
    """CanonicalWriterPort persisting `TMS_LOAD` drafts into `public.tms_loads`."""

    def __init__(self, *, repo_factory: TmsRepoFactory = _default_tms_repo_factory) -> None:
        self._repo_factory = repo_factory

    @property
    def canonical_type(self) -> str:
        return TmsEntityType.TMS_LOAD.value

    @property
    def id_prefix(self) -> str:
        return TmsIdPrefix.TMS_LOAD.value

    async def upsert(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        fields: JsonDict,
        extensions: JsonDict,
        trace_id: str,
        normalizer_id: str,
        replica_id: str,
        replica_version: int,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
        canonical_id: str | None = None,
    ) -> str:
        _ = (extensions, normalizer_id, replica_version)
        resolved_id = (
            canonical_id.strip()
            if canonical_id and canonical_id.strip()
            else generate_id(self.id_prefix)
        )
        repo = self._repo_factory(uow)
        if repo is None:
            logger.error(
                "tms_load_canonical_writer_missing_repo",
                tenant_id=tenant_id,
                connection_id=connection_id,
                source_id=source_id,
                trace_id=trace_id,
            )
            raise RuntimeError(
                "SqlAlchemyTmsLoadCanonicalWriter requires a bound TmsDomainRepositoryPort on the UoW."
            )

        load_ref = str(fields.get("load_reference_number") or source_id).strip() or source_id
        carrier_scac_raw = fields.get("carrier_scac")
        carrier_scac = (
            str(carrier_scac_raw).strip()
            if carrier_scac_raw is not None and str(carrier_scac_raw).strip()
            else None
        )
        weight_lbs = to_finite_float(fields.get("total_weight_lbs"), 0.0)
        charge_float = to_finite_float(fields.get("freight_charge_usd"), 0.0)

        dto = CanonicalLoadDTO(
            id=resolved_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id or load_ref,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id or trace_id,
            replay_count=replay_count,
            source_connection_id=connection_id,
            source_replica_id=replica_id,
            load_reference_number=load_ref,
            carrier_scac=carrier_scac,
            origin_city=str(fields.get("origin_city") or "UNKNOWN"),
            origin_state=str(fields.get("origin_state") or "NA"),
            destination_city=str(fields.get("destination_city") or "UNKNOWN"),
            destination_state=str(fields.get("destination_state") or "NA"),
            status=str(fields.get("status") or "TENDERED"),
            total_weight_lbs=weight_lbs,
            freight_charge_usd=Decimal(f"{charge_float:.2f}"),
            pickup_scheduled_at=_parse_optional_datetime(fields.get("pickup_scheduled_at")),
            delivery_scheduled_at=_parse_optional_datetime(fields.get("delivery_scheduled_at")),
            updated_at=datetime.now(UTC),
        )
        return await repo.save_load(dto)

    async def soft_delete(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        trace_id: str,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
    ) -> None:
        _ = connection_id
        repo = self._repo_factory(uow)
        if repo is None:
            raise RuntimeError(
                "SqlAlchemyTmsLoadCanonicalWriter requires a bound TmsDomainRepositoryPort on the UoW."
            )
        await repo.soft_delete_load(
            tenant_id=tenant_id,
            load_reference_number=source_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
        )

    async def resolve_id(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
    ) -> str | None:
        entry = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        return entry.canonical_id if entry is not None else None

    async def resolve_reference(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        field_name: str,
        target_id: str,
        trace_id: str,
    ) -> None:
        _ = (uow, tenant_id, connection_id, source_id, field_name, target_id, trace_id)


class SqlAlchemyTmsCarrierCanonicalWriter(CanonicalWriterPort):
    """CanonicalWriterPort persisting `TMS_CARRIER` drafts into `public.tms_carriers`."""

    def __init__(self, *, repo_factory: TmsRepoFactory = _default_tms_repo_factory) -> None:
        self._repo_factory = repo_factory

    @property
    def canonical_type(self) -> str:
        return TmsEntityType.TMS_CARRIER.value

    @property
    def id_prefix(self) -> str:
        return TmsIdPrefix.TMS_CARRIER.value

    async def upsert(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        fields: JsonDict,
        extensions: JsonDict,
        trace_id: str,
        normalizer_id: str,
        replica_id: str,
        replica_version: int,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
        canonical_id: str | None = None,
    ) -> str:
        _ = (extensions, normalizer_id, replica_version)
        resolved_id = (
            canonical_id.strip()
            if canonical_id and canonical_id.strip()
            else generate_id(self.id_prefix)
        )
        repo = self._repo_factory(uow)
        if repo is None:
            logger.error(
                "tms_carrier_canonical_writer_missing_repo",
                tenant_id=tenant_id,
                connection_id=connection_id,
                source_id=source_id,
                trace_id=trace_id,
            )
            raise RuntimeError(
                "SqlAlchemyTmsCarrierCanonicalWriter requires a bound TmsDomainRepositoryPort on the UoW."
            )

        scac = str(fields.get("scac_code") or source_id).strip() or source_id
        dot_raw = fields.get("dot_number")
        mc_raw = fields.get("mc_number")
        rating_raw = fields.get("safety_rating")

        dto = CanonicalCarrierDTO(
            id=resolved_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id or scac,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id or trace_id,
            replay_count=replay_count,
            source_connection_id=connection_id,
            source_replica_id=replica_id,
            scac_code=scac,
            carrier_name=str(fields.get("carrier_name") or scac),
            dot_number=str(dot_raw).strip()
            if dot_raw is not None and str(dot_raw).strip()
            else None,
            mc_number=str(mc_raw).strip() if mc_raw is not None and str(mc_raw).strip() else None,
            safety_rating=(
                str(rating_raw).strip()
                if rating_raw is not None and str(rating_raw).strip()
                else None
            ),
            status=str(fields.get("status") or "ACTIVE"),
            updated_at=datetime.now(UTC),
        )
        return await repo.save_carrier(dto)

    async def soft_delete(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        trace_id: str,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
    ) -> None:
        _ = connection_id
        repo = self._repo_factory(uow)
        if repo is None:
            raise RuntimeError(
                "SqlAlchemyTmsCarrierCanonicalWriter requires a bound TmsDomainRepositoryPort on the UoW."
            )
        await repo.soft_delete_carrier(
            tenant_id=tenant_id,
            scac_code=source_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
        )

    async def resolve_id(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
    ) -> str | None:
        entry = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        return entry.canonical_id if entry is not None else None

    async def resolve_reference(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        field_name: str,
        target_id: str,
        trace_id: str,
    ) -> None:
        _ = (uow, tenant_id, connection_id, source_id, field_name, target_id, trace_id)


def register_tms_canonical_writers(
    registry: CanonicalWriterRegistry[CanonicalWriterPort],
    *,
    repo_factory: TmsRepoFactory = _default_tms_repo_factory,
) -> None:
    """Register TMS Load and Carrier CanonicalWriterPort implementations."""
    registry.register(SqlAlchemyTmsLoadCanonicalWriter(repo_factory=repo_factory))
    registry.register(SqlAlchemyTmsCarrierCanonicalWriter(repo_factory=repo_factory))


__all__ = [
    "SqlAlchemyTmsCarrierCanonicalWriter",
    "SqlAlchemyTmsLoadCanonicalWriter",
    "register_tms_canonical_writers",
]
