from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import ClassVar

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonValue
from seedwork.utils import generate_id

from identity.domain.authorization import M2M_ALLOWED_CAPABILITIES, M2M_DEFAULT_CAPABILITIES
from identity.domain.constants import IdentityIdPrefix
from identity.domain.events import (
    ApiTokenActivatedEvent,
    ApiTokenCreatedEvent,
    ApiTokenRevokedEvent,
    ApiTokenScopesUpdatedEvent,
)
from identity.domain.exceptions import IdentityError, IdentityErrorCode


def _normalize_utc(value: datetime) -> datetime:
    """Normalize naive timestamps as UTC while preserving timezone-aware instants."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def validate_token_scopes(
    raw_scopes: Sequence[str] | None,
) -> Result[tuple[str, ...], IdentityError]:
    """Validate and canonicalize M2M API token scopes against machine-eligible capabilities."""
    if raw_scopes is None:
        return Result.ok(M2M_DEFAULT_CAPABILITIES)

    normalized: list[str] = []
    seen: set[str] = set()
    invalid: list[str] = []
    for raw in raw_scopes:
        scope = raw.strip()
        if not scope:
            continue
        if scope not in M2M_ALLOWED_CAPABILITIES:
            invalid.append(scope)
            continue
        if scope not in seen:
            seen.add(scope)
            normalized.append(scope)

    if invalid:
        invalid_sorted = sorted(set(invalid))
        invalid_details: list[JsonValue] = list(invalid_sorted)
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.INVALID_TOKEN_SCOPES,
                message=(
                    f"Unsupported or disallowed machine API token scopes: {', '.join(invalid_sorted)}."
                ),
                details={"invalid_scopes": invalid_details},
            )
        )

    if not normalized:
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.INVALID_TOKEN_SCOPES,
                message="At least one valid scope is required for an API token.",
            )
        )

    return Result.ok(tuple(sorted(normalized)))


@dataclass(kw_only=True, eq=False)
class ApiToken(AggregateRoot):
    """Aggregate root representing a tenant-scoped M2M API token with explicit capability scopes."""

    ID_PREFIX: ClassVar[str] = IdentityIdPrefix.TOKEN.value

    id: str
    tenant_id: str
    name: str
    client_id: str
    secret_hash: str
    scopes: tuple[str, ...] = field(default_factory=lambda: M2M_DEFAULT_CAPABILITIES)
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    active: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        name: str,
        client_id: str,
        secret_hash: str,
        scopes: Sequence[str] | None = None,
        expires_at: datetime | None = None,
        token_id: str | None = None,
        now: datetime | None = None,
    ) -> Result[ApiToken, IdentityError]:
        cleaned_name = name.strip()
        if not cleaned_name:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.INVALID_TOKEN_NAME,
                    message="API token name cannot be empty.",
                )
            )
        scopes_res = validate_token_scopes(scopes)
        if scopes_res.is_err:
            return Result.fail(scopes_res.unwrap_err())

        effective_now = _normalize_utc(now) if now is not None else datetime.now(UTC)
        if expires_at is not None and _normalize_utc(expires_at) <= effective_now:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.INVALID_TOKEN_EXPIRATION,
                    message="API token expiration timestamp must be in the future.",
                    details={"expires_at": expires_at.isoformat()},
                )
            )
        token = cls(
            id=token_id or generate_id(cls.ID_PREFIX),
            tenant_id=tenant_id,
            name=cleaned_name,
            client_id=client_id,
            secret_hash=secret_hash,
            scopes=scopes_res.unwrap(),
            last_used_at=None,
            expires_at=expires_at,
            active=True,
            created_at=effective_now,
            updated_at=effective_now,
        )
        token.add_domain_event(
            ApiTokenCreatedEvent(
                token_id=token.id,
                tenant_id=token.tenant_id,
                client_id=token.client_id,
                name=token.name,
                scopes=token.scopes,
            )
        )
        return Result.ok(token)

    def rename(self, new_name: str) -> Result[ApiToken, IdentityError]:
        cleaned_name = new_name.strip()
        if not cleaned_name:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.INVALID_TOKEN_NAME,
                    message="API token name cannot be empty.",
                )
            )
        if self.name != cleaned_name:
            self.name = cleaned_name
            self.updated_at = datetime.now(UTC)
        return Result.ok(self)

    def update_scopes(self, new_scopes: Sequence[str]) -> Result[ApiToken, IdentityError]:
        scopes_res = validate_token_scopes(new_scopes)
        if scopes_res.is_err:
            return Result.fail(scopes_res.unwrap_err())
        canonical_scopes = scopes_res.unwrap()
        if self.scopes != canonical_scopes:
            previous_scopes = self.scopes
            self.scopes = canonical_scopes
            self.updated_at = datetime.now(UTC)
            self.add_domain_event(
                ApiTokenScopesUpdatedEvent(
                    token_id=self.id,
                    tenant_id=self.tenant_id,
                    client_id=self.client_id,
                    previous_scopes=previous_scopes,
                    scopes=canonical_scopes,
                )
            )
        return Result.ok(self)

    def revoke(self) -> Result[ApiToken, IdentityError]:
        if not self.active:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.TOKEN_ALREADY_REVOKED,
                    message=f"API token '{self.id}' is already revoked.",
                )
            )
        self.active = False
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ApiTokenRevokedEvent(
                token_id=self.id,
                tenant_id=self.tenant_id,
                client_id=self.client_id,
            )
        )
        return Result.ok(self)

    def activate(self) -> Result[ApiToken, IdentityError]:
        if not self.active:
            self.active = True
            self.updated_at = datetime.now(UTC)
            self.add_domain_event(
                ApiTokenActivatedEvent(
                    token_id=self.id,
                    tenant_id=self.tenant_id,
                    client_id=self.client_id,
                )
            )
        return Result.ok(self)

    def is_expired(self, *, at: datetime | None = None) -> bool:
        """Return True when the token has an expiration timestamp at or before `at`."""
        if self.expires_at is None:
            return False
        reference_time = _normalize_utc(at) if at is not None else datetime.now(UTC)
        return reference_time >= _normalize_utc(self.expires_at)

    def record_usage(
        self,
        *,
        used_at: datetime | None = None,
    ) -> Result[ApiToken, IdentityError]:
        if not self.active:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.TOKEN_INACTIVE,
                    message=f"API token '{self.id}' is inactive.",
                )
            )
        effective_used_at = used_at or datetime.now(UTC)
        if self.is_expired(at=effective_used_at):
            assert self.expires_at is not None
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.TOKEN_EXPIRED,
                    message=f"API token '{self.id}' expired at {self.expires_at.isoformat()}.",
                )
            )
        self.last_used_at = effective_used_at
        self.updated_at = effective_used_at
        return Result.ok(self)
