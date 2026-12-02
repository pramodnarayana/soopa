"""Zero-mock unit tests for V1 EDI SQLAlchemy Data Mappers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

from database.models.identity import Tenant as OrmTenant
from database.types import TenantSession
from identity.domain.constants import IdentityIdPrefix
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from ucp.domain.constants import LifecycleStatus, UcpIdPrefix

from edi.adapters.outbound.database.control_plane.as2_connection_repository import (
    SqlAlchemyAs2ConnectionRepository,
)
from edi.adapters.outbound.database.control_plane.edi_envelope_repository import (
    SqlAlchemyEdiEnvelopeRepository,
)
from edi.adapters.outbound.database.control_plane.inbound_route_repository import (
    SqlAlchemyInboundRouteRepository,
)
from edi.adapters.outbound.database.control_plane.local_as2_profile_repository import (
    SqlAlchemyLocalAs2ProfileRepository,
)
from edi.adapters.outbound.database.control_plane.tenant_repository import (
    SqlAlchemyTenantRepository,
)
from edi.adapters.outbound.database.control_plane.trading_partner_repository import (
    SqlAlchemyTradingPartnerRepository,
)
from edi.adapters.outbound.database.data_plane.ack_receipt_repository import (
    SqlAlchemyAckReceiptRepository,
)
from edi.adapters.outbound.database.data_plane.edi_message_repository import (
    SqlAlchemyEdiMessageRepository,
)
from edi.adapters.outbound.database.models.control_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.control_plane import (
    EdiEnvelope as OrmEdiEnvelope,
)
from edi.adapters.outbound.database.models.control_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.adapters.outbound.database.models.control_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.domain.constants import EdiIdPrefix
from edi.domain.enums import FunctionalAckMode
from edi.domain.routing.enums import EdiConnectionType, ProcessingMode
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import RecordStatus


def test_inbound_route_mapper_maps_all_explicit_fields() -> None:
    now = datetime.now(UTC)
    route_id = generate_id(EdiIdPrefix.EDI_INBOUND_ROUTE.value)
    tenant_id = generate_id(IdentityIdPrefix.TENANT.value)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER.value)
    webhook_id = generate_id(UcpIdPrefix.WEBHOOK.value)

    record = OrmInboundRoute(
        id=route_id,
        tenant_id=tenant_id,
        name="Inbound 850",
        isa_sender_id="PARTNER",
        isa_receiver_id="ACME",
        active=True,
        created_at=now,
        updated_at=now,
        trading_partner_id=trading_partner_id,
        gs_sender_id="GS_PARTNER",
        gs_receiver_id="GS_ACME",
        transaction_type="850",
        processing_mode=ProcessingMode.TRANSFORM.value,
        webhook_id=webhook_id,
        as2_connection_id=None,
        sftp_connection_id=None,
        connection_type=EdiConnectionType.WEBHOOK.value,
    )

    domain_model = SqlAlchemyInboundRouteRepository._to_domain_model(record)
    assert domain_model.id == route_id
    assert domain_model.trading_partner_id == trading_partner_id
    assert domain_model.webhook_id == webhook_id
    assert domain_model.connection_type == EdiConnectionType.WEBHOOK
    assert domain_model.functional_ack_mode is None

    overridden = SqlAlchemyInboundRouteRepository._to_domain_model(
        OrmInboundRoute(
            id=generate_id(EdiIdPrefix.EDI_INBOUND_ROUTE.value),
            tenant_id=tenant_id,
            name="Inbound 204 Override",
            isa_sender_id="PARTNER",
            isa_receiver_id="ACME",
            active=True,
            created_at=now,
            updated_at=now,
            trading_partner_id=trading_partner_id,
            transaction_type="204",
            processing_mode=ProcessingMode.TRANSFORM.value,
            webhook_id=webhook_id,
            connection_type=EdiConnectionType.WEBHOOK.value,
            functional_ack_mode=FunctionalAckMode.ALWAYS.value,
        )
    )
    assert overridden.functional_ack_mode == FunctionalAckMode.ALWAYS


def test_v1_partner_profile_connection_mappers() -> None:
    now = datetime.now(UTC)
    tenant_id = generate_id(IdentityIdPrefix.TENANT.value)
    tp_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER.value)
    lap_id = generate_id(EdiIdPrefix.EDI_LOCAL_AS2_PROFILE.value)
    as2c_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION.value)

    lap = SqlAlchemyLocalAs2ProfileRepository._to_domain_model(
        OrmLocalAs2Profile(
            id=lap_id,
            tenant_id=tenant_id,
            name="Prod",
            as2_id="ACME_AS2",
            environment="PROD",
            is_default=True,
            public_cert_pem="CERT",
            private_key_vault_ref="vault://k1",
            active=True,
            created_at=now,
            updated_at=now,
        )
    )
    assert lap.id == lap_id
    assert lap.as2_id == "ACME_AS2"

    tp = SqlAlchemyTradingPartnerRepository._to_domain_model(
        OrmTradingPartner(
            id=tp_id,
            tenant_id=tenant_id,
            name="Walmart",
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
    )
    assert tp.id == tp_id
    assert tp.name == "Walmart"
    assert tp.functional_ack_mode == FunctionalAckMode.NONE

    tp_ack = SqlAlchemyTradingPartnerRepository._to_domain_model(
        OrmTradingPartner(
            id=tp_id,
            tenant_id=tenant_id,
            name="Target",
            status="ACTIVE",
            functional_ack_mode=FunctionalAckMode.ON_ACCEPT.value,
            created_at=now,
            updated_at=now,
        )
    )
    assert tp_ack.functional_ack_mode == FunctionalAckMode.ON_ACCEPT

    conn = SqlAlchemyAs2ConnectionRepository._to_domain_model(
        OrmAs2Connection(
            id=as2c_id,
            tenant_id=tenant_id,
            trading_partner_id=tp_id,
            local_profile_id=lap_id,
            name="Walmart Prod",
            environment="PROD",
            remote_as2_id="WALMART_AS2",
            remote_url="http://as2.walmart.com/inbox",
            encryption_algorithm="AES256",
            signature_algorithm="SHA256",
            mdn_mode="SYNC",
            mdn_signing_algorithm="SHA256",
            compression_enabled=False,
            require_signed_inbound=True,
            require_encrypted_inbound=True,
            active=True,
            created_at=now,
            updated_at=now,
        )
    )
    assert conn.id == as2c_id
    assert conn.remote_url == "http://as2.walmart.com/inbox"

    env = SqlAlchemyEdiEnvelopeRepository._to_domain_model(
        OrmEdiEnvelope(
            id=generate_id(EdiIdPrefix.EDI_ENVELOPE.value),
            tenant_id=tenant_id,
            trading_partner_id=tp_id,
            name="Walmart X12",
            standard="X12",
            version="005010",
            usage_indicator="P",
            interchange_sender_qualifier="ZZ",
            interchange_sender_id="ACME",
            interchange_receiver_qualifier="08",
            interchange_receiver_id="WMT",
            gs_sender_id="ACME",
            gs_receiver_id="WMT",
            created_at=now,
            updated_at=now,
        )
    )
    assert env.trading_partner_id == tp_id
    assert env.standard.value == "X12"

    tenant = SqlAlchemyTenantRepository._to_domain_model(
        OrmTenant(
            id=tenant_id,
            idp_realm_name="realm",
            name="Acme",
            slug="acme",
            status=LifecycleStatus.ACTIVE.value,
            created_at=now,
            updated_at=now,
        )
    )
    assert tenant.id == tenant_id


def test_edi_message_mapper_preserves_as2_connection_id() -> None:
    tenant_id = generate_id(IdentityIdPrefix.TENANT.value)
    trace_id = generate_id(SystemIdPrefix.TRACE.value)
    msg_id = generate_id(EdiIdPrefix.EDI_MESSAGE.value)
    as2c_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION.value)

    msg = EdiMessage.create_outbound(
        id=msg_id,
        trace_id=trace_id,
        tenant_id=tenant_id,
        edi_data="ISA*00*...",
        format_standard="X12",
        transaction_type="850",
        sender_id="ACME",
        receiver_id="WMT",
        gs_sender_id="GS_ACME",
        gs_receiver_id="GS_WMT",
        trading_partner_id="tp_1",
    )
    msg.as2_connection_id = as2c_id
    msg.status = RecordStatus.DELIVERED

    orm_msg = SqlAlchemyEdiMessageRepository._to_orm_record(msg)
    round_tripped = SqlAlchemyEdiMessageRepository._to_domain_model(orm_msg)
    assert round_tripped.as2_connection_id == as2c_id
    assert round_tripped.status == RecordStatus.DELIVERED


def test_ack_receipt_repository_initializes_tenant_session() -> None:
    class _DummyTenantSession:
        info = {"session_type": "tenant"}

    dummy_session = _DummyTenantSession()
    repo = SqlAlchemyAckReceiptRepository(cast(TenantSession, dummy_session))
    assert repo.session is dummy_session
