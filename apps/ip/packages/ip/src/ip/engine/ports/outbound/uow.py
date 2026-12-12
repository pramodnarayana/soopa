"""Unit of Work outbound ports for Integration Platform Control Plane and Data Plane."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from seedwork.events import EventEnvelope
from seedwork.uow import UnitOfWorkPort
from strace.ports import TraceRepositoryPort

from ip.engine.domain.exceptions import Result, TenantShardNotFoundError
from ip.engine.domain.replay.ports import IpReplayLedgerRepositoryPort
from ip.engine.ports.outbound.batch_manifest_repository_port import BatchManifestRepositoryPort
from ip.engine.ports.outbound.connection_entity_repository_port import (
    ConnectionEntityRepositoryPort,
)
from ip.engine.ports.outbound.connection_policy_repository_port import (
    ConnectionPolicyRepositoryPort,
)
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.inbound_record_repository_port import InboundRecordRepositoryPort
from ip.engine.ports.outbound.mapping_spec_repository_port import (
    MappingSpecRepositoryPort,
)
from ip.engine.ports.outbound.normalization_ledger_repository_port import (
    NormalizationLedgerRepositoryPort,
)
from ip.engine.ports.outbound.normalization_rejection_repository_port import (
    NormalizationRejectionRepositoryPort,
)
from ip.engine.ports.outbound.normalized_record_repository_port import (
    NormalizedRecordRepositoryPort,
)
from ip.engine.ports.outbound.outbound_record_repository_port import OutboundRecordRepositoryPort
from ip.engine.ports.outbound.pending_reference_repository_port import (
    PendingReferenceRepositoryPort,
)
from ip.engine.ports.outbound.quarantine_record_repository_port import (
    QuarantineRecordRepositoryPort,
)
from ip.engine.ports.outbound.replica_record_repository_port import ReplicaRecordRepositoryPort
from ip.engine.ports.outbound.replica_rejection_repository_port import (
    ReplicaRejectionRepositoryPort,
)
from ip.engine.ports.outbound.stitch_repository_port import (
    StitchRepositoryPort,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from ip.engine.ports.outbound.stream_sync_state_repository_port import (
    StreamSyncStateRepositoryPort,
)
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from ip.engine.ports.outbound.trace_dashboard_query_port import TraceDashboardQueryPort
from ip.engine.ports.outbound.webhook_endpoint_repository_port import (
    WebhookEndpointRepositoryPort,
)

TDomainRepo = TypeVar("TDomainRepo")


@dataclass(frozen=True)
class DomainRepositoryKey(Generic[TDomainRepo]):
    """Type-safe lookup token for vertical-domain repositories registered on a Data Plane UoW."""

    name: str
    narrow: Callable[[object], TDomainRepo | None]


class IpControlPlaneUnitOfWorkPort(UnitOfWorkPort, Protocol):
    """Unit of Work Port for the Integration Platform Control Plane (global_db, schema 'ip').

    Exposes abstract Control Plane repository interfaces and transaction lifecycle methods.
    """

    connections: ConnectionRepositoryPort
    connection_policies: ConnectionPolicyRepositoryPort
    entities: ConnectionEntityRepositoryPort
    mapping_specs: MappingSpecRepositoryPort
    stitches: StitchRepositoryPort
    webhook_endpoints: WebhookEndpointRepositoryPort


class IpDataPlaneUnitOfWorkPort(UnitOfWorkPort, Protocol):
    """Unit of Work Port for the Integration Platform Data Plane (tenant shards, public schema).

    Exposes abstract Data Plane repository interfaces and transaction lifecycle methods.
    """

    inbound_records: InboundRecordRepositoryPort
    replica_records: ReplicaRecordRepositoryPort
    replica_rejections: ReplicaRejectionRepositoryPort
    normalized_records: NormalizedRecordRepositoryPort
    entity_maps: GlobalEntityMapRepositoryPort
    outbound_records: OutboundRecordRepositoryPort
    quarantine_records: QuarantineRecordRepositoryPort
    normalization_ledger: NormalizationLedgerRepositoryPort
    normalization_rejections: NormalizationRejectionRepositoryPort
    pending_references: PendingReferenceRepositoryPort
    traces: TraceRepositoryPort
    trace_dashboard: TraceDashboardQueryPort
    batch_manifests: BatchManifestRepositoryPort
    replay_ledger: IpReplayLedgerRepositoryPort
    routing_decisions: StitchRoutingDecisionRepositoryPort
    sync_runs: SyncRunRepositoryPort
    stream_sync_states: StreamSyncStateRepositoryPort

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        """Atomically claims an inbound event idempotency key inside the current transaction.

        Returns True if this is the first time the key is processed, or False if already processed.
        """
        ...

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        """Releases a previously claimed idempotency key when a chunk fails transiently (NACK)."""
        ...

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        """Stages an EventEnvelope into the tenant shard transactional outbox (`public.ip_outbox`)."""
        ...

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        """Acquires a transaction-scoped advisory lock serializing concurrent writers on `lock_key`."""
        ...

    def resolve_domain_repository(
        self, key: DomainRepositoryKey[TDomainRepo]
    ) -> TDomainRepo | None:
        """Resolves a registered vertical-domain repository bound to the current Data Plane UoW."""
        ...


class IpTenantResolverPort(Protocol):
    """Port for resolving an Integration Platform tenant's dedicated Data Plane shard."""

    async def get_all_tenant_ids(self) -> list[str]: ...

    async def resolve_shard(self, tenant_id: str) -> tuple[str, str]: ...

    async def resolve_tenant_shard(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]: ...


class IpDataPlaneUnitOfWorkProviderPort(Protocol):
    """Port for resolving a tenant's Data Plane shard and provisioning a scoped IpDataPlaneUnitOfWorkPort."""

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]: ...

    def get_data_plane_uow(
        self,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> contextlib.AbstractAsyncContextManager[IpDataPlaneUnitOfWorkPort]: ...


__all__ = [
    "DomainRepositoryKey",
    "IpControlPlaneUnitOfWorkPort",
    "IpDataPlaneUnitOfWorkPort",
    "IpDataPlaneUnitOfWorkProviderPort",
    "IpTenantResolverPort",
]
