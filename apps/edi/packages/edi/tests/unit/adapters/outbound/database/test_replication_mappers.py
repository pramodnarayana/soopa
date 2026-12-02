"""Unit Tests for V1 Control-Plane -> Data-Plane Replication Mappers & REPLICATION_GRAPH."""

from __future__ import annotations

from datetime import UTC, datetime

from config_sync.domain.enums import ConfigChangeAction
from database.models import Webhook

from edi.adapters.outbound.database.base_repository import _EDI_CONFIG_SYNC_EVENTS
from edi.adapters.outbound.database.models.control_plane import (
    As2Connection,
    EdiEnvelope,
    InboundRoute,
    LocalAs2Profile,
    OutboundRoute,
    PartnerAccount,
    SftpConnection,
    TradingPartner,
)
from edi.adapters.outbound.database.replication_mappers import (
    map_as2_connection,
    map_edi_envelope,
    map_inbound_route,
    map_local_as2_profile,
    map_outbound_route,
    map_partner_account,
    map_sftp_connection,
    map_trading_partner,
    map_webhook,
)
from edi.adapters.outbound.database.replication_registry import REPLICATION_GRAPH


def test_replication_graph_has_nine_entities_with_no_shared_flag() -> None:
    assert set(REPLICATION_GRAPH.keys()) == {
        "local_as2_profile",
        "trading_partner",
        "webhook",
        "edi_envelope",
        "partner_account",
        "as2_connection",
        "sftp_connection",
        "inbound_route",
        "outbound_route",
    }
    for spec in REPLICATION_GRAPH.values():
        assert spec.include_shared is False


def test_every_replicated_entity_has_config_sync_upsert_delete_events() -> None:
    by_entity: dict[str, set[ConfigChangeAction]] = {}
    for entity_type, action, _id_field in _EDI_CONFIG_SYNC_EVENTS.values():
        by_entity.setdefault(entity_type, set()).add(action)
    for entity_key in REPLICATION_GRAPH:
        assert by_entity.get(entity_key) == {
            ConfigChangeAction.UPSERT,
            ConfigChangeAction.DELETE,
        }, f"Entity '{entity_key}' missing UPSERT/DELETE in _EDI_CONFIG_SYNC_EVENTS"


def test_map_local_as2_profile() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    t2 = datetime(2026, 1, 2, tzinfo=UTC)
    entity = LocalAs2Profile(
        id="lap_1",
        tenant_id="ten_1",
        name="Prod Station",
        as2_id="ACME_AS2",
        environment="PROD",
        is_default=True,
        public_cert_pem="CERT",
        private_key_vault_ref="vault://k1",
        cert_fingerprint_sha256="AA:BB",
        cert_serial_number="1",
        cert_subject_cn="ACME_AS2",
        cert_not_before=t1,
        cert_not_after=t2,
        prev_public_cert_pem=None,
        prev_private_key_vault_ref=None,
        prev_cert_not_after=None,
        active=True,
        created_at=t1,
        updated_at=t2,
    )
    mapped = map_local_as2_profile(entity)
    assert mapped["id"] == "lap_1"
    assert mapped["as2_id"] == "ACME_AS2"
    assert mapped["private_key_vault_ref"] == "vault://k1"


def test_map_trading_partner() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    entity = TradingPartner(
        id="tp_1",
        tenant_id="ten_1",
        name="Walmart",
        status="ACTIVE",
        contact_name="Ops",
        contact_email="edi@walmart.com",
        functional_ack_mode="ON_ACCEPT",
        created_at=t1,
        updated_at=t1,
    )
    mapped = map_trading_partner(entity)
    assert mapped["id"] == "tp_1"
    assert mapped["name"] == "Walmart"
    assert mapped["functional_ack_mode"] == "ON_ACCEPT"


def test_map_as2_connection() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    entity = As2Connection(
        id="as2c_1",
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        local_profile_id="lap_1",
        name="Walmart Prod",
        environment="PROD",
        remote_as2_id="WALMART_AS2",
        remote_url="http://as2.walmart.com/inbox",
        remote_signing_cert_pem="CERT",
        encryption_algorithm="AES256",
        signature_algorithm="SHA256",
        mdn_mode="SYNC",
        mdn_signing_algorithm="SHA256",
        compression_enabled=False,
        require_signed_inbound=True,
        require_encrypted_inbound=True,
        active=True,
        created_at=t1,
        updated_at=t1,
    )
    mapped = map_as2_connection(entity)
    assert mapped["id"] == "as2c_1"
    assert mapped["remote_url"] == "http://as2.walmart.com/inbox"


