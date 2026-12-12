"""Thread-safe sync-to-async bridge allowing plain sync def handlers inside the asyncio worker."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
import time
from collections.abc import Coroutine, Sequence
from datetime import timedelta
from typing import Protocol, TypeVar

from ip.engine.ports.outbound.handler_ports import (
    BlobStorage,
    DeliveryResult,
    GemClient,
    HandlerPortErrorCode,
    HttpClient,
    JobSpawner,
    KafkaProducer,
    NotificationSender,
    ReplicaReader,
    RetryablePortError,
    SftpClient,
)
from seedwork.domain.types import JsonDict

TResult = TypeVar("TResult")
DEFAULT_BRIDGE_TIMEOUT_SECONDS = 60.0


def _await_future_with_cancel(
    future: concurrent.futures.Future[TResult],
    *,
    timeout_seconds: float,
    cancel_event: threading.Event | None,
) -> TResult:
    deadline = time.monotonic() + timeout_seconds
    poll_interval = 0.25
    while True:
        if cancel_event is not None and cancel_event.is_set():
            future.cancel()
            raise RetryablePortError(
                "Handler execution was cancelled due to timeout or lease eviction.",
                error_code=HandlerPortErrorCode.TIMEOUT,
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            future.cancel()
            raise RetryablePortError(
                f"SyncPortBridge call timed out after {timeout_seconds:.1f}s.",
                error_code=HandlerPortErrorCode.TIMEOUT,
            )
        slice_timeout = min(remaining, poll_interval) if cancel_event is not None else remaining
        try:
            return future.result(timeout=slice_timeout)
        except TimeoutError:
            if cancel_event is None or time.monotonic() >= deadline:
                future.cancel()
                raise RetryablePortError(
                    f"SyncPortBridge call timed out after {timeout_seconds:.1f}s.",
                    error_code=HandlerPortErrorCode.TIMEOUT,
                ) from None


def _run_on_loop(
    coro: Coroutine[object, object, TResult],
    loop: asyncio.AbstractEventLoop,
    *,
    timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
    cancel_event: threading.Event | None = None,
) -> TResult:
    """Execute an async platform coroutine safely on the main asyncio loop from a worker thread.

    Guards against same-thread deadlocks, honors cooperative cancellation, and cancels the
    underlying coroutine on timeout.
    """
    if cancel_event is not None and cancel_event.is_set():
        coro.close()
        raise RetryablePortError(
            "Handler execution was cancelled due to timeout or lease eviction.",
            error_code=HandlerPortErrorCode.TIMEOUT,
        )
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None
    if running_loop is loop:
        coro.close()
        raise RuntimeError(
            "SyncPortBridge cannot be called from the asyncio event loop thread; "
            "run sync handlers inside asyncio.to_thread()."
        )

    future = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
        return _await_future_with_cancel(
            future,
            timeout_seconds=timeout_seconds,
            cancel_event=cancel_event,
        )
    except RetryablePortError:
        raise
    except Exception:
        future.cancel()
        raise


class AsyncHttpClientPort(Protocol):
    async def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult: ...
    async def send(self, request: JsonDict) -> DeliveryResult: ...


class AsyncSftpClientPort(Protocol):
    async def upload(self, bundle: JsonDict) -> DeliveryResult: ...
    async def download(self, path: str) -> bytes: ...


class AsyncKafkaProducerPort(Protocol):
    async def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult: ...


class AsyncGemClientPort(Protocol):
    async def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
    ) -> str | None: ...

    async def link(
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


class AsyncBlobStoragePort(Protocol):
    async def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict: ...
    async def get_bytes(self, uri: str) -> bytes: ...
    async def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> str: ...


class AsyncJobSpawnerPort(Protocol):
    async def spawn(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str: ...

    async def schedule_delayed(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        delay: timedelta,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str: ...


class AsyncReplicaReaderPort(Protocol):
    async def get(
        self,
        *,
        stream: str,
        external_id: str,
        connection_id: str | None = None,
    ) -> JsonDict | None: ...

    async def upsert(
        self,
        *,
        stream: str,
        external_id: str,
        data: JsonDict,
        connection_id: str | None = None,
    ) -> None: ...


class AsyncNotificationSenderPort(Protocol):
    async def emit(self, *, event_type: str, payload: JsonDict) -> None: ...


class SyncHttpClientBridge(HttpClient):
    def __init__(
        self,
        client: AsyncHttpClientPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._client = client
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        return _run_on_loop(
            self._client.upsert(path, body, response_id_path=response_id_path),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

    def send(self, request: JsonDict) -> DeliveryResult:
        return _run_on_loop(
            self._client.send(request),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncSftpClientBridge(SftpClient):
    def __init__(
        self,
        client: AsyncSftpClientPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._client = client
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def upload(self, bundle: JsonDict) -> DeliveryResult:
        return _run_on_loop(
            self._client.upload(bundle),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

    def download(self, path: str) -> bytes:
        return _run_on_loop(
            self._client.download(path),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncKafkaProducerBridge(KafkaProducer):
    def __init__(
        self,
        producer: AsyncKafkaProducerPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._producer = producer
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult:
        return _run_on_loop(
            self._producer.publish_batch(
                topic=topic,
                partition_key_field=partition_key_field,
                records=records,
                headers=headers,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncGemClientBridge(GemClient):
    def __init__(
        self,
        client: AsyncGemClientPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._client = client
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
    ) -> str | None:
        return _run_on_loop(
            self._client.get_id(
                entity,
                source_id,
                source_connection_id=source_connection_id,
                dest_connection_id=dest_connection_id,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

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
    ) -> str:
        return _run_on_loop(
            self._client.link(
                entity,
                source_id,
                dest_id,
                source_connection_id=source_connection_id,
                dest_connection_id=dest_connection_id,
                natural_key=natural_key,
                canonical_id=canonical_id,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncBlobStorageBridge(BlobStorage):
    def __init__(
        self,
        storage: AsyncBlobStoragePort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._storage = storage
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict:
        return _run_on_loop(
            self._storage.merge_pdfs(urls=urls, filename=filename),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

    def get_bytes(self, uri: str) -> bytes:
        return _run_on_loop(
            self._storage.get_bytes(uri),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> str:
        return _run_on_loop(
            self._storage.put_bytes(key, data, content_type=content_type),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncJobSpawnerBridge(JobSpawner):
    def __init__(
        self,
        spawner: AsyncJobSpawnerPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._spawner = spawner
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def spawn(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        return _run_on_loop(
            self._spawner.spawn(
                handler_id,
                payload,
                connection_id=connection_id,
                idempotency_key=idempotency_key,
                concurrency_key=concurrency_key,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

    def schedule_delayed(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        delay: timedelta,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        return _run_on_loop(
            self._spawner.schedule_delayed(
                handler_id,
                payload,
                delay=delay,
                connection_id=connection_id,
                idempotency_key=idempotency_key,
                concurrency_key=concurrency_key,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncReplicaReaderBridge(ReplicaReader):
    def __init__(
        self,
        reader: AsyncReplicaReaderPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._reader = reader
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def get(
        self,
        *,
        stream: str,
        external_id: str,
        connection_id: str | None = None,
    ) -> JsonDict | None:
        return _run_on_loop(
            self._reader.get(
                stream=stream,
                external_id=external_id,
                connection_id=connection_id,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )

    def upsert(
        self,
        *,
        stream: str,
        external_id: str,
        data: JsonDict,
        connection_id: str | None = None,
    ) -> None:
        _run_on_loop(
            self._reader.upsert(
                stream=stream,
                external_id=external_id,
                data=data,
                connection_id=connection_id,
            ),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


class SyncNotificationSenderBridge(NotificationSender):
    def __init__(
        self,
        sender: AsyncNotificationSenderPort,
        loop: asyncio.AbstractEventLoop,
        *,
        timeout_seconds: float = DEFAULT_BRIDGE_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._sender = sender
        self._loop = loop
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    def emit(self, *, event_type: str, payload: JsonDict) -> None:
        _run_on_loop(
            self._sender.emit(event_type=event_type, payload=payload),
            self._loop,
            timeout_seconds=self._timeout_seconds,
            cancel_event=self._cancel_event,
        )


__all__ = [
    "DEFAULT_BRIDGE_TIMEOUT_SECONDS",
    "AsyncBlobStoragePort",
    "AsyncGemClientPort",
    "AsyncHttpClientPort",
    "AsyncJobSpawnerPort",
    "AsyncKafkaProducerPort",
    "AsyncNotificationSenderPort",
    "AsyncReplicaReaderPort",
    "AsyncSftpClientPort",
    "SyncBlobStorageBridge",
    "SyncGemClientBridge",
    "SyncHttpClientBridge",
    "SyncJobSpawnerBridge",
    "SyncKafkaProducerBridge",
    "SyncNotificationSenderBridge",
    "SyncReplicaReaderBridge",
    "SyncSftpClientBridge",
]
