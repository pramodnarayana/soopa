"""Narrow synchronous outbound ports and return types for plain Python Integration Handlers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Protocol

from orchestration.domain.exceptions import DagValidationError, Result
from orchestration.domain.handler import HandlerExecutionScope, HandlerPriority, HandlerSpec
from seedwork.domain.types import JsonDict

from ip.engine.domain.mapping.mapping_spec import MappingSpec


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
class DeliveryResult:
    """Typed delivery result returned by HttpClient/SftpClient/KafkaProducer.

    Non-2xx status codes are automatically translated by `IpHandlerRegistry`:
    - 2xx -> HandlerCompleted (triggers automatic GEM link when handler tags include `HandlerTag.GEM_LINK`)
    - 429 -> HandlerRetryableFailure(RATE_LIMITED, retry_after=...)
    - 5xx -> HandlerRetryableFailure(UPSTREAM_5XX)
    - 4xx -> HandlerTerminalFailure(UPSTREAM_4XX)
    """

    external_id: str | None = None
    status_code: int = 200
    retry_after: timedelta | None = None
    metadata: JsonDict = field(default_factory=dict)


@dataclass(frozen=True)
class WaitForGem:
    """Explicit return value parking the job durably until a GEM crosswalk arrives (zero exceptions)."""

    entity: str
    source_id: str
    source_connection_id: str = ""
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

    def upsert(self, path: str, body: JsonDict) -> DeliveryResult: ...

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


class GemReader(Protocol):
    """Synchronous read-only GEM crosswalk resolver scoped to the tenant & target connection."""

    def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
    ) -> str | None: ...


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
    gem: GemReader
    sftp: SftpClient
    kafka: KafkaProducer
    blobs: BlobStorage
    jobs: JobSpawner
    replicas: ReplicaReader
    notify: NotificationSender
    mapping_specs: MappingSpecReader | None = None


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
    ) -> Result[HandlerSpec, DagValidationError]: ...

    def list_handlers(self) -> tuple[HandlerSpec, ...]: ...


__all__ = [
    "BlobStorage",
    "DeliveryResult",
    "GemReader",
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
    "WaitForGem",
    "resolve_gem_source_connection_id",
]
