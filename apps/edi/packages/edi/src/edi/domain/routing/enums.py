"""Routing Domain Enumerations."""

from enum import StrEnum

from edi.domain.enums import FunctionalAckMode


class EdiDirection(StrEnum):
    """The direction of an EDI message."""

    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


Direction = EdiDirection


class ConnectionType(StrEnum):
    """Logical connection type for domain routing and provisioning records."""

    AS2 = "AS2"
    SFTP = "SFTP"
    WEBHOOK = "WEBHOOK"
    API = "API"
    UNKNOWN = "UNKNOWN"


EdiConnectionType = ConnectionType


class ProcessingMode(StrEnum):
    """How an inbound route should handle EDI payload transformation."""

    TRANSFORM = "TRANSFORM"
    PASSTHROUGH = "PASSTHROUGH"


class RouteStatus(StrEnum):
    """Lifecycle status of a route."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class OutboundRouteType(StrEnum):
    """Destination type for outbound routes."""

    AS2 = "AS2"
    SFTP = "SFTP"
    WEBHOOK = "WEBHOOK"


class WebhookPayloadFormat(StrEnum):
    """Outbound webhook/ERP payload format configured per InboundRoute."""

    EDI_JSON = "EDI_JSON"
    BUSINESS_JSON = "BUSINESS_JSON"


class EdiEnvelopeStandard(StrEnum):
    """Supported EDI interchange envelope standards."""

    X12 = "X12"
    EDIFACT = "EDIFACT"


class EdiUsageIndicator(StrEnum):
    """Interchange usage indicator (Production vs Test)."""

    PRODUCTION = "P"
    TEST = "T"


class ContentMatchRuleType(StrEnum):
    """Discriminator for declarative InboundRoute content match rules."""

    SEGMENT_QUALIFIER = "SEGMENT_QUALIFIER"
    JSONPATH = "JSONPATH"


class X12SegmentTerminator(StrEnum):
    """Supported wire segment terminators for ANSI X12 interchanges."""

    TILDE = "~"
    NEWLINE = "\n"
    TILDE_NEWLINE = "~\n"
    TILDE_CRLF = "~\r\n"


class EdifactSegmentTerminator(StrEnum):
    """Supported wire segment terminators for EDIFACT interchanges."""

    APOSTROPHE = "'"
    APOSTROPHE_NEWLINE = "'\n"
    APOSTROPHE_CRLF = "'\r\n"


class WebhookEventType(StrEnum):
    """Domain events for webhook configuration lifecycle."""

    webhook_created = "webhook.created"
    webhook_updated = "webhook.updated"
    webhook_deleted = "webhook.deleted"


__all__ = [
    "ConnectionType",
    "ContentMatchRuleType",
    "Direction",
    "EdiConnectionType",
    "EdiDirection",
    "EdiEnvelopeStandard",
    "EdiUsageIndicator",
    "EdifactSegmentTerminator",
    "FunctionalAckMode",
    "OutboundRouteType",
    "ProcessingMode",
    "RouteStatus",
    "WebhookEventType",
    "WebhookPayloadFormat",
    "X12SegmentTerminator",
]
