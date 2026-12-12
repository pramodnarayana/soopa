"""CanonicalWriterPort adapters for Energy Smart Grid MDM tables (`mdm_meter_readings`, `mdm_service_points`, `mdm_billing_readings`)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import structlog
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from ip.engine.domain.normalization.registries import (
    CanonicalWriterRegistry,
)
from ip.engine.ports.outbound.canonical_writer_port import (
    CanonicalWriterPort,
    CanonicalWriterRegistryPort,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkPort
from ip.solutions.domains.energy.canonical import (
    CanonicalBillingReadingDTO,
    CanonicalMeterReadingDTO,
    CanonicalServicePointDTO,
    EnergyEntityType,
    EnergyIdPrefix,
    MeterReadingQualityFlag,
    ServicePointStatus,
)
from ip.solutions.domains.energy.ports import EnergyDomainRepositoryPort
from ip.solutions.domains.numeric import (
    to_finite_float as _parse_float,
)
from ip.solutions.domains.numeric import (
    to_finite_int as _parse_int,
)
from ip.solutions.domains.numeric import (
    to_optional_finite_float as _parse_optional_float,
)

logger = structlog.get_logger(__name__)

EnergyRepoFactory = Callable[[IpDataPlaneUnitOfWorkPort], EnergyDomainRepositoryPort | None]


def _parse_iso_datetime(val: object) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=UTC)
    if isinstance(val, str) and val.strip():
        normalized = val.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError as exc:
            raise ValueError(f"Invalid ISO-8601 timestamp: {val!r}") from exc
    raise ValueError(f"Invalid ISO-8601 timestamp: {val!r}")


def _parse_optional_str(val: object) -> str | None:
    if val is None:
        return None
    text = str(val).strip()
    return text if text else None


def _resolve_canonical_record_id(canonical_id: str | None, *, id_prefix: str) -> str:
    """Uses the L3-resolved canonical_id or allocates an entity-prefixed ID without touching GEM."""
    if canonical_id and canonical_id.strip():
        return canonical_id.strip()
    return generate_id(id_prefix)


def _parse_quality_flag(raw: object) -> str:
    if isinstance(raw, bool):
        return (
            MeterReadingQualityFlag.ESTIMATED.value
            if raw
            else MeterReadingQualityFlag.VALIDATED.value
        )
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return MeterReadingQualityFlag.VALIDATED.value


class SqlAlchemyMeterReadingCanonicalWriter(CanonicalWriterPort):
    """Persists normalized `MDM_METER_READING` entities via an injected `EnergyDomainRepositoryPort` factory."""

    def __init__(self, repo_factory: EnergyRepoFactory) -> None:
        self._repo_factory = repo_factory

    @property
    def canonical_type(self) -> str:
        return EnergyEntityType.MDM_METER_READING.value

    @property
    def id_prefix(self) -> str:
        return EnergyIdPrefix.MDM_READING.value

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
        resolved_canonical_id = _resolve_canonical_record_id(canonical_id, id_prefix=self.id_prefix)

        repo = self._repo_factory(uow)
        if repo is None:
            raise RuntimeError(
                "SqlAlchemyMeterReadingCanonicalWriter requires a bound EnergyDomainRepositoryPort on the UoW."
            )
        reading_dto = CanonicalMeterReadingDTO(
            id=resolved_canonical_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
            source_connection_id=connection_id,
            source_replica_id=replica_id,
            normalizer_id=normalizer_id,
            source_id=source_id,
            meter_serial_number=str(fields.get("meter_serial_number") or source_id),
            service_point_id=_parse_optional_str(fields.get("service_point_id")),
            reading_timestamp=_parse_iso_datetime(fields.get("reading_timestamp")),
            interval_minutes=_parse_int(fields.get("interval_minutes"), 15),
            kwh_delivered=_parse_float(fields.get("kwh_delivered"), 0.0),
            kwh_received=_parse_float(fields.get("kwh_received"), 0.0),
            voltage_avg=_parse_optional_float(fields.get("voltage_avg")),
            quality_flag=_parse_quality_flag(fields.get("quality_flag")),
            recorded_at=datetime.now(UTC),
        )
        persisted_id = await repo.save_meter_reading(reading_dto)

        logger.info(
            "energy_meter_reading_canonical_upserted",
            tenant_id=tenant_id,
            connection_id=connection_id,
            canonical_id=persisted_id,
            source_id=source_id,
            normalizer_id=normalizer_id,
            trace_id=trace_id,
        )
        return persisted_id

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
        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        repo = self._repo_factory(uow)
        if gem is not None and repo is not None:
            await repo.soft_delete_meter_reading_by_id(
                tenant_id=tenant_id,
                reading_id=gem.canonical_id,
                trace_id=trace_id,
                correlation_id=correlation_id,
                parent_trace_id=parent_trace_id,
                original_trace_id=original_trace_id,
                replay_count=replay_count,
            )
            logger.info(
                "energy_meter_reading_canonical_soft_deleted",
                tenant_id=tenant_id,
                canonical_id=gem.canonical_id,
                source_id=source_id,
                trace_id=trace_id,
            )

    async def resolve_id(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
    ) -> str | None:
        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        if gem is None:
            return None
        return gem.canonical_id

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
        if field_name != "service_point_id":
            return
        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        repo = self._repo_factory(uow)
        if gem is not None and repo is not None:
            await repo.update_meter_reading_service_point(
                tenant_id=tenant_id,
                reading_id=gem.canonical_id,
                service_point_id=target_id,
                trace_id=trace_id,
            )
            logger.info(
                "energy_meter_reading_reference_resolved",
                tenant_id=tenant_id,
                canonical_id=gem.canonical_id,
                field_name=field_name,
                target_id=target_id,
                trace_id=trace_id,
            )


class SqlAlchemyServicePointCanonicalWriter(CanonicalWriterPort):
    """Persists normalized `MDM_SERVICE_POINT` entities via an injected `EnergyDomainRepositoryPort` factory."""

    def __init__(self, repo_factory: EnergyRepoFactory) -> None:
        self._repo_factory = repo_factory

    @property
    def canonical_type(self) -> str:
        return EnergyEntityType.MDM_SERVICE_POINT.value

    @property
    def id_prefix(self) -> str:
        return EnergyIdPrefix.MDM_SERVICE_POINT.value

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
        resolved_canonical_id = _resolve_canonical_record_id(canonical_id, id_prefix=self.id_prefix)

        repo = self._repo_factory(uow)
        if repo is None:
            raise RuntimeError(
                "SqlAlchemyServicePointCanonicalWriter requires a bound EnergyDomainRepositoryPort on the UoW."
            )
        sp_dto = CanonicalServicePointDTO(
            id=resolved_canonical_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
            source_connection_id=connection_id,
            source_replica_id=replica_id,
            normalizer_id=normalizer_id,
            service_point_external_id=str(fields.get("service_point_external_id") or source_id),
            meter_serial_number=_parse_optional_str(fields.get("meter_serial_number")),
            customer_external_id=_parse_optional_str(fields.get("customer_external_id")),
            service_address=_parse_optional_str(fields.get("service_address")),
            grid_region=_parse_optional_str(fields.get("grid_region")),
            status=str(fields.get("status") or ServicePointStatus.ACTIVE.value),
            updated_at=datetime.now(UTC),
        )
        persisted_id = await repo.save_service_point(sp_dto)

        logger.info(
            "energy_service_point_canonical_upserted",
            tenant_id=tenant_id,
            connection_id=connection_id,
            canonical_id=persisted_id,
            source_id=source_id,
            normalizer_id=normalizer_id,
            trace_id=trace_id,
        )
        return persisted_id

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
        repo = self._repo_factory(uow)
        if repo is not None:
            await repo.soft_delete_service_point(
                tenant_id=tenant_id,
                service_point_external_id=source_id,
                trace_id=trace_id,
                correlation_id=correlation_id,
                parent_trace_id=parent_trace_id,
                original_trace_id=original_trace_id,
                replay_count=replay_count,
            )
            logger.info(
                "energy_service_point_canonical_soft_deleted",
                tenant_id=tenant_id,
                source_id=source_id,
                trace_id=trace_id,
            )

    async def resolve_id(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
    ) -> str | None:
        repo = self._repo_factory(uow)
        if repo is not None:
            sp = await repo.get_service_point_by_external_id(
                tenant_id=tenant_id,
                service_point_external_id=source_id,
            )
            if sp is not None:
                if sp.status == ServicePointStatus.DELETED.value:
                    return None
                return sp.id

        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        if gem is None:
            return None
        return gem.canonical_id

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
        return None


class SqlAlchemyBillingReadingCanonicalWriter(CanonicalWriterPort):
    """Persists normalized `MDM_BILLING_READING` entities via an injected `EnergyDomainRepositoryPort` factory."""

    def __init__(self, repo_factory: EnergyRepoFactory) -> None:
        self._repo_factory = repo_factory

    @property
    def canonical_type(self) -> str:
        return EnergyEntityType.MDM_BILLING_READING.value

    @property
    def id_prefix(self) -> str:
        return EnergyIdPrefix.MDM_BILLING_READING.value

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
        resolved_canonical_id = _resolve_canonical_record_id(canonical_id, id_prefix=self.id_prefix)

        repo = self._repo_factory(uow)
        if repo is None:
            raise RuntimeError(
                "SqlAlchemyBillingReadingCanonicalWriter requires a bound EnergyDomainRepositoryPort on the UoW."
            )
        reading_id = str(fields.get("reading_id") or source_id)
        meter_serial = str(
            fields.get("meter_serial_number") or fields.get("meter_serial") or source_id
        )
        billing_dto = CanonicalBillingReadingDTO(
            id=resolved_canonical_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
            source_connection_id=connection_id,
            source_replica_id=replica_id,
            normalizer_id=normalizer_id,
            reading_id=reading_id,
            meter_serial_number=meter_serial,
            service_point_id=_parse_optional_str(fields.get("service_point_id")),
            reading_timestamp=_parse_iso_datetime(fields.get("reading_timestamp")),
            kwh_delivered=_parse_float(fields.get("kwh_delivered"), 0.0),
            quality_flag=_parse_quality_flag(fields.get("quality_flag")),
            recorded_at=datetime.now(UTC),
        )
        persisted_id = await repo.save_billing_reading(billing_dto)

        logger.info(
            "energy_billing_reading_canonical_upserted",
            tenant_id=tenant_id,
            connection_id=connection_id,
            canonical_id=persisted_id,
            source_id=source_id,
            normalizer_id=normalizer_id,
            trace_id=trace_id,
        )
        return persisted_id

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
        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        repo = self._repo_factory(uow)
        if gem is not None and repo is not None:
            await repo.soft_delete_billing_reading_by_id(
                tenant_id=tenant_id,
                reading_id=gem.canonical_id,
                trace_id=trace_id,
                correlation_id=correlation_id,
                parent_trace_id=parent_trace_id,
                original_trace_id=original_trace_id,
                replay_count=replay_count,
            )
            logger.info(
                "energy_billing_reading_canonical_soft_deleted",
                tenant_id=tenant_id,
                canonical_id=gem.canonical_id,
                source_id=source_id,
                trace_id=trace_id,
            )

    async def resolve_id(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
    ) -> str | None:
        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        if gem is None:
            return None
        return gem.canonical_id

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
        if field_name != "service_point_id":
            return
        gem = await uow.entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=self.canonical_type,
            source_connection_id=connection_id,
            source_entity_id=source_id,
        )
        repo = self._repo_factory(uow)
        if gem is not None and repo is not None:
            await repo.update_billing_reading_service_point(
                tenant_id=tenant_id,
                reading_id=gem.canonical_id,
                service_point_id=target_id,
                trace_id=trace_id,
            )
            logger.info(
                "energy_billing_reading_reference_resolved",
                tenant_id=tenant_id,
                canonical_id=gem.canonical_id,
                field_name=field_name,
                target_id=target_id,
                trace_id=trace_id,
            )


def register_energy_canonical_writers(
    registry: CanonicalWriterRegistryPort,
    repo_factory: EnergyRepoFactory,
) -> None:
    """Register Energy Smart Grid MDM canonical writers (`MDM_METER_READING`, `MDM_SERVICE_POINT`, `MDM_BILLING_READING`)."""
    registry.register(SqlAlchemyMeterReadingCanonicalWriter(repo_factory=repo_factory))
    registry.register(SqlAlchemyServicePointCanonicalWriter(repo_factory=repo_factory))
    registry.register(SqlAlchemyBillingReadingCanonicalWriter(repo_factory=repo_factory))


def create_default_canonical_writer_registry(
    repo_factory: EnergyRepoFactory,
) -> CanonicalWriterRegistry[CanonicalWriterPort]:
    """Create and populate a CanonicalWriterRegistry with the Energy MDM canonical writers."""
    registry: CanonicalWriterRegistry[CanonicalWriterPort] = CanonicalWriterRegistry()
    register_energy_canonical_writers(registry, repo_factory=repo_factory)
    return registry


__all__ = [
    "EnergyRepoFactory",
    "SqlAlchemyBillingReadingCanonicalWriter",
    "SqlAlchemyMeterReadingCanonicalWriter",
    "SqlAlchemyServicePointCanonicalWriter",
    "create_default_canonical_writer_registry",
    "register_energy_canonical_writers",
]
