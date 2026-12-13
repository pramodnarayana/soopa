"""
Layer 2 — Application Use Case Tests: ProcessApiEdiJsonUseCase.

This is the Outbound API ingestion use case. It:
1. Resolves active PartnerAccount and owning TradingPartner by agreed external `account_id`
2. Resolves transaction_type from payload if not supplied in the command
3. Extracts business_metadata using MetadataExtractorService
4. Persists EdiJson via UoW.edi_jsons.save
5. Publishes a TRANSFORMATION_REQUESTED outbox event

We inject a port-conforming in-memory UoW — no DB, no HTTP, no patches.
"""

from datetime import UTC, datetime
from typing import cast

import pytest
from database.outbox_serializer import serialize_domain_event
from seedwork.events import EventEnvelope
from seedwork.utils import generate_id

from edi.application.use_cases.process_api_edi_json_use_case import (
    ProcessApiEdiJsonCommand,
    ProcessApiEdiJsonUseCase,
)
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.enums import PartnerAccountStatus, TradingPartnerStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.enums import Direction
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import RecordStatus
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import FakeOutboxPublisher

TP_001 = generate_id("tp")
TP_007 = generate_id("tp")
TP_INACTIVE = generate_id("tp")


class FakeTradingPartnerRepo:
    """Minimal TradingPartnerRepositoryPort fake for unit testing ProcessApiEdiJsonUseCase."""

    def __init__(self) -> None:
        now = datetime.now(UTC)
        self._by_id: dict[str, TradingPartner] = {
            TP_001: TradingPartner(
                id=TP_001,
                tenant_id="ten_001",
                name="Saia Partner",
                status=TradingPartnerStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            ),
            TP_007: TradingPartner(
                id=TP_007,
                tenant_id="ten_001",
                name="Blue Buffalo Partner",
                status=TradingPartnerStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            ),
            TP_INACTIVE: TradingPartner(
                id=TP_INACTIVE,
                tenant_id="ten_001",
                name="Inactive Partner",
                status=TradingPartnerStatus.INACTIVE,
                created_at=now,
                updated_at=now,
            ),
        }

    async def get_by_id(self, tenant_id: str, partner_id: str) -> TradingPartner | None:
        partner = self._by_id.get(partner_id)
        return partner if partner and partner.tenant_id == tenant_id else None


class FakePartnerAccountRepo:
    """Minimal PartnerAccountRepositoryPort fake for unit testing ProcessApiEdiJsonUseCase."""

    def __init__(self) -> None:
        now = datetime.now(UTC)
        self._by_account_id: dict[str, PartnerAccount] = {
            "saia": PartnerAccount(
                id="edi_acct_saia",
                tenant_id="ten_001",
                trading_partner_id=TP_001,
                account_id="saia",
                name="Saia",
                status=PartnerAccountStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            ),
            "bluebuffalo": PartnerAccount(
                id="edi_acct_bb",
                tenant_id="ten_001",
                trading_partner_id=TP_007,
                account_id="bluebuffalo",
                name="Blue Buffalo",
                status=PartnerAccountStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            ),
            "paused_partner_acct": PartnerAccount(
                id="edi_acct_paused_tp",
                tenant_id="ten_001",
                trading_partner_id=TP_INACTIVE,
                account_id="paused_partner_acct",
                name="Paused Partner Account",
                status=PartnerAccountStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            ),
        }

    async def get_by_account_id(self, tenant_id: str, account_id: str) -> PartnerAccount | None:
        acct = self._by_account_id.get(account_id.strip().lower())
        return acct if acct and acct.tenant_id == tenant_id else None


