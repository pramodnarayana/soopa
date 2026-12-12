"""Narrow synchronous outbound ports and Blueprint bindings for plain Python Integration Handlers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Protocol

from orchestration.domain.exceptions import DagValidationError
from orchestration.domain.exceptions import Result as OrchestrationResult
from orchestration.domain.handler import HandlerExecutionScope, HandlerPriority, HandlerSpec
from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.exceptions import InvalidStitchBindingsError, Result
from ip.engine.domain.mapping.mapping_spec import MappingSpec
from ip.engine.domain.stitch.blueprint import BlueprintManifest

STITCH_BINDINGS_CONTEXT_KEY = "ip_stitch_bindings"


class HandlerPortErrorCode(StrEnum):
    """Typed error codes returned or raised by synchronous Integration Handler outbound ports."""

    UPSTREAM_5XX = "UPSTREAM_5XX"
    RATE_LIMITED = "RATE_LIMITED"
    TIMEOUT = "TIMEOUT"
    CONNECTION_ERROR = "CONNECTION_ERROR"


class HandlerTag(StrEnum):
    """Declarative capability tags attached to registered IP Job Handlers."""

    GEM_LINK = "ip.gem"


class RetryablePortError(Exception):
    """Typed transient transport failure raised by sync port bridges for automatic backoff retry."""

    def __init__(
        self,
        message: str,
        *,
        error_code: HandlerPortErrorCode | str = HandlerPortErrorCode.UPSTREAM_5XX,
        retry_after: timedelta | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = (
            error_code.value if isinstance(error_code, HandlerPortErrorCode) else error_code
        )
        self.retry_after = retry_after


@dataclass(frozen=True)
class BoundConnection:
    """Hydrated connection reference bound to a Blueprint slot."""

    connection_id: str
    app_id: str = ""


@dataclass(frozen=True)
class StitchBindingsView:
    """Immutable start-time snapshot of a Stitch's connection bindings and typed config."""

    stitch_id: str = ""
    blueprint_id: str = ""
    bindings: Mapping[str, tuple[BoundConnection, ...]] = field(default_factory=dict)
    config: JsonDict = field(default_factory=dict)
    mapping_spec_id: str | None = None
    source_connection_entity_id: str | None = None
    source_canonical_type: str | None = None

    def get_connection(self, slot_key: str) -> BoundConnection | None:
        items = self.bindings.get(slot_key, ())
        return items[0] if items else None

    def connection_id(self, slot_key: str) -> str | None:
        conn = self.get_connection(slot_key)
        return conn.connection_id if conn is not None else None

    def connections(self, slot_key: str) -> tuple[BoundConnection, ...]:
        return self.bindings.get(slot_key, ())

    def connection_ids(self, slot_key: str) -> tuple[str, ...]:
        return tuple(c.connection_id for c in self.bindings.get(slot_key, ()))

    def authorized_connection_ids(self) -> frozenset[str]:
        return frozenset(c.connection_id for items in self.bindings.values() for c in items)

    def require_connection(
        self, slot_key: str
    ) -> Result[BoundConnection, InvalidStitchBindingsError]:
        conn = self.get_connection(slot_key)
        if conn is None:
            return Result.fail(
                InvalidStitchBindingsError.missing_required_slot(self.stitch_id, slot_key)
            )
        return Result.ok(conn)

    def to_context_metadata(self) -> JsonDict:
        """Serializes this view into a pure JSON dict for orchestration context_metadata."""
        serialized_bindings: JsonDict = {}
        for slot_key, conns in sorted(self.bindings.items()):
            slot_entries: list[JsonValue] = [
                {"connection_id": c.connection_id, "app_id": c.app_id} for c in conns
            ]
            serialized_bindings[slot_key] = slot_entries
        return {
            STITCH_BINDINGS_CONTEXT_KEY: {
                "stitch_id": self.stitch_id,
                "blueprint_id": self.blueprint_id,
                "bindings": serialized_bindings,
                "config": dict(self.config),
                "mapping_spec_id": self.mapping_spec_id,
                "source_connection_entity_id": self.source_connection_entity_id,
                "source_canonical_type": self.source_canonical_type,
            }
        }

    @classmethod
    def from_context_metadata(cls, context_metadata: Mapping[str, JsonValue]) -> StitchBindingsView:
        """Hydrates a StitchBindingsView from orchestration HandlerExecutionScope.context_metadata."""
        raw = context_metadata.get(STITCH_BINDINGS_CONTEXT_KEY)
        if not isinstance(raw, dict):
            return cls()
        raw_bindings = raw.get("bindings")
        parsed_bindings: dict[str, tuple[BoundConnection, ...]] = {}
        if isinstance(raw_bindings, dict):
            for slot_key, entries in raw_bindings.items():
                if not isinstance(slot_key, str) or not isinstance(entries, list):
                    continue
                slot_conns: list[BoundConnection] = []
                for entry in entries:
                    if isinstance(entry, dict):
                        cid = entry.get("connection_id")
                        aid = entry.get("app_id")
                        if isinstance(cid, str) and cid.strip():
                            slot_conns.append(
                                BoundConnection(
                                    connection_id=cid.strip(),
                                    app_id=aid.strip() if isinstance(aid, str) else "",
                                )
                            )
                    elif isinstance(entry, str) and entry.strip():
                        slot_conns.append(BoundConnection(connection_id=entry.strip()))
                if slot_conns:
                    parsed_bindings[slot_key] = tuple(slot_conns)

        raw_config = raw.get("config")
        raw_mapping = raw.get("mapping_spec_id")
        raw_source_ent = raw.get("source_connection_entity_id")
        raw_source_ct = raw.get("source_canonical_type")
        return cls(
            stitch_id=str(raw.get("stitch_id") or ""),
            blueprint_id=str(raw.get("blueprint_id") or ""),
            bindings=parsed_bindings,
            config=dict(raw_config) if isinstance(raw_config, dict) else {},
            mapping_spec_id=raw_mapping if isinstance(raw_mapping, str) else None,
            source_connection_entity_id=(
                raw_source_ent if isinstance(raw_source_ent, str) else None
            ),
            source_canonical_type=raw_source_ct if isinstance(raw_source_ct, str) else None,
        )


