"""Unit tests for EDI Routing Behavioral Aggregates and Read-Only Webhook Value Object.

Verifies:
- InboundRoute, OutboundRoute, EdiEnvelope (X12 & EDIFACT) aggregates, and Webhook Value Object
- Destination mutual exclusivity enforcement (bind_destination & atomic update)
- Timezone-aware UTC timestamps, identity equality, and no-op update guards
- Invariant validation returning Result[T, EdiRoutingError] without exceptions
- Internal DomainEvent recording via self.add_domain_event()
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime

import pytest
from seedwork.domain.types import UNSET
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id

from edi.domain.constants import EdiIdPrefix
from edi.domain.enums import EdiEventType
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiRoutingError
from edi.domain.routing.destination import RouteDestination
from edi.domain.routing.edi_envelope import EdiEnvelope, EdiEnvelopeHeaders
from edi.domain.routing.enums import (
    EdiConnectionType,
    EdiDirection,
    EdiEnvelopeStandard,
    EdiUsageIndicator,
    ProcessingMode,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.routing.webhook import Webhook


def test_inbound_route_creation_success_with_single_destination() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)
    webhook_id = generate_id(EdiIdPrefix.EDI_WEBHOOK)

    result = InboundRoute.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        transaction_type="850",
        webhook_id=webhook_id,
        name="Purchase Orders Route",
        processing_mode=ProcessingMode.TRANSFORM,
    )

    assert result.is_ok
    route = result.unwrap()
    assert route.id.startswith("edi_inb_rt_")
    assert route.tenant_id == tenant_id
    assert route.isa_sender_id == "SENDER1"
    assert route.isa_receiver_id == "RECEIVER1"
    assert route.transaction_type == "850"
    assert route.webhook_id == webhook_id
    assert route.as2_connection_id is None
    assert route.sftp_connection_id is None
    assert route.connection_type == EdiConnectionType.WEBHOOK
    assert route.direction == EdiDirection.INBOUND
    assert route.active is False
    assert route.created_at.tzinfo is not None
    assert route.updated_at.tzinfo is not None
    assert route != replace(route)
    assert isinstance(hash(route), int)

    events = route.pull_domain_events()
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, ProvisioningEvent)
    assert event.event_type == EdiEventType.edi_inbound_route_created
    assert event.tenant_id == tenant_id
    assert event.resource_id == route.id


def test_inbound_route_creation_fails_when_multiple_destinations_specified() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)
    webhook_id = generate_id(EdiIdPrefix.EDI_WEBHOOK)
    as2_connection_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)

    result = InboundRoute.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        webhook_id=webhook_id,
        as2_connection_id=as2_connection_id,
    )

    assert result.is_err
    error = result.unwrap_err()
    assert isinstance(error, EdiRoutingError)
    assert error.code == EdiErrorCode.INVALID_DESTINATION_MUTUAL_EXCLUSIVITY


def test_inbound_route_creation_fails_when_trading_partner_id_is_blank() -> None:
    result = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id="   ",
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
    )
    assert result.is_err
    assert result.unwrap_err().code == EdiErrorCode.INVALID_MATCHING_CRITERIA


def test_inbound_route_creation_fails_when_sender_or_receiver_is_blank() -> None:
    result = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="",
        isa_receiver_id="RECEIVER1",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
    )
    assert result.is_err
    assert result.unwrap_err().code == EdiErrorCode.INVALID_MATCHING_CRITERIA


def test_inbound_route_bind_destination_switches_target() -> None:
    as2_connection_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)
    route = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
    ).unwrap()
    _ = route.pull_domain_events()

    bind_res = route.bind_destination(
        as2_connection_id=as2_connection_id,
        destination_name="Acme AS2 Target",
    )
    assert bind_res.is_ok
    assert route.webhook_id is None
    assert route.as2_connection_id == as2_connection_id
    assert route.sftp_connection_id is None
    assert route.connection_type == EdiConnectionType.AS2
    assert route.destination_name == "Acme AS2 Target"

    events = route.pull_domain_events()
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, ProvisioningEvent)
    assert event.event_type == EdiEventType.edi_inbound_route_updated


def test_inbound_route_bind_destination_fails_on_multiple_targets() -> None:
    route = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
    ).unwrap()
    _ = route.pull_domain_events()

    bind_res = route.bind_destination(
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
        sftp_connection_id=generate_id(EdiIdPrefix.EDI_SFTP_CONNECTION),
    )
    assert bind_res.is_err
    assert bind_res.unwrap_err().code == EdiErrorCode.INVALID_DESTINATION_MUTUAL_EXCLUSIVITY
    assert len(route.pull_domain_events()) == 0


def test_inbound_route_lifecycle_transitions() -> None:
    del_idem = generate_id(SystemIdPrefix.IDEMPOTENCY)
    route = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
    ).unwrap()
    _ = route.pull_domain_events()

    act_res = route.activate()
    assert act_res.is_ok
    assert route.active is True
    events = route.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ProvisioningEvent)
    assert events[0].event_type == EdiEventType.edi_inbound_route_updated

    # Activating already active fails with first-class error
    act_dup = route.activate()
    assert act_dup.is_err
    assert act_dup.unwrap_err().code == EdiErrorCode.ROUTE_ALREADY_ACTIVE

    deact_res = route.deactivate()
    assert deact_res.is_ok
    assert route.active is False
    assert len(route.pull_domain_events()) == 1

    # Deactivating already inactive fails with first-class error
    deact_dup = route.deactivate()
    assert deact_dup.is_err
    assert deact_dup.unwrap_err().code == EdiErrorCode.ROUTE_ALREADY_INACTIVE

    del_res = route.mark_deleted(idempotency_key=del_idem)
    assert del_res.is_ok
    del_events = route.pull_domain_events()
    assert len(del_events) == 1
    assert isinstance(del_events[0], ProvisioningEvent)
    assert del_events[0].event_type == EdiEventType.edi_inbound_route_deleted
    assert del_events[0].idempotency_key == del_idem


def test_inbound_route_atomic_update_emits_single_event() -> None:
    webhook_id = generate_id(EdiIdPrefix.EDI_WEBHOOK)
    as2_connection_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)
    upd_idem = generate_id(SystemIdPrefix.IDEMPOTENCY)

    route = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="OLD_SND",
        isa_receiver_id="OLD_RCV",
        webhook_id=webhook_id,
    ).unwrap()
    _ = route.pull_domain_events()

    # No-op update emits zero events
    noop_res = route.update(isa_sender_id="OLD_SND")
    assert noop_res.is_ok
    assert len(route.pull_domain_events()) == 0

    upd_res = route.update(
        isa_sender_id="NEW_SND",
        isa_receiver_id="NEW_RCV",
        gs_sender_id="GS_SND",
        gs_receiver_id="GS_RCV",
        transaction_type="855",
        processing_mode=ProcessingMode.PASSTHROUGH,
        name="Updated PO Ack",
        trading_partner_id=trading_partner_id,
        webhook_id=None,
        as2_connection_id=as2_connection_id,
        active=True,
        idempotency_key=upd_idem,
    )
    assert upd_res.is_ok
    assert route.isa_sender_id == "NEW_SND"
    assert route.isa_receiver_id == "NEW_RCV"
    assert route.gs_sender_id == "GS_SND"
    assert route.gs_receiver_id == "GS_RCV"
    assert route.transaction_type == "855"
    assert route.processing_mode == ProcessingMode.PASSTHROUGH
    assert route.name == "Updated PO Ack"
    assert route.trading_partner_id == trading_partner_id
    assert route.as2_connection_id == as2_connection_id
    assert route.webhook_id is None
    assert route.active is True

    # Must emit exactly ONE event with the supplied idempotency_key
    events = route.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ProvisioningEvent)
    assert events[0].event_type == EdiEventType.edi_inbound_route_updated
    assert events[0].idempotency_key == upd_idem

    # Atomic failure leaves state untouched (clearing both trading_partner_id and ISA fails)
    bad_upd = route.update(
        name="Should Not Apply",
        trading_partner_id=None,
        isa_sender_id="   ",
        webhook_id=UNSET,
    )
    assert bad_upd.is_err
    assert route.name == "Updated PO Ack"
    assert len(route.pull_domain_events()) == 0


def test_outbound_route_creation_enforces_destination_exclusivity() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    as2_target_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)

    result = OutboundRoute.create(
        tenant_id=tenant_id,
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        name="Outbound Invoices",
        as2_connection_id=as2_target_id,
    )
    assert result.is_ok
    route = result.unwrap()
    assert route.id.startswith("edi_outb_rt_")
    assert route.as2_connection_id == as2_target_id
    assert route.connection_type == EdiConnectionType.AS2
    assert route.direction == EdiDirection.OUTBOUND
    assert route.transaction_type == "*"
    assert route.edi_envelope_id is None
    assert route.active is True
    assert route.created_at.tzinfo is not None
    assert route.updated_at.tzinfo is not None
    assert route != replace(route)
    assert isinstance(hash(route), int)

    events = route.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ProvisioningEvent)
    assert events[0].event_type == EdiEventType.edi_outbound_route_created

    # Multiple targets fail
    bad_res = OutboundRoute.create(
        tenant_id=tenant_id,
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        as2_connection_id=generate_id(EdiIdPrefix.EDI_AS2_CONNECTION),
        sftp_connection_id=generate_id(EdiIdPrefix.EDI_SFTP_CONNECTION),
    )
    assert bad_res.is_err
    assert bad_res.unwrap_err().code == EdiErrorCode.INVALID_DESTINATION_MUTUAL_EXCLUSIVITY


def test_outbound_route_atomic_update_lifecycle() -> None:
    as2_target_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)
    sftp_connection_id = generate_id(EdiIdPrefix.EDI_SFTP_CONNECTION)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)
    upd_idem = generate_id(SystemIdPrefix.IDEMPOTENCY)
    del_idem = generate_id(SystemIdPrefix.IDEMPOTENCY)

    route = OutboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=trading_partner_id,
        name="Initial Outbound",
        as2_connection_id=as2_target_id,
    ).unwrap()
    _ = route.pull_domain_events()

    # No-op update emits zero events
    noop_upd = route.update(name="Initial Outbound")
    assert noop_upd.is_ok
    assert len(route.pull_domain_events()) == 0

    # Rebind to SFTP + activate + rename in one atomic update
    upd = route.update(
        name="SFTP Invoices",
        trading_partner_id=trading_partner_id,
        as2_connection_id=None,
        sftp_connection_id=sftp_connection_id,
        active=True,
        idempotency_key=upd_idem,
    )
    assert upd.is_ok
    assert route.name == "SFTP Invoices"
    assert route.trading_partner_id == trading_partner_id
    assert route.as2_connection_id is None
    assert route.sftp_connection_id == sftp_connection_id
    assert route.connection_type == EdiConnectionType.SFTP
    assert route.active is True

    events = route.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ProvisioningEvent)
    assert events[0].event_type == EdiEventType.edi_outbound_route_updated
    assert events[0].idempotency_key == upd_idem

    assert route.activate().is_err
    assert route.deactivate().is_ok
    assert route.active is False
    _ = route.pull_domain_events()

    del_res = route.mark_deleted(idempotency_key=del_idem)
    assert del_res.is_ok
    del_events = route.pull_domain_events()
    assert len(del_events) == 1
    assert isinstance(del_events[0], ProvisioningEvent)
    assert del_events[0].event_type == EdiEventType.edi_outbound_route_deleted


def test_outbound_route_update_rejects_null_trading_partner_id() -> None:
    partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)
    route = OutboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=partner_id,
        name="Outbound Route",
        as2_connection_id=generate_id(EdiIdPrefix.EDI_AS2_CONNECTION),
    ).unwrap()
    _ = route.pull_domain_events()

    bad_res = route.update(trading_partner_id=None)
    assert bad_res.is_err
    assert bad_res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED
    assert route.trading_partner_id == partner_id
    assert len(route.pull_domain_events()) == 0


def test_route_destination_value_object_mutual_exclusivity() -> None:
    wh_id = generate_id(EdiIdPrefix.EDI_WEBHOOK)
    as2_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)
    sftp_id = generate_id(EdiIdPrefix.EDI_SFTP_CONNECTION)

    wh_dest = RouteDestination.for_webhook(wh_id, "Webhook Target")
    assert wh_dest.target_id == wh_id
    assert wh_dest.connection_type == EdiConnectionType.WEBHOOK
    assert wh_dest.destination_name == "Webhook Target"

    as2_dest = RouteDestination.for_as2(as2_id)
    assert as2_dest.target_id == as2_id
    assert as2_dest.connection_type == EdiConnectionType.AS2

    sftp_dest = RouteDestination.for_sftp(sftp_id)
    assert sftp_dest.target_id == sftp_id
    assert sftp_dest.connection_type == EdiConnectionType.SFTP

    bad_res = RouteDestination.from_targets(webhook_id=wh_id, as2_connection_id=as2_id)
    assert bad_res.is_err
    assert bad_res.unwrap_err().code == EdiErrorCode.INVALID_DESTINATION_MUTUAL_EXCLUSIVITY


def test_route_binding_using_value_object() -> None:
    wh_init_id = generate_id(EdiIdPrefix.EDI_WEBHOOK)
    as2_dest_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION)

    route = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        destination=RouteDestination.for_webhook(wh_init_id),
    ).unwrap()

    assert route.webhook_id == wh_init_id
    assert route.connection_type == EdiConnectionType.WEBHOOK

    new_dest = RouteDestination.for_as2(as2_dest_id, "Partner 88")
    rebind = route.bind_destination(new_dest)
    assert rebind.is_ok
    assert route.webhook_id is None
    assert route.as2_connection_id == as2_dest_id
    assert route.destination_name == "Partner 88"
    assert route.connection_type == EdiConnectionType.AS2


def test_edi_envelope_x12_lifecycle() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)

    # Rejects blank trading_partner_id
    bad_res = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id="",
        name="Walmart X12",
        standard="X12",
        interchange_sender_id="SND",
        interchange_receiver_id="RCV",
        gs_sender_id="SND",
        gs_receiver_id="RCV",
    )
    assert bad_res.is_err
    assert bad_res.unwrap_err().code == EdiErrorCode.INVALID_MATCHING_CRITERIA

    # Rejects X12 with syntax_identifier
    bad_syntax = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        name="Walmart X12",
        standard="X12",
        interchange_sender_id="SND",
        interchange_receiver_id="RCV",
        gs_sender_id="SND",
        gs_receiver_id="RCV",
        syntax_identifier="UNOA:3",
    )
    assert bad_syntax.is_err

    res = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        name="Walmart Prod X12",
        standard="X12",
        version="005010",
        usage_indicator="P",
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="SND01",
        interchange_receiver_qualifier="08",
        interchange_receiver_id="RCV01",
        gs_sender_id="GS_SND01",
        gs_receiver_id="GS_RCV01",
    )
    assert res.is_ok
    envelope = res.unwrap()
    assert envelope.id.startswith("edi_env_")
    assert envelope.standard == EdiEnvelopeStandard.X12
    assert envelope.usage_indicator == EdiUsageIndicator.PRODUCTION
    assert envelope.syntax_identifier is None
    assert envelope.created_at.tzinfo is not None
    assert envelope.updated_at.tzinfo is not None
    assert envelope != replace(envelope)
    assert isinstance(hash(envelope), int)
    events = envelope.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ProvisioningEvent)
    assert events[0].event_type == EdiEventType.edi_envelope_created

    # No-op update emits zero events
    noop_upd = envelope.update(interchange_sender_id="SND01")
    assert noop_upd.is_ok
    assert len(envelope.pull_domain_events()) == 0

    upd_bad = envelope.update(interchange_sender_id="  ")
    assert upd_bad.is_err
    assert envelope.interchange_sender_id == "SND01"

    upd_ok = envelope.update(name="Acme 810 Envelope", gs_sender_id="GS01", usage_indicator="T")
    assert upd_ok.is_ok
    assert envelope.name == "Acme 810 Envelope"
    assert envelope.gs_sender_id == "GS01"
    assert envelope.usage_indicator == EdiUsageIndicator.TEST
    upd_events = envelope.pull_domain_events()
    assert len(upd_events) == 1
    assert isinstance(upd_events[0], ProvisioningEvent)
    assert upd_events[0].event_type == EdiEventType.edi_envelope_updated

    headers = envelope.to_envelope_headers(transaction_type="810")
    assert isinstance(headers, EdiEnvelopeHeaders)
    assert headers.standard == "X12"
    assert headers.interchange_sender_id == "SND01"
    assert headers.gs_sender_id == "GS01"
    assert headers.usage_indicator == "T"
    assert headers.transaction_type == "810"

    del_res = envelope.mark_deleted()
    assert del_res.is_ok
    del_events = envelope.pull_domain_events()
    assert len(del_events) == 1
    assert isinstance(del_events[0], ProvisioningEvent)
    assert del_events[0].event_type == EdiEventType.edi_envelope_deleted


def test_edi_envelope_edifact_invariants() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)

    # Rejects EDIFACT with GS IDs
    bad_gs = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        name="EU EDIFACT",
        standard="EDIFACT",
        interchange_sender_id="5012345678900",
        interchange_receiver_id="5098765432100",
        gs_sender_id="ILLEGAL_GS",
        syntax_identifier="UNOC:3",
    )
    assert bad_gs.is_err

    # Valid EDIFACT with 3-char qualifier 'ZZZ' and no GS IDs
    ok_res = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        name="EU Prod EDIFACT",
        standard="EDIFACT",
        version="D96A",
        usage_indicator="P",
        interchange_sender_qualifier="14",
        interchange_sender_id="5012345678900",
        interchange_receiver_qualifier="ZZZ",
        interchange_receiver_id="PARTNER_EU",
        syntax_identifier="UNOC:3",
    )
    assert ok_res.is_ok
    env = ok_res.unwrap()
    assert env.standard == EdiEnvelopeStandard.EDIFACT
    assert env.syntax_identifier == "UNOC:3"
    assert env.gs_sender_id is None
    assert env.gs_receiver_id is None
    assert env.interchange_receiver_qualifier == "ZZZ"

    headers = env.to_envelope_headers(transaction_type="ORDERS")
    assert headers.standard == "EDIFACT"
    assert headers.syntax_identifier == "UNOC:3"
    assert headers.gs_sender_id is None
    assert headers.transaction_type == "ORDERS"


def test_edi_envelope_update_enforces_symmetric_standard_invariants() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)

    env = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=trading_partner_id,
        name="X12 Env",
        standard="X12",
        interchange_sender_id="SND",
        interchange_receiver_id="RCV",
        gs_sender_id="SND",
        gs_receiver_id="RCV",
    ).unwrap()

    # Explicitly setting syntax_identifier on an X12 envelope fails validation
    bad_x12 = env.update(syntax_identifier="UNOA:3")
    assert bad_x12.is_err
    assert env.syntax_identifier is None

    # Switching X12 -> EDIFACT auto-clears stale GS IDs when caller leaves them UNSET
    switch_to_edifact = env.update(
        standard="EDIFACT",
        version="D96A",
        syntax_identifier="UNOC:3",
    )
    assert switch_to_edifact.is_ok
    assert env.standard == EdiEnvelopeStandard.EDIFACT
    assert env.gs_sender_id is None
    assert env.gs_receiver_id is None
    assert env.syntax_identifier == "UNOC:3"

    # Explicitly passing gs_sender_id on an EDIFACT envelope fails validation
    bad_edifact = env.update(gs_sender_id="ILLEGAL_GS")
    assert bad_edifact.is_err
    assert env.gs_sender_id is None

    # Switching EDIFACT -> X12 auto-clears stale syntax_identifier when caller leaves it UNSET
    switch_to_x12 = env.update(
        standard="X12",
        version="005010",
        gs_sender_id="SND",
        gs_receiver_id="RCV",
    )
    assert switch_to_x12.is_ok
    assert env.standard == EdiEnvelopeStandard.X12
    assert env.syntax_identifier is None
    assert env.gs_sender_id == "SND"


def test_webhook_readonly_value_object() -> None:
    now = datetime.now(UTC)
    wh_id = generate_id(EdiIdPrefix.EDI_WEBHOOK)
    tenant_id = generate_id(EdiIdPrefix.TENANT)

    wh = Webhook(
        id=wh_id,
        tenant_id=tenant_id,
        name="ERP Webhook",
        url="https://erp.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
        auth_header_vault_ref="vault://webhooks/erp",
    )
    assert wh.id == wh_id
    assert wh.tenant_id == tenant_id
    assert wh.active is True
    assert wh == Webhook(
        id=wh_id,
        tenant_id=tenant_id,
        name="ERP Webhook",
        url="https://erp.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
        auth_header_vault_ref="vault://webhooks/erp",
    )

    attr_name = "name"
    with pytest.raises(FrozenInstanceError):
        setattr(wh, attr_name, "Mutated")