class FakeEdiJsonRepository:
    """Minimal EdiJsonRepositoryPort conforming in-memory store."""

    def __init__(self) -> None:
        self.created_edi_jsons: list[dict[str, object]] = []
        self.outbox_events: list[dict[str, object]] = []

    async def save(self, aggregate: EdiJson) -> list[EventEnvelope]:
        self.created_edi_jsons.append(
            {
                "tenant_id": aggregate.tenant_id,
                "payload": {
                    "trace_id": aggregate.trace_id,
                    "direction": aggregate.direction.value
                    if aggregate.direction is not None
                    else None,
                    "trading_partner_id": aggregate.trading_partner_id,
                    "partner_account_id": aggregate.partner_account_id,
                    "account_id": aggregate.account_id,
                    "account_name": aggregate.account_name,
                    "transaction_type": aggregate.transaction_type,
                    "business_metadata": aggregate.business_metadata,
                    "payload": aggregate.payload,
                    "status": aggregate.status.value if aggregate.status is not None else None,
                },
            }
        )
        for event in aggregate.domain_events:
            self.outbox_events.append(
                {
                    "tenant_id": aggregate.tenant_id,
                    "event_type": event.event_name,
                    "payload": event,
                    "idempotency_key": event.idempotency_key,
                }
            )
        aggregate.clear_domain_events()
        return []


class FakeBusinessJsonRepository:
    """Minimal BusinessJsonRepositoryPort fake for ProcessApiEdiJsonUseCase tests."""

    def __init__(self) -> None:
        self.created_business_jsons: list[BusinessJson] = []
        self.outbox_events: list[dict[str, object]] = []

    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> BusinessJson | None:
        for item in self.created_business_jsons:
            if (
                item.tenant_id == tenant_id
                and item.business_metadata
                and item.business_metadata.get("_idempotency_key") == idempotency_key
            ):
                return item
        return None

    async def get_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[BusinessJson]:
        items = [
            b
            for b in self.created_business_jsons
            if b.trace_id == trace_id and (tenant_id is None or b.tenant_id == tenant_id)
        ]
        return sorted(items, key=lambda b: b.doc_index)

    async def save(self, aggregate: BusinessJson) -> list[EventEnvelope]:
        self.created_business_jsons.append(aggregate)
        for event in aggregate.domain_events:
            self.outbox_events.append(
                {
                    "tenant_id": aggregate.tenant_id,
                    "event_type": event.event_name,
                    "payload": serialize_domain_event(event),
                    "idempotency_key": event.idempotency_key,
                }
            )
        aggregate.clear_domain_events()
        return []


class FakeTraceRepository:
    """Minimal TraceRepositoryPort-conforming in-memory store."""

    async def get_trace(
        self,
        tenant_id: str,
        trace_id: str,
        *,
        hydrate_payloads: bool = False,
    ) -> None:
        _ = (tenant_id, trace_id, hydrate_payloads)
        return None


class FakeOutboxRepo:
    async def mark_completed(self, event_id: str) -> None:
        _ = event_id


class FakeDataPlaneUnitOfWork:
    def __init__(self, repo: FakeEdiJsonRepository) -> None:
        self.edi_jsons = repo
        self.business_jsons = FakeBusinessJsonRepository()
        self.partner_accounts = FakePartnerAccountRepo()
        self.trading_partners = FakeTradingPartnerRepo()
        self.traces = FakeTraceRepository()
        self.outbox = FakeOutboxRepo()
        self.committed = False

    async def __aenter__(self) -> "FakeDataPlaneUnitOfWork":
        return self

    async def __aexit__(self, *args: object) -> None:
        _ = args

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass


