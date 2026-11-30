from __future__ import annotations

import hashlib
import hmac
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from identity.domain.authorization import M2M_ALLOWED_CAPABILITIES
from identity.domain.exceptions import IdentityError, IdentityErrorCode
from identity.domain.identity_context import M2M_API_KEY_PREFIX, IdentityContext
from identity.ports.outbound.api_token_repository_port import ApiTokenRepositoryPort
from seedwork.domain.exceptions import Result

_DUMMY_SHA256_HEX = "0" * 64
_M2M_ROLE = "m2m_api_client"
LAST_USED_TOUCH_INTERVAL = timedelta(minutes=5)


def _normalize_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def authenticate_api_key(
    token: str,
    token_repo: ApiTokenRepositoryPort,
    *,
    now: datetime | None = None,
) -> Result[IdentityContext, IdentityError]:
    """
    Validates an M2M API token against authoritative shared repository state
    and returns a first-class Result containing a Machine IdentityContext or
    a structured IdentityError.

    Always verifies active status, expiration, and constant-time secret digest
    directly against shared storage so token revocation and deletion take effect
    immediately across all API replicas and worker processes.
    Records throttled `last_used_at` timestamps for audit visibility without
    hot-path write amplification.
    """
    if not token.startswith(M2M_API_KEY_PREFIX):
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.APIKEY_INVALID_PREFIX,
                message="API key is missing the required prefix.",
            )
        )

    stripped_token = token.removeprefix(M2M_API_KEY_PREFIX)
    parts = stripped_token.rsplit(".", 1)
    if len(parts) != 2:
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.APIKEY_INVALID_FORMAT,
                message="API key format is invalid.",
            )
        )

    client_id, client_secret = parts[0], parts[1]
    secret_hash = hashlib.sha256(client_secret.encode("utf-8")).hexdigest()
    reference_now = _normalize_utc(now)

    token_record = await token_repo.get_by_client_id(client_id, now=reference_now)
    candidate_hash = token_record.secret_hash if token_record is not None else _DUMMY_SHA256_HEX
    digest_matches = hmac.compare_digest(candidate_hash, secret_hash)
    is_valid_token = (
        token_record is not None
        and token_record.active
        and not token_record.is_expired(at=reference_now)
        and digest_matches
    )
    if not is_valid_token:
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.APIKEY_INVALID_OR_REVOKED,
                message="API key is invalid, expired, or revoked.",
                details={"client_id": client_id},
            )
        )

    assert token_record is not None
    should_record_usage = (
        token_record.last_used_at is None
        or (reference_now - _normalize_utc(token_record.last_used_at)) >= LAST_USED_TOUCH_INTERVAL
    )
    if should_record_usage:
        await token_repo.record_last_used(
            token_record.id,
            used_at=reference_now,
            min_interval=LAST_USED_TOUCH_INTERVAL,
        )

    return Result.ok(
        _build_machine_identity(client_id, token_record.tenant_id, token_record.scopes)
    )


def _build_machine_identity(
    client_id: str,
    tenant_id: str,
    scopes: Sequence[str] = (),
) -> IdentityContext:
    # Defense-in-depth: intersect stored scopes with machine-eligible capability allowlist
    effective_scopes = tuple(sorted(set(scopes) & M2M_ALLOWED_CAPABILITIES))
    return IdentityContext(
        subject=f"machine_{client_id}",
        tenant_id=tenant_id,
        organization_id=None,
        authorized_tenants={tenant_id},
        roles=(_M2M_ROLE,),
        permissions=(),
        capabilities=set(effective_scopes),
        claims={
            "client_id": client_id,
            "is_m2m": True,
            "scopes": list(effective_scopes),
        },
    )
