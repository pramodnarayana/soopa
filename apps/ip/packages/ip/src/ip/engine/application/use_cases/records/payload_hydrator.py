"""Application-layer bounded S3 wire payload hydration executed outside database transactions."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Sequence

import structlog
from seedwork.domain.types import JsonDict

from ip.engine.application.responses import IpTraceDTO
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.ports.outbound.tiered_storage_port import (
    TieredStoragePort,
    TieredStorageResultDTO,
)

logger = structlog.get_logger(__name__)

MAX_INBOUND_CONCURRENT_DOWNLOADS = 10
MAX_INBOUND_AGGREGATE_BYTES = 50 * 1024 * 1024
MAX_OUTBOUND_CONCURRENT_DOWNLOADS = 8
MAX_OUTBOUND_AGGREGATE_BYTES = 25 * 1024 * 1024
MAX_RESPONSE_HYDRATIONS = 20


async def _retrieve_json_payload(
    storage: TieredStoragePort,
    *,
    s3_key: str,
    inline_body: JsonDict | None,
    size_bytes: int = 0,
    sha256: str = "",
) -> JsonDict | None:
    if inline_body is not None or not s3_key:
        return inline_body
    res = await storage.retrieve(
        TieredStorageResultDTO(
            is_inlined=False,
            raw_payload=None,
            s3_key=s3_key,
            payload_size_bytes=size_bytes,
            payload_sha256=sha256,
        )
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "wire_payload_hydration_storage_failed",
            s3_key=s3_key,
            error_code=str(err.code),
            error_message=err.message,
        )
        return None
    try:
        decoded = json.loads(res.unwrap().decode("utf-8"))
        if isinstance(decoded, dict):
            return decoded
        return {"_value": decoded}
    except (ValueError, UnicodeDecodeError):
        logger.exception(
            "wire_payload_hydration_decode_failed",
            s3_key=s3_key,
        )
        return None


class WirePayloadHydrator:
    """Hydrates S3-offloaded L1 Inbound and L5 Outbound payloads outside open PostgreSQL UoWs."""

    def __init__(self, storage: TieredStoragePort) -> None:
        self._storage = storage

    async def hydrate_inbound_records(self, records: Sequence[InboundRecord]) -> None:
        if not records:
            return
        sem = asyncio.Semaphore(MAX_INBOUND_CONCURRENT_DOWNLOADS)
        total_bytes = 0
        hydrated_responses = 0
        tasks: list[Awaitable[None]] = []

        async def _hydrate_req(rec: InboundRecord) -> None:
            if not rec.request_s3_key:
                return
            async with sem:
                rec.request_body = await _retrieve_json_payload(
                    self._storage,
                    s3_key=rec.request_s3_key,
                    inline_body=rec.request_body,
                    size_bytes=rec.request_size_bytes,
                    sha256=rec.request_sha256,
                )

        async def _hydrate_resp(rec: InboundRecord) -> None:
            if not rec.response_s3_key:
                return
            async with sem:
                rec.response_body = await _retrieve_json_payload(
                    self._storage,
                    s3_key=rec.response_s3_key,
                    inline_body=rec.response_body,
                )

        for rec in records:
            if rec.request_s3_key and (
                total_bytes + rec.request_size_bytes <= MAX_INBOUND_AGGREGATE_BYTES
            ):
                total_bytes += rec.request_size_bytes
                tasks.append(_hydrate_req(rec))
            if rec.response_s3_key and hydrated_responses < MAX_RESPONSE_HYDRATIONS:
                hydrated_responses += 1
                tasks.append(_hydrate_resp(rec))

        if tasks:
            await asyncio.gather(*tasks)

    async def hydrate_outbound_records(self, records: Sequence[OutboundRecord]) -> None:
        if not records:
            return
        sem = asyncio.Semaphore(MAX_OUTBOUND_CONCURRENT_DOWNLOADS)
        total_bytes = 0
        hydrated_responses = 0
        tasks: list[Awaitable[None]] = []

        async def _hydrate_req(rec: OutboundRecord) -> None:
            if not rec.request_s3_key:
                return
            async with sem:
                rec.request_body = await _retrieve_json_payload(
                    self._storage,
                    s3_key=rec.request_s3_key,
                    inline_body=rec.request_body,
                    size_bytes=rec.request_size_bytes,
                    sha256=rec.request_sha256,
                )

        async def _hydrate_resp(rec: OutboundRecord) -> None:
            if not rec.response_s3_key:
                return
            async with sem:
                rec.response_body = await _retrieve_json_payload(
                    self._storage,
                    s3_key=rec.response_s3_key,
                    inline_body=rec.response_body,
                )

        for rec in records:
            if rec.request_s3_key and (
                total_bytes + rec.request_size_bytes <= MAX_OUTBOUND_AGGREGATE_BYTES
            ):
                total_bytes += rec.request_size_bytes
                tasks.append(_hydrate_req(rec))
            if rec.response_s3_key and hydrated_responses < MAX_RESPONSE_HYDRATIONS:
                hydrated_responses += 1
                tasks.append(_hydrate_resp(rec))

        if tasks:
            await asyncio.gather(*tasks)

    async def hydrate_trace(self, trace: IpTraceDTO) -> None:
        inbound_batch: tuple[InboundRecord, ...] = (
            (trace.inbound_record,) if trace.inbound_record is not None else ()
        )
        await asyncio.gather(
            self.hydrate_inbound_records(inbound_batch),
            self.hydrate_outbound_records(trace.outbound_records),
        )


__all__ = ["WirePayloadHydrator"]