class TestProcessApiEdiJsonUseCaseHappyPath:
    def setup_method(self) -> None:
        self.repo = FakeEdiJsonRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.repo)
        self.use_case = ProcessApiEdiJsonUseCase(
            uow=cast(DataPlaneUnitOfWorkPort, self.uow),
            publisher=FakeOutboxPublisher(),
        )

    @pytest.mark.asyncio
    async def test_returns_a_trace_id_string(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "850", "heading": {}},
            transaction_type="850",
        )
        trace_id = (await self.use_case.process_api_edi_json(cmd)).unwrap()
        assert isinstance(trace_id, str)
        assert len(trace_id) > 0

    @pytest.mark.asyncio
    async def test_creates_edi_json_record(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        assert len(self.repo.created_edi_jsons) == 1
        saved = self.repo.created_edi_jsons[0]
        assert saved["tenant_id"] == "ten_001"

    @pytest.mark.asyncio
    async def test_saves_edi_json_with_received_status(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        payload = self.repo.created_edi_jsons[0]["payload"]
        assert payload["status"] == "RECEIVED"

    @pytest.mark.asyncio
    async def test_saves_edi_json_with_outbound_direction(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        payload = self.repo.created_edi_jsons[0]["payload"]
        assert payload["direction"] == "OUTBOUND"

    @pytest.mark.asyncio
    async def test_routing_metadata_is_injected_from_account_id(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="bluebuffalo",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        payload = self.repo.created_edi_jsons[0]["payload"]
        bm = payload["business_metadata"]
        assert bm["_routing"]["trading_partner_id"] == TP_007
        assert payload["account_id"] == "bluebuffalo"
        assert payload["account_name"] == "Blue Buffalo"

    @pytest.mark.asyncio
    async def test_publishes_transform_event_to_outbox(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        assert len(self.repo.outbox_events) == 1
        event = self.repo.outbox_events[0]
        assert event["event_type"] == "TRANSFORMATION_REQUESTED"

    @pytest.mark.asyncio
    async def test_fake_preserves_event_idempotency_key(self):
        aggregate = EdiJson(
            id="json-1",
            tenant_id="ten_001",
            trace_id="trace-1",
            direction=Direction.OUTBOUND,
            status=RecordStatus.RECEIVED,
            payload={},
        )
        aggregate.request_transformation(idempotency_key="request-1")

        await self.repo.save(aggregate)

        key = self.repo.outbox_events[0]["idempotency_key"]
        assert key == "request-1"
        assert key != "trace-1"

    @pytest.mark.asyncio
    async def test_commits_unit_of_work(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        assert self.uow.committed is True

    @pytest.mark.asyncio
    async def test_rejects_request_when_owning_trading_partner_is_inactive(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="paused_partner_acct",
            payload={"transaction_type": "850"},
            transaction_type="850",
        )
        result = await self.use_case.process_api_edi_json(cmd)
        assert result.is_err
        assert result.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED
        assert self.repo.created_edi_jsons == []
        assert self.uow.committed is False


class TestProcessApiEdiJsonUseCaseTransactionTypeResolution:
    def setup_method(self) -> None:
        self.repo = FakeEdiJsonRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.repo)
        self.use_case = ProcessApiEdiJsonUseCase(
            uow=cast(DataPlaneUnitOfWorkPort, self.uow),
            publisher=FakeOutboxPublisher(),
        )

    @pytest.mark.asyncio
    async def test_uses_explicit_transaction_type_from_command(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"whatever": "value"},
            transaction_type="810",
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type == "810"

    @pytest.mark.asyncio
    async def test_resolves_transaction_type_from_payload_transaction_type_key(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"transaction_type": "997"},
            transaction_type=None,
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type == "997"

    @pytest.mark.asyncio
    async def test_resolves_transaction_type_from_st_header(self):
        """Resolves via heading > transaction_set_header_ST* > transaction_set_identifier_code."""
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={
                "heading": {"transaction_set_header_ST": {"transaction_set_identifier_code": "204"}}
            },
            transaction_type=None,
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type == "204"

    @pytest.mark.asyncio
    async def test_resolves_transaction_type_from_stedi_interchange_structure(self):
        """Resolves via interchange > transaction_sets > heading > transaction_set_header_ST*."""
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={
                "interchange": {
                    "transaction_sets": [
                        {
                            "heading": {
                                "transaction_set_header_ST": {
                                    "transaction_set_identifier_code": "850"
                                }
                            }
                        }
                    ]
                }
            },
            transaction_type=None,
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type == "850"

    @pytest.mark.asyncio
    async def test_resolves_transaction_type_from_st_segment(self):
        """Resolves via raw ST.ST01 segment when heading approach fails."""
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"ST": {"ST01": "214"}},
            transaction_type=None,
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type == "214"

    @pytest.mark.asyncio
    async def test_resolves_transaction_type_from_list_payload_first_item(self):
        """When payload is a list, type is resolved from the first element."""
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload=[
                {"transaction_type": "850", "heading": {"BEG": {"BEG03": "PO-001"}}},
                {"transaction_type": "850", "heading": {"BEG": {"BEG03": "PO-002"}}},
            ],
            transaction_type=None,
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type == "850"

    @pytest.mark.asyncio
    async def test_saves_none_transaction_type_when_unresolvable(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={"no_type_here": True},
            transaction_type=None,
        )
        await self.use_case.process_api_edi_json(cmd)
        saved_type = self.repo.created_edi_jsons[0]["payload"]["transaction_type"]
        assert saved_type is None


class TestProcessApiEdiJsonUseCaseListPayload:
    def setup_method(self) -> None:
        self.repo = FakeEdiJsonRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.repo)
        self.use_case = ProcessApiEdiJsonUseCase(
            uow=cast(DataPlaneUnitOfWorkPort, self.uow),
            publisher=FakeOutboxPublisher(),
        )

    @pytest.mark.asyncio
    async def test_handles_list_payload_with_multiple_items(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload=[
                {"transaction_type": "850", "heading": {"BEG": {"BEG03": "PO-A"}}},
                {"transaction_type": "850", "heading": {"BEG": {"BEG03": "PO-B"}}},
            ],
            transaction_type="850",
        )
        trace_id = (await self.use_case.process_api_edi_json(cmd)).unwrap()
        assert trace_id

    @pytest.mark.asyncio
    async def test_business_metadata_deduplicates_values_across_list_items(self):
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload=[
                {"transaction_type": "850", "heading": {"BEG": {"BEG03": "SAME-PO"}}},
                {"transaction_type": "850", "heading": {"BEG": {"BEG03": "SAME-PO"}}},
            ],
            transaction_type="850",
        )
        await self.use_case.process_api_edi_json(cmd)
        bm = self.repo.created_edi_jsons[0]["payload"]["business_metadata"]
        assert bm.get("po_number") == "SAME-PO"


class TestProcessApiBusinessJsonUseCase:
    def setup_method(self) -> None:
        self.repo = FakeEdiJsonRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.repo)
        self.use_case = ProcessApiEdiJsonUseCase(
            uow=cast(DataPlaneUnitOfWorkPort, self.uow),
            publisher=FakeOutboxPublisher(),
        )

    @pytest.mark.asyncio
    async def test_ingests_canonical_business_json_and_emits_source_format(self) -> None:
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={
                "schema_version": "1.0",
                "document_type": "load_tender",
                "standard": "x12",
                "transaction_type": "204",
                "shipment_id": "SHIP-BIZ-01",
                "stops": [{"sequence": 1, "stop_type": "LOAD"}],
            },
        )
        trace_id = (await self.use_case.process_api_edi_json(cmd)).unwrap()

        assert len(self.uow.business_jsons.created_business_jsons) == 1
        saved = self.uow.business_jsons.created_business_jsons[0]
        assert saved.trace_id == trace_id
        assert saved.document_type == "load_tender"
        assert saved.transaction_type == "204"
        assert len(self.uow.business_jsons.outbox_events) == 1
        outbox_payload = self.uow.business_jsons.outbox_events[0]["payload"]
        assert isinstance(outbox_payload, dict)
        assert outbox_payload["source_format"] == "BUSINESS_JSON"

    @pytest.mark.asyncio
    async def test_rejects_invalid_canonical_business_json_before_commit(self) -> None:
        cmd = ProcessApiEdiJsonCommand(
            tenant_id="ten_001",
            account_id="saia",
            payload={
                "schema_version": "1.0",
                "document_type": "load_tender",
                "stops": [],
            },
        )
        result = await self.use_case.process_api_edi_json(cmd)

        assert result.is_err
        assert result.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
        assert self.uow.business_jsons.created_business_jsons == []
        assert self.uow.committed is False
