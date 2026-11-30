from dataclasses import dataclass

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonValue
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id, trim

from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    IdempotencyConflictError,
    PartnerAccountNotFoundEdiError,
)
from edi.domain.partner.enums import PartnerAccountStatus, TradingPartnerStatus
from edi.domain.routing.enums import Direction
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import RecordStatus
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ProcessApiEdiJsonCommand:
    tenant_id: str
    account_id: str
    payload: JsonValue
    transaction_type: str | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True)
class _ResolvedTargetRouting:
    trading_partner_id: str
    partner_account_id: str
    account_id: str
    account_name: str


class ProcessApiEdiJsonUseCase:
    """
    Application Service (Use Case Layer) for handling outbound API requests.
    Resolves target routing exclusively via the agreed external `account_id`
    (internal generated `trading_partner_id` is never exposed to customer TMS clients).
    """

    def __init__(
        self,
        uow: DataPlaneUnitOfWorkPort,
        publisher: OutboxPublisherPort | None = None,
    ) -> None:
        self.uow = uow
        self.extractor = MetadataExtractorService()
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

    async def process_api_edi_json(
        self,
        command: ProcessApiEdiJsonCommand,
    ) -> Result[str, EdiError]:
        """
        Orchestrates the outbound API flow:
        1. Resolve active PartnerAccount and owning TradingPartner by agreed `account_id`.
        2. Extract Business Metadata.
        3. Save to EdiJson.
        4. Drop Outbox event for Worker to transform.
        """
        async with self.uow:
            target_res = await self._resolve_target_routing(command)
            if target_res.is_err:
                return Result.fail(target_res.unwrap_err())
            target = target_res.unwrap()

            logger.info(
                "outbound_json_received",
                trading_partner_id=target.trading_partner_id,
                partner_account_id=target.partner_account_id,
                account_id=target.account_id,
                tenant_id=command.tenant_id,
            )

            if command.idempotency_key:
                existing = await self.uow.edi_jsons.get_edi_json_by_idempotency_key(
                    command.tenant_id, command.idempotency_key
                )
                if existing:
                    logger.info(
                        "idempotency_key_hit",
                        trace_id=existing.trace_id,
                        idempotency_key=command.idempotency_key,
                    )
                    return Result.ok(existing.trace_id)

            transaction_type = TransactionTypeResolver.resolve(
                explicit_type=command.transaction_type,
                payload=command.payload,
            )
            business_metadata = self.extractor.extract(transaction_type or "", command.payload)

            business_metadata["_routing"] = {"trading_partner_id": target.trading_partner_id}
            if command.idempotency_key:
                business_metadata["_idempotency_key"] = command.idempotency_key

            trace_id = generate_id(SystemIdPrefix.TRACE)
            logger.info("trace_id_generated", trace_id=trace_id)

            domain_payload: JsonValue = (
                [item for item in command.payload]
                if isinstance(command.payload, list)
                else command.payload
            )

            edi_json_aggregate = EdiJson(
                id=generate_id(SystemIdPrefix.GENERIC),
                tenant_id=command.tenant_id,
                trace_id=trace_id,
                original_trace_id=trace_id,
                direction=Direction.OUTBOUND,
                trading_partner_id=target.trading_partner_id,
                partner_account_id=target.partner_account_id,
                account_id=target.account_id,
                account_name=target.account_name,
                transaction_type=transaction_type,
                business_metadata=business_metadata,
                payload=domain_payload,
                status=RecordStatus.RECEIVED,
            )

            edi_json_aggregate.record_received()
            edi_json_aggregate.request_transformation(
                trading_partner_id=target.trading_partner_id,
                idempotency_key=command.idempotency_key,
            )

            try:
                await self.uow.edi_jsons.save(edi_json_aggregate)
                await self.uow.commit()
            except IdempotencyConflictError:
                if command.idempotency_key:
                    existing = await self.uow.edi_jsons.get_edi_json_by_idempotency_key(
                        command.tenant_id, command.idempotency_key
                    )
                    if existing:
                        logger.info(
                            "idempotency_key_conflict_resolved",
                            trace_id=existing.trace_id,
                            idempotency_key=command.idempotency_key,
                        )
                        return Result.ok(existing.trace_id)
                raise

            return Result.ok(trace_id)
