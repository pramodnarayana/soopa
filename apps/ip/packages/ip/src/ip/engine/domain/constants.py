"""
IP Domain Constants
===================

Non-enumeration constants, defaults, and sentinels for the Integration Platform bounded context.
All StrEnum definitions live in their respective subdomain packages (e.g., ``ip.engine.domain.<subdomain>.enums``).
"""

import re
from typing import Final

from ip.engine.domain.enums import IpIdPrefix

__all__ = [
    "BUILT_IN_MAPPED_DELIVERY_HANDLER_ID",
    "CONNECTOR_ICON_BASE_PATH",
    "DEFAULT_IDEMPOTENCY_HEADER",
    "DEFAULT_INLINE_THRESHOLD_BYTES",
    "DEFAULT_MAX_CAUSATION_DEPTH",
    "DEFAULT_MAX_DELIVERY_ATTEMPTS",
    "DEFAULT_SFTP_STREAM_NAME",
    "DEFAULT_TOKEN_REFRESH_BUFFER_SECONDS",
    "DEFAULT_WEBHOOK_STREAM",
    "IP_MAPPING_SPEC_ID_PAYLOAD_KEY",
    "MAX_OUTBOUND_HTTP_METHOD_LENGTH",
    "MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH",
    "MAX_OUTBOUND_STREAM_NAME_LENGTH",
    "MAX_OUTBOUND_TARGET_URL_LENGTH",
    "MAX_RETRY_AFTER_SECONDS",
    "REDACTED_SECRET_VALUE",
    "RESERVED_RAW_BYTES_KEY",
    "RETURN_LEG_STREAM_SUFFIX",
    "SAFE_CONNECTOR_ICON_URL_PATTERN",
    "SENSITIVE_HTTP_HEADERS",
    "SENSITIVE_QUERY_PARAMS",
    "WRAPPED_SCALAR_KEY",
    "IpIdPrefix",
    "build_connector_icon_url",
    "is_safe_connector_icon_url",
    "sanitize_connector_icon_url",
]

# ── Connector Catalog Asset Constants ─────────────────────────────────────────
CONNECTOR_ICON_BASE_PATH: Final[str] = "/assets/connectors"
SAFE_CONNECTOR_ICON_URL_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^/(?!/)[a-zA-Z0-9._/-]+\.(?:svg|png|webp)$"
)


def build_connector_icon_url(app_id: str) -> str:
    """Builds the self-hosted SVG asset path for a built-in connector."""
    return f"{CONNECTOR_ICON_BASE_PATH}/{app_id}.svg"


def is_safe_connector_icon_url(raw_url: str) -> bool:
    """Validates that a connector icon URL is a safe root-relative same-origin image path."""
    cleaned = raw_url.strip()
    if not cleaned or not SAFE_CONNECTOR_ICON_URL_PATTERN.match(cleaned):
        return False
    return ".." not in cleaned.split("/")


def sanitize_connector_icon_url(raw_url: str | None) -> str | None:
    """Returns a trimmed safe root-relative icon URL, or None if missing or unsafe."""
    if raw_url is None:
        return None
    cleaned = raw_url.strip()
    return cleaned if is_safe_connector_icon_url(cleaned) else None


# ── Layer 4 Stitch & Declarative Mapping Constants ────────────────────────────
BUILT_IN_MAPPED_DELIVERY_HANDLER_ID: Final[str] = "ip.deliver_mapped_record"
IP_MAPPING_SPEC_ID_PAYLOAD_KEY: Final[str] = "_ip_mapping_spec_id"

# ── Layer 1 Inbound Webhook Constants ─────────────────────────────────────────
DEFAULT_WEBHOOK_STREAM: Final[str] = "events"

# ── Storage & Payload Inlining Constants ─────────────────────────────────────
# Payloads below this threshold are inlined into PostgreSQL JSONB; larger payloads offload to S3.
DEFAULT_INLINE_THRESHOLD_BYTES: Final[int] = 64 * 1024  # 64 KB
RESERVED_RAW_BYTES_KEY: Final[str] = "__raw_payload_b64__"
WRAPPED_SCALAR_KEY: Final[str] = "__wrapped_scalar__"

# ── Layer 5 Outbound Security, Idempotency & Token Refresh Constants ─────────
DEFAULT_IDEMPOTENCY_HEADER: Final[str] = "Idempotency-Key"
DEFAULT_SFTP_STREAM_NAME: Final[str] = "files"
DEFAULT_TOKEN_REFRESH_BUFFER_SECONDS: Final[int] = 900  # 15 minutes proactive refresh window
MAX_RETRY_AFTER_SECONDS: Final[int] = 3600  # Cap Retry-After delay to 1 hour
MAX_OUTBOUND_HTTP_METHOD_LENGTH: Final[int] = 16
MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH: Final[int] = 255
MAX_OUTBOUND_STREAM_NAME_LENGTH: Final[int] = 128
MAX_OUTBOUND_TARGET_URL_LENGTH: Final[int] = 1024
DEFAULT_MAX_DELIVERY_ATTEMPTS: Final[int] = 5  # Quarantine outbound record after 5 attempts
DEFAULT_MAX_CAUSATION_DEPTH: Final[int] = 3  # Echo-loop suppression guard for return-leg callbacks
RETURN_LEG_STREAM_SUFFIX: Final[str] = "__return_leg"
REDACTED_SECRET_VALUE: Final[str] = "***REDACTED***"  # noqa: S105 - Redaction mask sentinel, not a secret credential
SENSITIVE_HTTP_HEADERS: Final[frozenset[str]] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "cookie",
        "set-cookie",
        "x-auth-token",
    }
)
SENSITIVE_QUERY_PARAMS: Final[frozenset[str]] = frozenset(
    {
        "api_key",
        "apikey",
        "token",
        "access_token",
        "secret",
        "password",
        "passwd",
        "sig",
        "signature",
        "key",
        "auth",
    }
)
