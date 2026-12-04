"""Interface-segregated port for querying and updating L2 ReplicaRecord snapshots by stream and key."""

from __future__ import annotations

from typing import Protocol

from seedwork.domain.types import JsonDict

from ip.engine.domain.replication.replica_record import ReplicaRecord


class ReplicaLookupPort(Protocol):
    """Interface-segregated port for querying and persisting L2 ReplicaRecord snapshots."""

    async def get_by_key(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
        record_key: str,
    ) -> ReplicaRecord | None: ...

    async def get_latest_by_stream_key(
        self,
        tenant_id: str,
        stream: str,
        record_key: str,
    ) -> ReplicaRecord | None: ...

    async def upsert_snapshot(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        record_key: str,
        data: JsonDict,
        trace_id: str,
        correlation_id: str | None = None,
    ) -> ReplicaRecord: ...
