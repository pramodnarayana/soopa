"""
Replication Registry — Infrastructure Wiring of the Dependency Graph.

This module is the SINGLE SOURCE OF TRUTH for which entities are replicated
and what their FK dependencies are. All tenant config entities strictly enforce
`include_shared=False` (zero cross-tenant shared AS2 records).
"""

from database.models import Webhook
from edi.adapters.outbound.database.models import control_plane, data_plane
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
from edi.domain.replication.graph import (
    EntityDependency,
    EntitySpec,
    EntitySpecProtocol,
    validate_replication_graph,
)

REPLICATION_GRAPH: dict[str, EntitySpecProtocol] = {
    # ---- Layer 0: Leaf entities (no FK dependencies) ----
    "local_as2_profile": EntitySpec(
        control_plane_model=control_plane.LocalAs2Profile,
        data_plane_model=data_plane.LocalAs2Profile,
        mapper=map_local_as2_profile,
        include_shared=False,
        soft_deletable=True,
        dependencies=(),
    ),
    "trading_partner": EntitySpec(
        control_plane_model=control_plane.TradingPartner,
        data_plane_model=data_plane.TradingPartner,
        mapper=map_trading_partner,
        include_shared=False,
        soft_deletable=True,
        dependencies=(),
    ),
    "webhook": EntitySpec(
        control_plane_model=Webhook,
        data_plane_model=data_plane.Webhook,
        mapper=map_webhook,
        include_shared=False,
        soft_deletable=True,
        dependencies=(),
    ),
    "edi_envelope": EntitySpec(
        control_plane_model=control_plane.EdiEnvelope,
        data_plane_model=data_plane.EdiEnvelope,
        mapper=map_edi_envelope,
        include_shared=False,
        soft_deletable=True,
        dependencies=(
            EntityDependency(
                fk_name="trading_partner_id",
                fk_getter=lambda envelope: envelope.trading_partner_id,
                target_key="trading_partner",
            ),
        ),
    ),
    # ---- Layer 1: Protocol Connections ----
    "as2_connection": EntitySpec(
        control_plane_model=control_plane.As2Connection,
        data_plane_model=data_plane.As2Connection,
        mapper=map_as2_connection,
        include_shared=False,
        soft_deletable=True,
        dependencies=(
            EntityDependency(
                fk_name="local_profile_id",
                fk_getter=lambda conn: conn.local_profile_id,
                target_key="local_as2_profile",
            ),
            EntityDependency(
                fk_name="trading_partner_id",
                fk_getter=lambda conn: conn.trading_partner_id,
                target_key="trading_partner",
            ),
        ),
    ),
    "sftp_connection": EntitySpec(
        control_plane_model=control_plane.SftpConnection,
        data_plane_model=data_plane.SftpConnection,
        mapper=map_sftp_connection,
        include_shared=False,
        soft_deletable=True,
        dependencies=(
            EntityDependency(
                fk_name="trading_partner_id",
                fk_getter=lambda conn: conn.trading_partner_id,
                target_key="trading_partner",
            ),
        ),
    ),
    # ---- Layer 1b: Partner Accounts (depend on trading_partner) ----
    "partner_account": EntitySpec(
        control_plane_model=control_plane.PartnerAccount,
        data_plane_model=data_plane.PartnerAccount,
        mapper=map_partner_account,
        include_shared=False,
        soft_deletable=True,
        dependencies=(
            EntityDependency(
                fk_name="trading_partner_id",
                fk_getter=lambda account: account.trading_partner_id,
                target_key="trading_partner",
            ),
        ),
    ),
    # ---- Layer 2: Routes ----
    "inbound_route": EntitySpec(
        control_plane_model=control_plane.InboundRoute,
        data_plane_model=data_plane.InboundRoute,
        mapper=map_inbound_route,
        include_shared=False,
        soft_deletable=True,
        dependencies=(
            EntityDependency(
                fk_name="trading_partner_id",
                fk_getter=lambda route: route.trading_partner_id,
                target_key="trading_partner",
            ),
            EntityDependency(
                fk_name="partner_account_id",
                fk_getter=lambda route: route.partner_account_id,
                target_key="partner_account",
            ),
            EntityDependency(
                fk_name="as2_connection_id",
                fk_getter=lambda route: route.as2_connection_id,
                target_key="as2_connection",
            ),
            EntityDependency(
                fk_name="sftp_connection_id",
                fk_getter=lambda route: route.sftp_connection_id,
                target_key="sftp_connection",
            ),
            EntityDependency(
                fk_name="webhook_id",
                fk_getter=lambda route: route.webhook_id,
                target_key="webhook",
            ),
        ),
    ),
    "outbound_route": EntitySpec(
        control_plane_model=control_plane.OutboundRoute,
        data_plane_model=data_plane.OutboundRoute,
        mapper=map_outbound_route,
        include_shared=False,
        soft_deletable=True,
        dependencies=(
            EntityDependency(
                fk_name="trading_partner_id",
                fk_getter=lambda route: route.trading_partner_id,
                target_key="trading_partner",
            ),
            EntityDependency(
                fk_name="partner_account_id",
                fk_getter=lambda route: route.partner_account_id,
                target_key="partner_account",
            ),
            EntityDependency(
                fk_name="as2_connection_id",
                fk_getter=lambda route: route.as2_connection_id,
                target_key="as2_connection",
            ),
            EntityDependency(
                fk_name="sftp_connection_id",
                fk_getter=lambda route: route.sftp_connection_id,
                target_key="sftp_connection",
            ),
            EntityDependency(
                fk_name="edi_envelope_id",
                fk_getter=lambda route: route.edi_envelope_id,
                target_key="edi_envelope",
            ),
        ),
    ),
}

validate_replication_graph(REPLICATION_GRAPH)
