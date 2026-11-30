"""EDI Domain Enumerations."""

from enum import StrEnum

EDI_CONFIG_APP_ID = "edi"


class EdiEventType(StrEnum):
    """Event types for EDI provisioning and lifecycle events across all subdomains."""

    # Local AS2 Profile (Tenant Hosted Station)
    edi_local_as2_profile_created = "edi.local_as2_profile.created"
    edi_local_as2_profile_updated = "edi.local_as2_profile.updated"
    edi_local_as2_profile_deleted = "edi.local_as2_profile.deleted"

    # Generic Protocol-Agnostic Trading Partner
    edi_trading_partner_created = "edi.trading_partner.created"
    edi_trading_partner_updated = "edi.trading_partner.updated"
    edi_trading_partner_deleted = "edi.trading_partner.deleted"

    # AS2 Connection (Bilateral AS2 Channel)
    edi_as2_connection_created = "edi.as2_connection.created"
    edi_as2_connection_updated = "edi.as2_connection.updated"
    edi_as2_connection_deleted = "edi.as2_connection.deleted"

    # SFTP Connection (SFTP Transport Channel)
    edi_sftp_connection_created = "edi.sftp_connection.created"
    edi_sftp_connection_updated = "edi.sftp_connection.updated"
    edi_sftp_connection_deleted = "edi.sftp_connection.deleted"

    # Inbound Route
    edi_inbound_route_created = "edi.inbound_route.created"
    edi_inbound_route_updated = "edi.inbound_route.updated"
    edi_inbound_route_deleted = "edi.inbound_route.deleted"

    # Outbound Route
    edi_outbound_route_created = "edi.outbound_route.created"
    edi_outbound_route_updated = "edi.outbound_route.updated"
    edi_outbound_route_deleted = "edi.outbound_route.deleted"

    # EDI Envelope (X12 / EDIFACT)
    edi_envelope_created = "edi.envelope.created"
    edi_envelope_updated = "edi.envelope.updated"
    edi_envelope_deleted = "edi.envelope.deleted"

    # Partner Account (Business Account under a Trading Partner)
    edi_partner_account_created = "edi.partner_account.created"
    edi_partner_account_updated = "edi.partner_account.updated"
    edi_partner_account_deleted = "edi.partner_account.deleted"


class EdiJobName(StrEnum):
    """Canonical event type names for EDI scheduled jobs."""

    EDI_CONTROL_PLANE_OUTBOX_SWEEPER = "EDI_CONTROL_PLANE_OUTBOX_SWEEPER"
    EDI_DATA_PLANE_OUTBOX_SWEEPER = "EDI_DATA_PLANE_OUTBOX_SWEEPER"
    EDI_CONTROL_PLANE_OUTBOX_CLEANUP = "EDI_CONTROL_PLANE_OUTBOX_CLEANUP"
    EDI_DATA_PLANE_OUTBOX_CLEANUP = "EDI_DATA_PLANE_OUTBOX_CLEANUP"
    EDI_DATA_RETENTION_CLEANUP = "EDI_DATA_RETENTION_CLEANUP"


class EdiOutboxSource(StrEnum):
    """Source tag for EDI outbox events."""

    EDI_DATA_PLANE = "edi_data_plane"
    EDI_CONTROL_PLANE = "edi_control_plane"


class EdiTraceEventType(StrEnum):
    """Canonical event types for EDI immutable audit ledger trace events."""

    RECEIVED = "RECEIVED"
    TRANSFORMATION_SUCCESSFUL = "TRANSFORMATION_SUCCESSFUL"
    TRANSFORMATION_FAILED = "TRANSFORMATION_FAILED"
    DELIVERY_SUCCESSFUL = "DELIVERY_SUCCESSFUL"
    DELIVERY_ATTEMPT_FAILED = "DELIVERY_ATTEMPT_FAILED"
    DELIVERY_FAILED = "DELIVERY_FAILED"
    REPLAY_TRIGGERED = "REPLAY_TRIGGERED"
    REPLAY_TRANSFORM = "REPLAY_TRANSFORM"
    REPLAY_DELIVER = "REPLAY_DELIVER"
    MODIFY_AND_REPLAY_TRANSFORM = "MODIFY_AND_REPLAY_TRANSFORM"
    MODIFY_AND_REPLAY_DELIVER = "MODIFY_AND_REPLAY_DELIVER"
    CREATED_FROM_MODIFICATION = "CREATED_FROM_MODIFICATION"
    MODIFIED_AND_REPLAYED = "MODIFIED_AND_REPLAYED"


__all__ = [
    "EDI_CONFIG_APP_ID",
    "EdiEventType",
    "EdiJobName",
    "EdiOutboxSource",
    "EdiTraceEventType",
]
