"""Engine database migration registry defining the engine's core Data Plane migration module."""

from __future__ import annotations

from pathlib import Path

import ip.engine.adapters.outbound.database.models.data_plane
from ip.engine.ports.outbound.domain_migration_port import DomainMigrationModule

_BASE_DIR = Path(__file__).resolve().parent

ENGINE_CORE = DomainMigrationModule(
    branch_label="engine",
    orm_module=ip.engine.adapters.outbound.database.models.data_plane,
    versions_dir=_BASE_DIR / "versions",
    owned_tables=(
        "inbound_records",
        "replica_records",
        "replica_rejections",
        "normalization_ledger",
        "normalization_rejections",
        "pending_references",
        "global_entity_map",
        "outbound_records",
        "quarantine_records",
        "ip_trace_events",
        "ip_outbox",
        "ip_processed_events",
        "ip_batch_manifests",
        "ip_replay_ledger",
        "ip_stitch_routing_decisions",
        "sync_runs",
        "stream_sync_state",
    ),
)

__all__ = [
    "ENGINE_CORE",
    "DomainMigrationModule",
]
