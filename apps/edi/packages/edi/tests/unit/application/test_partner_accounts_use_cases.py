"""Unit tests for pure PartnerAccount CRUD use cases and InboundRoute content-rule guards."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from edi.application.use_cases.edi_envelopes.create_edi_envelope_use_case import (
    CreateEdiEnvelopeCmd,
    CreateEdiEnvelopeUseCase,
)
from edi.application.use_cases.edi_envelopes.delete_edi_envelope_use_case import (
    DeleteEdiEnvelopeUseCase,
)
from edi.application.use_cases.inbound_routes.create_inbound_route_use_case import (
    CreateInboundRouteCmd,
    CreateInboundRouteUseCase,
)
from edi.application.use_cases.inbound_routes.list_inbound_routes_use_case import (
    ListInboundRoutesUseCase,
)
from edi.application.use_cases.inbound_routes.update_inbound_route_use_case import (
    UpdateInboundRouteCmd,
    UpdateInboundRouteUseCase,
)
from edi.application.use_cases.outbound_routes.create_outbound_route_use_case import (
    CreateOutboundRouteCmd,
    CreateOutboundRouteUseCase,
)
from edi.application.use_cases.outbound_routes.list_outbound_routes_use_case import (
    ListOutboundRoutesUseCase,
)
from edi.application.use_cases.partner_accounts import (
    CreatePartnerAccountCmd,
    CreatePartnerAccountUseCase,
    DeletePartnerAccountUseCase,
    ListPartnerAccountsUseCase,
    UpdatePartnerAccountCmd,
    UpdatePartnerAccountUseCase,
)
from edi.application.use_cases.trading_partners.create_trading_partner_use_case import (
    CreateTradingPartnerCmd,
    CreateTradingPartnerUseCase,
)
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.routing.content_match_rule import SegmentQualifierRule
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.webhook import Webhook
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork

pytestmark = pytest.mark.asyncio

TENANT_ID = "ten_acct_uc"


async def _seed_partner(
    uow: FakeControlPlaneUnitOfWork,
    *,
    partner_name: str = "OpenAS2",
) -> str:
    tp = (
        await CreateTradingPartnerUseCase(uow).execute(
            TENANT_ID, CreateTradingPartnerCmd(name=partner_name)
        )
    ).unwrap()
    return tp.id


async def test_partner_account_crud_lifecycle_succeeds() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)

    created = (
        await CreatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            CreatePartnerAccountCmd(
                trading_partner_id=partner_id,
                account_id="bluebuffalo",
                name="Blue Buffalo",
            ),
        )
    ).unwrap()

    listed = await ListPartnerAccountsUseCase(uow).execute(TENANT_ID, trading_partner_id=partner_id)
    assert len(listed) == 1
    assert listed[0].id == created.id

    updated = (
        await UpdatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            created.id,
            UpdatePartnerAccountCmd(name="Blue Buffalo Pet Products"),
        )
    ).unwrap()
    assert updated.name == "Blue Buffalo Pet Products"

    del_res = await DeletePartnerAccountUseCase(uow).execute(TENANT_ID, created.id)
    assert del_res.is_ok
    assert await ListPartnerAccountsUseCase(uow).execute(TENANT_ID) == []


async def test_create_partner_account_rejects_duplicate_account_id_case_insensitive() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)

    first = await CreatePartnerAccountUseCase(uow).execute(
        TENANT_ID,
        CreatePartnerAccountCmd(
            trading_partner_id=partner_id,
            account_id="bluebuffalo",
            name="Blue Buffalo",
        ),
    )
    assert first.is_ok

    dup = await CreatePartnerAccountUseCase(uow).execute(
        TENANT_ID,
        CreatePartnerAccountCmd(
            trading_partner_id=partner_id,
            account_id="BLUEBUFFALO",
            name="Blue Buffalo Duplicate",
        ),
    )
    assert dup.is_err
    assert dup.unwrap_err().code == EdiErrorCode.ACCOUNT_ALREADY_EXISTS


async def test_delete_unreferenced_outbound_envelope_succeeds_even_when_accounts_exist() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)

    env = (
        await CreateEdiEnvelopeUseCase(uow).execute(
            TENANT_ID,
            CreateEdiEnvelopeCmd(
                trading_partner_id=partner_id,
                name="OpenAS2 Outbound",
                standard="X12",
                interchange_sender_id="GLTP",
                interchange_receiver_id="OPENAS2EDI",
                gs_sender_id="GLTP",
                gs_receiver_id="OPENAS2EDI",
            ),
        )
    ).unwrap()

    await CreatePartnerAccountUseCase(uow).execute(
        TENANT_ID,
        CreatePartnerAccountCmd(
            trading_partner_id=partner_id,
            account_id="bluebuffalo",
            name="Blue Buffalo",
        ),
    )

    # Envelopes are strictly outbound — not coupled to PartnerAccount
    del_env = await DeleteEdiEnvelopeUseCase(uow).execute(TENANT_ID, env.id)
    assert del_env.is_ok


async def test_inbound_route_rejects_passthrough_with_content_match_rule() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)

    acct = (
        await CreatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            CreatePartnerAccountCmd(
                trading_partner_id=partner_id,
                account_id="bluebuffalo",
                name="Blue Buffalo",
            ),
        )
    ).unwrap()

    res = await CreateInboundRouteUseCase(uow).create_inbound_route(
        TENANT_ID,
        CreateInboundRouteCmd(
            name="Invalid Passthrough",
            trading_partner_id=partner_id,
            partner_account_id=acct.id,
            isa_sender_id="OPENAS2EDI",
            isa_receiver_id="GLTP",
            content_match_rule=SegmentQualifierRule(
                segment="L11",
                qualifier_element="L1102",
                qualifier_value="CR",
                value_element="L1101",
                equals="BLUEBUFFALO",
            ),
            processing_mode="PASSTHROUGH",
            as2_connection_id="as2_target",
        ),
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CONTENT_MATCH_RULE


async def test_inbound_route_update_rejects_switching_to_passthrough_with_content_match_rule() -> (
    None
):
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)
    now = datetime.now(UTC)
    uow.webhooks.webhooks["wh_1"] = Webhook(
        id="wh_1",
        tenant_id=TENANT_ID,
        name="Greatlakes Webhook",
        url="https://erp.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
    )

    acct = (
        await CreatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            CreatePartnerAccountCmd(
                trading_partner_id=partner_id,
                account_id="bluebuffalo",
                name="Blue Buffalo",
            ),
        )
    ).unwrap()

    route = (
        await CreateInboundRouteUseCase(uow).create_inbound_route(
            TENANT_ID,
            CreateInboundRouteCmd(
                name="Blue Buffalo 204",
                trading_partner_id=partner_id,
                partner_account_id=acct.id,
                isa_sender_id="OPENAS2EDI",
                isa_receiver_id="GLTP",
                content_match_rule=SegmentQualifierRule(
                    segment="L11",
                    qualifier_element="L1102",
                    qualifier_value="CR",
                    value_element="L1101",
                    equals="BLUEBUFFALO",
                ),
                webhook_id="wh_1",
            ),
        )
    ).unwrap()

    upd = await UpdateInboundRouteUseCase(uow).update_inbound_route(
        TENANT_ID,
        route.id,
        UpdateInboundRouteCmd(processing_mode="PASSTHROUGH"),
    )
    assert upd.is_err
    assert upd.unwrap_err().code == EdiErrorCode.INVALID_CONTENT_MATCH_RULE


async def test_delete_partner_account_blocked_while_referenced_by_inbound_route() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)

    now = datetime.now(UTC)
    uow.webhooks.webhooks["wh_1"] = Webhook(
        id="wh_1",
        tenant_id=TENANT_ID,
        name="ERP Webhook",
        url="https://erp.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
    )

    acct = (
        await CreatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            CreatePartnerAccountCmd(
                trading_partner_id=partner_id,
                account_id="bluebuffalo",
                name="Blue Buffalo",
            ),
        )
    ).unwrap()

    route_res = await CreateInboundRouteUseCase(uow).create_inbound_route(
        TENANT_ID,
        CreateInboundRouteCmd(
            name="Blue Buffalo Route",
            trading_partner_id=partner_id,
            partner_account_id=acct.id,
            isa_sender_id="OPENAS2EDI",
            isa_receiver_id="GLTP",
            webhook_id="wh_1",
        ),
    )
    assert route_res.is_ok

    del_acct = await DeletePartnerAccountUseCase(uow).execute(TENANT_ID, acct.id)
    assert del_acct.is_err
    assert del_acct.unwrap_err().code == EdiErrorCode.ACCOUNT_IN_USE


async def test_list_inbound_routes_preserves_account_binding() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)
    now = datetime.now(UTC)
    uow.webhooks.webhooks["wh_list"] = Webhook(
        id="wh_list",
        tenant_id=TENANT_ID,
        name="TMS Webhook",
        url="https://tms.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
    )
    acct = (
        await CreatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            CreatePartnerAccountCmd(
                trading_partner_id=partner_id,
                account_id="bluebuffalo",
                name="Blue Buffalo",
            ),
        )
    ).unwrap()
    rule = SegmentQualifierRule(
        transaction_type="204",
        segment="L11",
        qualifier_element="L1102",
        qualifier_value="CR",
        value_element="L1101",
        equals="BLUEBUFFALO",
    )
    created = (
        await CreateInboundRouteUseCase(uow).create_inbound_route(
            TENANT_ID,
            CreateInboundRouteCmd(
                name="Blue Buffalo 204",
                trading_partner_id=partner_id,
                partner_account_id=acct.id,
                isa_sender_id="OPENAS2EDI",
                isa_receiver_id="GLTP",
                gs_sender_id="OPENAS2EDI",
                gs_receiver_id="GLTP",
                transaction_type="204",
                content_match_rule=rule,
                webhook_id="wh_list",
            ),
        )
    ).unwrap()

    listed = await ListInboundRoutesUseCase(uow).list_inbound_routes(TENANT_ID)
    matched = next(v for v in listed if v.route.id == created.id)
    assert matched.route is created
    assert matched.route.partner_account_id == acct.id
    assert matched.route.content_match_rule == rule
    assert matched.destination_name == "TMS Webhook"


async def test_list_outbound_routes_preserves_account_binding() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)
    sftp = SftpConnection.create(
        tenant_id=TENANT_ID,
        trading_partner_id=partner_id,
        name="Partner SFTP",
        host="sftp.example.com",
        username="edi",
        credentials_vault_ref="vault://edi/credential/test_sftp",
    ).unwrap()
    await uow.sftp_connections.save(sftp)
    acct = (
        await CreatePartnerAccountUseCase(uow).execute(
            TENANT_ID,
            CreatePartnerAccountCmd(
                trading_partner_id=partner_id,
                account_id="morganfoods",
                name="Morgan Foods",
            ),
        )
    ).unwrap()
    created = (
        await CreateOutboundRouteUseCase(uow).execute(
            TENANT_ID,
            CreateOutboundRouteCmd(
                name="Morgan Outbound",
                trading_partner_id=partner_id,
                partner_account_id=acct.id,
                transaction_type="990",
                sftp_connection_id=sftp.id,
            ),
        )
    ).unwrap()

    listed = await ListOutboundRoutesUseCase(uow).execute(TENANT_ID)
    matched = next(v for v in listed if v.route.id == created.id)
    assert matched.route is created
    assert matched.route.partner_account_id == acct.id
    assert matched.destination_name == "Partner SFTP"


async def test_list_inbound_routes_degrades_gracefully_on_unresolvable_destination() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner_id = await _seed_partner(uow)
    now = datetime.now(UTC)
    broken = InboundRoute(
        id="edi_inb_rt_broken",
        tenant_id=TENANT_ID,
        trading_partner_id=partner_id,
        name="Orphan Dest Route",
        active=False,
        created_at=now,
        updated_at=now,
    )
    uow.inbound_routes.inbound_routes[broken.id] = broken

    listed = await ListInboundRoutesUseCase(uow).list_inbound_routes(TENANT_ID)
    matched = next(v for v in listed if v.route.id == broken.id)
    assert matched.connection_type is None
    assert matched.destination_name == "Unknown"
