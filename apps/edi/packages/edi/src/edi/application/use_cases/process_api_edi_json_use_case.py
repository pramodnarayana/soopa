"""Use Case for validating and persisting Outbound API EDI JSON & Business JSON submissions."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id, trim

from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.canonical import (
    CanonicalMappedDocument,
    CanonicalMapperRegistry,
    CanonicalMappingError,
    build_default_canonical_registry,
    detect_outbound_payload_format,
    normalize_outbound_batch,
)
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    IdempotencyConflictError,
    PartnerAccountNotFoundEdiError,
)
from edi.domain.partner.enums import PartnerAccountStatus, TradingPartnerStatus
from edi.domain.routing.enums import Direction
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import OutboundPayloadFormat, RecordStatus
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ProcessApiEdiJsonCommand:
    tenant_id: str
    account_id: str
    payload: JsonValue
    transaction_type: str | None = None
    payload_format: OutboundPayloadFormat | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True)
class _ResolvedTargetRouting:
    trading_partner_id: str
    partner_account_id: str
    account_id: str
    account_name: str


class ProcessApiEdiJsonUseCase:
    """Validates and persists outbound Business JSON or EDI JSON (`unified-api` only).

    Zero format transformation occurs in this handler; `edi-compute-worker` runs all
    async canonical and Bots transformations.
    """

    def __init__(
        self,
        uow: DataPlaneUnitOfWorkPort,
        publisher: OutboxPublisherPort | None = None,
        canonical_registry: CanonicalMapperRegistry | None = None,
    ) -> None:
        self.uow = uow
        self.canonical_registry = canonical_registry or build_default_canonical_registry()
        self.extractor = MetadataExtractorService(canonical_registry=self.canonical_registry)
        self.publisher = publisher

    async def _resolve_target_routing(
        self,
        command: ProcessApiEdiJsonCommand,
    ) -> Result[_ResolvedTargetRouting, EdiError]:
        req_account_id = trim(command.account_id)
        if not req_account_id:
            err = EdiPartnerError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message="account_id is required.",
            )
            logger.error(
                "outbound_json.missing_account_id",
                tenant_id=command.tenant_id,
                error_code=err.code.value,
            )
            return Result.fail(err)

        account = await self.uow.partner_accounts.get_by_account_id(
            command.tenant_id, req_account_id
        )
        if account is None:
            err = PartnerAccountNotFoundEdiError.for_account_id(req_account_id, command.tenant_id)
            logger.error(
                "outbound_json.account_not_found",
                tenant_id=command.tenant_id,
                account_id=req_account_id,
                error_code=err.code.value,
            )
            return Result.fail(err)
        if account.status != PartnerAccountStatus.ACTIVE:
            err = EdiPartnerError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=f"Account '{account.account_id}' is inactive.",
                details={"account_id": account.account_id, "status": account.status.value},
            )
            logger.error(
                "outbound_json.account_inactive",
                tenant_id=command.tenant_id,
                partner_account_id=account.id,
                account_id=account.account_id,
                status=account.status.value,
                error_code=err.code.value,
            )
            return Result.fail(err)

        partner = await self.uow.trading_partners.get_by_id(
            command.tenant_id, account.trading_partner_id
        )
        if partner is None or partner.status != TradingPartnerStatus.ACTIVE:
            partner_status = partner.status.value if partner is not None else "MISSING"
            err = EdiPartnerError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=(
                    f"Trading partner '{account.trading_partner_id}' for account "
                    f"'{account.account_id}' is inactive."
                ),
                details={
                    "account_id": account.account_id,
                    "trading_partner_id": account.trading_partner_id,
                    "status": partner_status,
                },
            )
            logger.error(
                "outbound_json.trading_partner_inactive",
                tenant_id=command.tenant_id,
                trading_partner_id=account.trading_partner_id,
                partner_account_id=account.id,
                account_id=account.account_id,
                status=partner_status,
                error_code=err.code.value,
            )
            return Result.fail(err)
        return Result.ok(
            _ResolvedTargetRouting(
                trading_partner_id=account.trading_partner_id,
                partner_account_id=account.id,
                account_id=account.account_id,
                account_name=account.name,
            )
        )

    async def _find_existing_by_idempotency(
        self, tenant_id: str, idempotency_key: str
    ) -> str | None:
        existing_edi = await self.uow.edi_jsons.get_edi_json_by_idempotency_key(
            tenant_id, idempotency_key
        )
        if existing_edi is not None:
            return existing_edi.trace_id
        existing_biz = await self.uow.business_jsons.get_by_idempotency_key(
            tenant_id, idempotency_key
        )
        return existing_biz.trace_id if existing_biz is not None else None

    async def _persist_business_json_batch(
        self,
        *,
        command: ProcessApiEdiJsonCommand,
        target: _ResolvedTargetRouting,
        trace_id: str,
        items: list[JsonDict],
    ) -> Result[None, EdiError]:
        validated_docs: list[CanonicalMappedDocument] = []
        for item in items:
            val_res = self.canonical_registry.validate_business_json(item)
            if val_res.is_err:
                return Result.fail(val_res.unwrap_err())
            validated_docs.append(val_res.unwrap())

        explicit_txn = trim(command.transaction_type)
        for doc_index, (_raw_item, mapped) in enumerate(zip(items, validated_docs, strict=True)):
            if explicit_txn and explicit_txn.upper() != mapped.transaction_type.upper():
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=(
                            f"Request transaction_type '{explicit_txn}' conflicts with "
                            f"canonical payload transaction_type '{mapped.transaction_type}'."
                        ),
                        details={
                            "transaction_type": explicit_txn,
                            "expected_transaction_type": mapped.transaction_type,
                            "doc_index": doc_index,
                        },
                    )
                )
            transaction_type = mapped.transaction_type
            business_metadata = self.extractor.extract_from_mapped_document(mapped)
            business_metadata["_routing"] = {"trading_partner_id": target.trading_partner_id}
            if command.idempotency_key and doc_index == 0:
                business_metadata["_idempotency_key"] = command.idempotency_key

            aggregate = BusinessJson(
                id=generate_id(DomainIdPrefix.BUSINESS_JSON.value),
                tenant_id=command.tenant_id,
                trace_id=trace_id,
                original_trace_id=trace_id,
                direction=Direction.OUTBOUND,
                doc_index=doc_index,
                document_type=mapped.document_type,
                schema_version=mapped.schema_version,
                trading_partner_id=target.trading_partner_id,
                partner_account_id=target.partner_account_id,
                account_id=target.account_id,
                account_name=target.account_name,
                transaction_type=transaction_type,
                standard=mapped.standard.value,
                business_metadata=business_metadata,
                payload=mapped.payload,
                status=RecordStatus.RECEIVED,
            )
            if doc_index == 0:
                aggregate.record_received()
                aggregate.request_transformation(
                    trading_partner_id=target.trading_partner_id,
                    source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
                    idempotency_key=command.idempotency_key,
                )
            await self.uow.business_jsons.save(aggregate)
        return Result.ok(None)

    async def _persist_edi_json_batch(
        self,
        *,
        command: ProcessApiEdiJsonCommand,
        target: _ResolvedTargetRouting,
        trace_id: str,
        items: list[JsonDict],
    ) -> None:
        for doc_index, item in enumerate(items):
            transaction_type = TransactionTypeResolver.resolve(
                explicit_type=command.transaction_type,
                payload=item,
                canonical_registry=self.canonical_registry,
            )
            business_metadata = self.extractor.extract(transaction_type or "", item)
            business_metadata["_routing"] = {"trading_partner_id": target.trading_partner_id}
            if command.idempotency_key and doc_index == 0:
                business_metadata["_idempotency_key"] = command.idempotency_key

            aggregate = EdiJson(
                id=generate_id(DomainIdPrefix.EDI_JSON.value),
                tenant_id=command.tenant_id,
                trace_id=trace_id,
                original_trace_id=trace_id,
                direction=Direction.OUTBOUND,
                doc_index=doc_index,
                trading_partner_id=target.trading_partner_id,
                partner_account_id=target.partner_account_id,
                account_id=target.account_id,
                account_name=target.account_name,
                transaction_type=transaction_type,
                business_metadata=business_metadata,
                payload=item,
                status=RecordStatus.RECEIVED,
            )
            if doc_index == 0:
                aggregate.record_received()
                aggregate.request_transformation(
                    trading_partner_id=target.trading_partner_id,
                    source_format=OutboundPayloadFormat.EDI_JSON.value,
                    idempotency_key=command.idempotency_key,
                )
            await self.uow.edi_jsons.save(aggregate)

    async def _commit_or_resolve_idempotency(
        self, command: ProcessApiEdiJsonCommand, trace_id: str
    ) -> Result[str, EdiError]:
        try:
            await self.uow.commit()
            return Result.ok(trace_id)
        except IdempotencyConflictError:
            if command.idempotency_key:
                existing_trace = await self._find_existing_by_idempotency(
                    command.tenant_id, command.idempotency_key
                )
                if existing_trace is not None:
                    logger.info(
                        "idempotency_key_conflict_resolved",
                        trace_id=existing_trace,
                        idempotency_key=command.idempotency_key,
                    )
                    return Result.ok(existing_trace)
            raise

    async def process_api_edi_json(
        self,
        command: ProcessApiEdiJsonCommand,
    ) -> Result[str, EdiError]:
        """Validate target routing + JSON format and persist 1 row per doc before async transform."""
        async with self.uow:
            target_res = await self._resolve_target_routing(command)
            if target_res.is_err:
                return Result.fail(target_res.unwrap_err())
            target = target_res.unwrap()

            fmt_res = detect_outbound_payload_format(
                command.payload, explicit_format=command.payload_format
            )
            if fmt_res.is_err:
                return Result.fail(fmt_res.unwrap_err())
            payload_format = fmt_res.unwrap()

            batch_res = normalize_outbound_batch(command.payload)
            if batch_res.is_err:
                return Result.fail(batch_res.unwrap_err())
            items = batch_res.unwrap()

            logger.info(
                "outbound_json_received",
                trading_partner_id=target.trading_partner_id,
                partner_account_id=target.partner_account_id,
                account_id=target.account_id,
                tenant_id=command.tenant_id,
                payload_format=payload_format.value,
                doc_count=len(items),
            )

            if command.idempotency_key:
                reserved = await self.uow.record_idempotency(
                    command.tenant_id, f"api_edi_json:{command.idempotency_key}"
                )
                if not reserved:
                    existing_trace = await self._find_existing_by_idempotency(
                        command.tenant_id, command.idempotency_key
                    )
                    if existing_trace is not None:
                        logger.info(
                            "idempotency_key_hit",
                            trace_id=existing_trace,
                            idempotency_key=command.idempotency_key,
                        )
                        return Result.ok(existing_trace)

            trace_id = generate_id(SystemIdPrefix.TRACE)
            logger.info("trace_id_generated", trace_id=trace_id)

            if payload_format == OutboundPayloadFormat.BUSINESS_JSON:
                biz_res = await self._persist_business_json_batch(
                    command=command,
                    target=target,
                    trace_id=trace_id,
                    items=items,
                )
                if biz_res.is_err:
                    return Result.fail(biz_res.unwrap_err())
            else:
                await self._persist_edi_json_batch(
                    command=command,
                    target=target,
                    trace_id=trace_id,
                    items=items,
                )

            return await self._commit_or_resolve_idempotency(command, trace_id)
