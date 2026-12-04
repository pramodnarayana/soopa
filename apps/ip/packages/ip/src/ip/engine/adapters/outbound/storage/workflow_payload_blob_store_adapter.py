"""PayloadBlobStorePort adapter backed by centralized platform storage (`PayloadStoragePort`)."""

from __future__ import annotations

import hashlib

import structlog
from ip.engine.adapters.outbound.storage.tiered_storage_adapter import (
    create_ip_payload_storage,
)
from orchestration.domain.constants import PayloadType, WorkflowErrorCode
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.ports.outbound.repository_ports import (
    PayloadBlobStorePort,
    SpilledPayloadRef,
)
from storage.domain.exceptions import StorageError
from storage.ports.payload_storage_port import PayloadStoragePort

logger = structlog.get_logger(__name__)


class StoragePayloadBlobStoreAdapter(PayloadBlobStorePort):
    """Stores and retrieves >64 KB workflow payloads via centralized PayloadStoragePort."""

    def __init__(self, storage_client: PayloadStoragePort | None = None) -> None:
        self._storage: PayloadStoragePort = (
            storage_client if storage_client is not None else create_ip_payload_storage()
        )

    async def put_json_bytes(
        self,
        *,
        tenant_id: str,
        run_id: str,
        owner_id: str,
        attempt_id: str,
        payload_type: PayloadType,
        data: bytes,
    ) -> Result[SpilledPayloadRef, WorkflowError]:
        sha256_hex = hashlib.sha256(data).hexdigest()
        key = (
            f"tenants/{tenant_id}/wf_payloads/{run_id}/"
            f"{owner_id}/{attempt_id}/{payload_type.value.lower()}.json"
        )
        try:
            s3_uri = await self._storage.upload_key(key=key, payload=data)
        except (StorageError, OSError, ConnectionError) as exc:
            logger.exception(
                "workflow_payload_spill_upload_failed",
                tenant_id=tenant_id,
                run_id=run_id,
                owner_id=owner_id,
                attempt_id=attempt_id,
                payload_type=payload_type.value,
            )
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.HANDLER_EXECUTION_ERROR,
                    message=f"Failed to spill workflow payload to storage: {exc}",
                )
            )
        return Result.ok(
            SpilledPayloadRef(
                s3_uri=s3_uri,
                sha256=sha256_hex,
                size_bytes=len(data),
            )
        )

    async def get_json_bytes(
        self,
        *,
        s3_uri: str,
    ) -> Result[bytes, WorkflowError]:
        try:
            raw = await self._storage.download(storage_uri=s3_uri, decompress=False)
        except (StorageError, OSError, ConnectionError) as exc:
            logger.exception(
                "workflow_payload_spill_download_failed",
                s3_uri=s3_uri,
            )
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.HANDLER_EXECUTION_ERROR,
                    message=f"Failed to download spilled workflow payload '{s3_uri}': {exc}",
                )
            )
        if raw is None:
            logger.error("workflow_payload_spill_not_found", s3_uri=s3_uri)
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.CODEC_ERROR,
                    message=f"Spilled workflow payload not found at '{s3_uri}'.",
                )
            )
        return Result.ok(raw)


__all__ = ["StoragePayloadBlobStoreAdapter"]