@dataclass(frozen=True)
class DeliveryResult:
    """Typed delivery result returned by HttpClient/SftpClient/KafkaProducer."""

    external_id: str | None = None
    status_code: int = 200
    retry_after: timedelta | None = None
    metadata: JsonDict = field(default_factory=dict)
    response_body: JsonDict | None = None
    connection_id: str | None = None


@dataclass(frozen=True)
class WaitForGem:
    """Explicit return value parking the job durably until a GEM crosswalk arrives."""

    entity: str
    source_id: str
    source_connection_id: str = ""
    dest_connection_id: str = ""
    timeout: timedelta = timedelta(minutes=30)


@dataclass(frozen=True)
class RetryLater:
    """Explicit return value requesting durable backoff retry without raising exceptions."""

    message: str
    retry_after: timedelta | None = None
    error_code: HandlerPortErrorCode | str = HandlerPortErrorCode.UPSTREAM_5XX


HandlerReturnValue = DeliveryResult | WaitForGem | RetryLater | JsonDict | None


def resolve_gem_source_connection_id(
    explicit_source_connection_id: str,
    payload: JsonDict,
) -> str:
    """Single source of truth resolving GEM `source_connection_id` from explicit arg or event payload."""
    cleaned = explicit_source_connection_id.strip()
    if cleaned:
        return cleaned
    raw_src = (
        payload.get("source_connection_id")
        or payload.get("_source_connection_id")
        or payload.get("connection_id")
    )
    if isinstance(raw_src, str) and raw_src.strip():
        return raw_src.strip()
    return ""


class HttpClient(Protocol):
    """Synchronous connection-scoped HTTP client (secrets/OAuth2 injected by Platform)."""

    def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult: ...

    def send(self, request: JsonDict) -> DeliveryResult: ...


class SftpClient(Protocol):
    """Synchronous connection-scoped SFTP client."""

    def upload(self, bundle: JsonDict) -> DeliveryResult: ...

    def download(self, path: str) -> bytes: ...


class KafkaProducer(Protocol):
    """Synchronous connection-scoped Kafka batch producer."""

    def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult: ...


class GemClient(Protocol):
    """Synchronous tenant-scoped GEM crosswalk reader and linker."""

    def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
    ) -> str | None: ...

    def link(
        self,
        entity: str,
        source_id: str,
        dest_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
        natural_key: str | None = None,
        canonical_id: str | None = None,
    ) -> str: ...