def test_map_sftp_connection() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    entity = SftpConnection(
        id="sftpc_1",
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        name="Walmart SFTP",
        environment="PROD",
        host="sftp.walmart.com",
        port=22,
        username="edi",
        credentials_vault_ref="vault://sftp/1",
        active=True,
        created_at=t1,
        updated_at=t1,
    )
    mapped = map_sftp_connection(entity)
    assert mapped["id"] == "sftpc_1"
    assert mapped["trading_partner_id"] == "tp_1"


def test_map_webhook() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    wh = Webhook(
        id="wh_1",
        tenant_id="ten_1",
        name="ERP",
        url="https://erp.example.com",
        auth_header_vault_ref=None,
        active=True,
        created_at=t1,
        updated_at=t1,
    )
    assert map_webhook(wh)["id"] == "wh_1"


def test_map_edi_envelope() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    env = EdiEnvelope(
        id="edi_env_1",
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        name="Walmart X12",
        standard="X12",
        version="005010",
        usage_indicator="P",
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="ME",
        interchange_receiver_qualifier="08",
        interchange_receiver_id="WMT",
        gs_sender_id="ME",
        gs_receiver_id="WMT",
        created_at=t1,
        updated_at=t1,
    )
    mapped_env = map_edi_envelope(env)
    assert mapped_env["id"] == "edi_env_1"
    assert mapped_env["standard"] == "X12"
    assert mapped_env["interchange_sender_id"] == "ME"


def test_map_inbound_route() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    rule = {
        "rule_type": "SEGMENT_QUALIFIER",
        "transaction_type": "204",
        "segment": "L11",
        "qualifier_element": "L1102",
        "qualifier_value": "CR",
        "value_element": "L1101",
        "equals": "BLUEBUFFALO",
    }
    in_r = InboundRoute(
        id="ir_1",
        tenant_id="ten_1",
        name="In",
        trading_partner_id="tp_1",
        partner_account_id="edi_acct_1",
        content_match_rule=rule,
        as2_connection_id="as2c_1",
        connection_type="AS2",
        active=True,
        created_at=t1,
        updated_at=t1,
    )
    mapped_in = map_inbound_route(in_r)
    assert mapped_in["as2_connection_id"] == "as2c_1"
    assert mapped_in["partner_account_id"] == "edi_acct_1"
    assert mapped_in["content_match_rule"] == rule
    assert mapped_in["functional_ack_mode"] is None

    overridden = InboundRoute(
        id="ir_2",
        tenant_id="ten_1",
        name="In Override",
        trading_partner_id="tp_1",
        as2_connection_id="as2c_1",
        connection_type="AS2",
        functional_ack_mode="ALWAYS",
        active=True,
        created_at=t1,
        updated_at=t1,
    )
    assert map_inbound_route(overridden)["functional_ack_mode"] == "ALWAYS"


def test_map_outbound_route() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    out_r = OutboundRoute(
        id="or_1",
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        name="Out",
        transaction_type="856",
        edi_envelope_id="edi_env_1",
        sftp_connection_id="sftpc_1",
        connection_type="SFTP",
        active=True,
        created_at=t1,
        updated_at=t1,
    )
    mapped_out = map_outbound_route(out_r)
    assert mapped_out["sftp_connection_id"] == "sftpc_1"
    assert mapped_out["transaction_type"] == "856"
    assert mapped_out["edi_envelope_id"] == "edi_env_1"


def test_map_partner_account() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    acct = PartnerAccount(
        id="edi_acct_1",
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        account_id="bluebuffalo",
        name="Blue Buffalo",
        status="ACTIVE",
        created_at=t1,
        updated_at=t1,
    )
    mapped = map_partner_account(acct)
    assert mapped["id"] == "edi_acct_1"
    assert mapped["account_id"] == "bluebuffalo"
    assert mapped["name"] == "Blue Buffalo"
    assert mapped["status"] == "ACTIVE"
