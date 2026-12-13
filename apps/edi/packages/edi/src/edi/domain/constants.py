"""EDI Domain Constants and Identifier Prefixes."""

from enum import StrEnum


class EdiConstants(StrEnum):
    EDI_APP_SLUG = "edi"


CANONICAL_SCHEMA_VERSION = "1.0"


class EdiIdPrefix(StrEnum):
    """Domain-specific ID prefixes for EDI aggregates and entities."""

    TENANT = "iam_ten"
    EDI_CP_OUTBOX = "edi_cp_ob"
    EDI_DP_OUTBOX = "edi_dp_ob"
    EDI_AS2_SERVER = "edi_as2"
    EDI_LOCAL_AS2_PROFILE = "lap"
    EDI_TRADING_PARTNER = "tp"
    EDI_PARTNER_ACCOUNT = "edi_acct"
    EDI_AS2_CONNECTION = "as2c"
    EDI_SFTP_CONNECTION = "sftpc"
    EDI_WEBHOOK = "edi_dp_wh"
    EDI_INBOUND_ROUTE = "edi_inb_rt"
    EDI_ENVELOPE = "edi_env"
    EDI_OUTBOUND_ROUTE = "edi_outb_rt"
    EDI_MESSAGE = "edi_msg"
    EDI_JSON = "edi_json"
    BUSINESS_JSON = "edi_biz_json"
    EDI_API_GATEWAY = "edi_api_gw"
    EDI_TRACE_EVENT = "edi_trace_evt"
    EDI_ACK = "edi_ack"


__all__ = [
    "CANONICAL_SCHEMA_VERSION",
    "EdiConstants",
    "EdiIdPrefix",
]