class BlobStorage(Protocol):
    """Synchronous S3/blob document helper for binary payloads and document operations."""

    def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict: ...

    def get_bytes(self, uri: str) -> bytes: ...

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> str: ...


class JobSpawner(Protocol):
    """Synchronous durable child-job spawner (supports fan-out and durable delays)."""

    def spawn(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str: ...

    def schedule_delayed(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        delay: timedelta,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str: ...


class ReplicaReader(Protocol):
    """Synchronous query & state-snapshot port over L2 replica_records."""

    def get(
        self,
        *,
        stream: str,
        external_id: str,
        connection_id: str | None = None,
    ) -> JsonDict | None: ...

    def upsert(
        self,
        *,
        stream: str,
        external_id: str,
        data: JsonDict,
        connection_id: str | None = None,
    ) -> None: ...


class NotificationSender(Protocol):
    """Synchronous Stage-1 Notification pipeline emitter."""

    def emit(self, *, event_type: str, payload: JsonDict) -> None: ...


class MappingSpecReader(Protocol):
    """Synchronous tenant-scoped reader for locally replicated declarative MappingSpecs."""

    def get_active_spec(self, mapping_spec_id: str) -> MappingSpec | None: ...


@dataclass(frozen=True)
class HandlerPorts:
    """Internal Composition-Root bundle unpacking individual sync tools into developer handlers."""

    http: HttpClient
    gem: GemClient
    sftp: SftpClient
    kafka: KafkaProducer
    blobs: BlobStorage
    jobs: JobSpawner
    replicas: ReplicaReader
    notify: NotificationSender
    mapping_specs: MappingSpecReader | None = None
    bindings: StitchBindingsView = field(default_factory=StitchBindingsView)
    _http_for_fn: Callable[[str], HttpClient] | None = None
    _sftp_for_fn: Callable[[str], SftpClient] | None = None
    _kafka_for_fn: Callable[[str], KafkaProducer] | None = None

    def http_for(self, connection_id: str) -> HttpClient:
        """Returns a connection-scoped HttpClient bound to the given authorized connection_id."""
        if self._http_for_fn is not None:
            return self._http_for_fn(connection_id)
        return self.http

    def sftp_for(self, connection_id: str) -> SftpClient:
        """Returns a connection-scoped SftpClient bound to the given authorized connection_id."""
        if self._sftp_for_fn is not None:
            return self._sftp_for_fn(connection_id)
        return self.sftp

    def kafka_for(self, connection_id: str) -> KafkaProducer:
        """Returns a connection-scoped KafkaProducer bound to the given authorized connection_id."""
        if self._kafka_for_fn is not None:
            return self._kafka_for_fn(connection_id)
        return self.kafka


IpHandlerBinding = Callable[[JsonDict, HandlerPorts], HandlerReturnValue]
HandlerPortsFactory = Callable[[HandlerExecutionScope, JsonDict], HandlerPorts]


class IpHandlerRegistrarPort(Protocol):
    """Abstract registration port so vertical solution domains never import concrete engine adapters."""

    def register(
        self,
        handler_id: str,
        fn: IpHandlerBinding,
        *,
        name: str,
        description: str = "",
        priority: HandlerPriority = HandlerPriority.REALTIME,
        timeout: timedelta = timedelta(minutes=2),
        tags: Sequence[HandlerTag] = (),
        manifest: BlueprintManifest | None = None,
    ) -> OrchestrationResult[HandlerSpec, DagValidationError]: ...

    def list_handlers(self) -> tuple[HandlerSpec, ...]: ...


__all__ = [
    "STITCH_BINDINGS_CONTEXT_KEY",
    "BlobStorage",
    "BoundConnection",
    "DeliveryResult",
    "GemClient",
    "HandlerPortErrorCode",
    "HandlerPorts",
    "HandlerPortsFactory",
    "HandlerReturnValue",
    "HandlerTag",
    "HttpClient",
    "IpHandlerBinding",
    "IpHandlerRegistrarPort",
    "JobSpawner",
    "KafkaProducer",
    "MappingSpecReader",
    "NotificationSender",
    "ReplicaReader",
    "RetryLater",
    "RetryablePortError",
    "SftpClient",
    "StitchBindingsView",
    "WaitForGem",
    "resolve_gem_source_connection_id",
]
