"""Unit tests for EdiEnvelope and OutboundRoute Create/Update conflict handling."""

from __future__ import annotations

import pytest
from seedwork.utils import generate_id

from edi.application.use_cases.edi_envelopes.create_edi_envelope_use_case import (
    CreateEdiEnvelopeCmd,
    CreateEdiEnvelopeUseCase,
)
from edi.application.use_cases.edi_envelopes.update_edi_envelope_use_case import (
    UpdateEdiEnvelopeCmd,
    UpdateEdiEnvelopeUseCase,
)
from edi.application.use_cases.outbound_routes.create_outbound_route_use_case import (
    CreateOutboundRouteCmd,
    CreateOutboundRouteUseCase,
)
from edi.application.use_cases.outbound_routes.update_outbound_route_use_case import (
    UpdateOutboundRouteCmd,
    UpdateOutboundRouteUseCase,
)
from edi.application.use_cases.trading_partners.create_trading_partner_use_case import (
    CreateTradingPartnerCmd,
    CreateTradingPartnerUseCase,
)
from edi.domain.constants import EdiIdPrefix
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.sftp.connection import SftpConnection
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork

pytestmark = pytest.mark.asyncio


async def _seed_partner_and_sftp(
    uow: FakeControlPlaneUnitOfWork, tenant_id: str
) -> tuple[str, str]:
    partner = (
        await CreateTradingPartnerUseCase(uow).execute(
            tenant_id, CreateTradingPartnerCmd(name="Walmart")
        )
    ).unwrap()
    conn = SftpConnection.create(
        tenant_id=tenant_id,
        trading_partner_id=partner.id,
        name="Walmart SFTP",
        host="sftp.walmart.example.com",
        username="edi",
        credentials_vault_ref="vault://edi/credential/sftp-walmart",
    ).unwrap()
    await uow.sftp_connections.save(conn)
    return partner.id, conn.id


async def test_create_edi_envelope_returns_conflict_on_duplicate_name() -> None:
    uow = FakeControlPlaneUnitOfWork()
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    partner_id, _ = await _seed_partner_and_sftp(uow, tenant_id)

    create_uc = CreateEdiEnvelopeUseCase(uow)
    (
        await create_uc.execute(
            tenant_id,
            CreateEdiEnvelopeCmd(
                trading_partner_id=partner_id,
                name="Walmart Prod X12",
                standard="X12",
                interchange_sender_id="SOOPA",
                interchange_receiver_id="WALMART",
                gs_sender_id="SOOPA",
                gs_receiver_id="WALMART",
            ),
        )
    ).unwrap()

    dup_create = await create_uc.execute(
        tenant_id,
        CreateEdiEnvelopeCmd(
            trading_partner_id=partner_id,
            name="walmart prod x12",
            standard="X12",
            interchange_sender_id="SOOPA",
            interchange_receiver_id="WALMART",
            gs_sender_id="SOOPA",
            gs_receiver_id="WALMART",
        ),
    )
    assert dup_create.is_err
    assert dup_create.unwrap_err().code == EdiErrorCode.ENVELOPE_ALREADY_EXISTS


async def test_update_edi_envelope_returns_conflict_on_duplicate_name() -> None:
    uow = FakeControlPlaneUnitOfWork()
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    partner_id, _ = await _seed_partner_and_sftp(uow, tenant_id)

    create_uc = CreateEdiEnvelopeUseCase(uow)
    env_a = (
        await create_uc.execute(
            tenant_id,
            CreateEdiEnvelopeCmd(
                trading_partner_id=partner_id,
                name="Walmart Prod X12",
                standard="X12",
                interchange_sender_id="SOOPA",
                interchange_receiver_id="WALMART",
                gs_sender_id="SOOPA",
                gs_receiver_id="WALMART",
            ),
        )
    ).unwrap()

    env_b = (
        await create_uc.execute(
            tenant_id,
            CreateEdiEnvelopeCmd(
                trading_partner_id=partner_id,
                name="Walmart EU EDIFACT",
                standard="EDIFACT",
                interchange_sender_id="5012345678900",
                interchange_receiver_id="5098765432100",
                syntax_identifier="UNOC:3",
            ),
        )
    ).unwrap()

    dup_update = await UpdateEdiEnvelopeUseCase(uow).execute(
        tenant_id,
        env_b.id,
        UpdateEdiEnvelopeCmd(name=env_a.name),
    )
    assert dup_update.is_err
    assert dup_update.unwrap_err().code == EdiErrorCode.ENVELOPE_ALREADY_EXISTS


async def test_create_outbound_route_returns_conflict_on_duplicate_active_txn() -> None:
    uow = FakeControlPlaneUnitOfWork()
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    partner_id, sftp_id = await _seed_partner_and_sftp(uow, tenant_id)

    create_uc = CreateOutboundRouteUseCase(uow)
    route_856 = (
        await create_uc.execute(
            tenant_id,
            CreateOutboundRouteCmd(
                trading_partner_id=partner_id,
                name="Walmart 856",
                transaction_type="856",
                sftp_connection_id=sftp_id,
                active=True,
            ),
        )
    ).unwrap()
    assert route_856.transaction_type == "856"

    dup_create = await create_uc.execute(
        tenant_id,
        CreateOutboundRouteCmd(
            trading_partner_id=partner_id,
            name="Walmart 856 Duplicate",
            transaction_type="856",
            sftp_connection_id=sftp_id,
            active=True,
        ),
    )
    assert dup_create.is_err
    assert dup_create.unwrap_err().code == EdiErrorCode.OUTBOUND_ROUTE_ALREADY_EXISTS


async def test_update_outbound_route_returns_conflict_on_duplicate_active_txn() -> None:
    uow = FakeControlPlaneUnitOfWork()
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    partner_id, sftp_id = await _seed_partner_and_sftp(uow, tenant_id)

    create_uc = CreateOutboundRouteUseCase(uow)
    (
        await create_uc.execute(
            tenant_id,
            CreateOutboundRouteCmd(
                trading_partner_id=partner_id,
                name="Walmart 856",
                transaction_type="856",
                sftp_connection_id=sftp_id,
                active=True,
            ),
        )
    ).unwrap()

    route_810 = (
        await create_uc.execute(
            tenant_id,
            CreateOutboundRouteCmd(
                trading_partner_id=partner_id,
                name="Walmart 810",
                transaction_type="810",
                sftp_connection_id=sftp_id,
                active=True,
            ),
        )
    ).unwrap()

    dup_update = await UpdateOutboundRouteUseCase(uow).execute(
        tenant_id,
        route_810.id,
        UpdateOutboundRouteCmd(transaction_type="856"),
    )
    assert dup_update.is_err
    assert dup_update.unwrap_err().code == EdiErrorCode.OUTBOUND_ROUTE_ALREADY_EXISTS
