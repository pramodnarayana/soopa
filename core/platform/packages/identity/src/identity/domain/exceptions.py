"""Pure domain error codes and value objects for the Identity bounded context."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict


class IdentityErrorCode(StrEnum):
    """Canonical error codes for Identity domain invariant violations."""

    VALIDATION_FAILED = "VALIDATION_FAILED"
    INVALID_TOKEN_NAME = "INVALID_TOKEN_NAME"  # noqa: S105 - Domain error code enum constant, not a secret credential
    INVALID_TOKEN_EXPIRATION = "INVALID_TOKEN_EXPIRATION"  # noqa: S105 - Domain error code enum constant, not a secret credential
    INVALID_TOKEN_SCOPES = "INVALID_TOKEN_SCOPES"  # noqa: S105 - Domain error code enum constant, not a secret credential
    TOKEN_SCOPE_FORBIDDEN = "TOKEN_SCOPE_FORBIDDEN"  # noqa: S105 - Domain error code enum constant, not a secret credential
    TOKEN_NOT_FOUND = "TOKEN_NOT_FOUND"  # noqa: S105 - Domain error code enum constant, not a secret credential
    TOKEN_ALREADY_REVOKED = "TOKEN_ALREADY_REVOKED"  # noqa: S105 - Domain error code enum constant, not a secret credential
    TOKEN_INACTIVE = "TOKEN_INACTIVE"  # noqa: S105 - Domain error code enum constant, not a secret credential
    TOKEN_EXPIRED = "TOKEN_EXPIRED"  # noqa: S105 - Domain error code enum constant, not a secret credential
    IDP_MAPPING_CONFLICT = "IDP_MAPPING_CONFLICT"
    INVALID_USER_STATUS_ACTION = "INVALID_USER_STATUS_ACTION"
    USER_ALREADY_DELETED = "USER_ALREADY_DELETED"
    INVALID_HIERARCHY_LABEL = "INVALID_HIERARCHY_LABEL"
    HIERARCHY_CYCLE_DETECTED = "HIERARCHY_CYCLE_DETECTED"
    UNTRUSTED_ISSUER = "UNTRUSTED_ISSUER"
    INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - Domain error code enum constant, not a secret credential
    MISSING_TOKEN = "MISSING_TOKEN"  # noqa: S105 - Domain error code enum constant, not a secret credential
    TOKEN_REVOKED = "TOKEN_REVOKED"  # noqa: S105 - Domain error code enum constant, not a secret credential
    USER_INACTIVE = "USER_INACTIVE"
    TENANT_NOT_PROVISIONED = "TENANT_NOT_PROVISIONED"
    APIKEY_INVALID_PREFIX = "APIKEY_INVALID_PREFIX"
    APIKEY_INVALID_FORMAT = "APIKEY_INVALID_FORMAT"
    APIKEY_INVALID_OR_REVOKED = "APIKEY_INVALID_OR_REVOKED"
    SSO_REQUIRED = "SSO_REQUIRED"
    ACCOUNT_LINK_CONFIRMATION_REQUIRED = "ACCOUNT_LINK_CONFIRMATION_REQUIRED"
    IDENTITY_NOT_LINKED = "IDENTITY_NOT_LINKED"
    NO_TENANT_ACCESS = "NO_TENANT_ACCESS"
    TENANT_NOT_FOUND = "TENANT_NOT_FOUND"
    IDP_ADMIN_ERROR = "IDP_ADMIN_ERROR"


@dataclass(frozen=True, kw_only=True)
class IdentityError:
    """Pure domain error value object for Identity aggregate transitions."""

    code: IdentityErrorCode
    message: str
    details: JsonDict = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class TokenNotFoundError(IdentityError):
    """Returned when a requested API token does not exist for the tenant."""

    token_id: str = ""
    code: IdentityErrorCode = IdentityErrorCode.TOKEN_NOT_FOUND

    @classmethod
    def for_id(cls, token_id: str) -> TokenNotFoundError:
        return cls(
            token_id=token_id,
            message="Token not found",
            details={"token_id": token_id},
        )


class AuthorizationError(Exception):
    """Raised by imperative permission guards when a required permission is absent."""


__all__ = [
    "AuthorizationError",
    "IdentityError",
    "IdentityErrorCode",
    "Result",
    "TokenNotFoundError",
]
