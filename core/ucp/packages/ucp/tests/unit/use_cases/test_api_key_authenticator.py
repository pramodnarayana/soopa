import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from database.provider import DatabaseProvider
from identity.adapters.outbound.database.api_token_repository import SqlAlchemyApiTokenRepository
from identity.domain.api_token import ApiToken
from identity.domain.authorization import M2M_DEFAULT_CAPABILITIES, Capability
from identity.domain.exceptions import IdentityErrorCode
from identity.domain.identity_context import M2M_API_KEY_PREFIX
from seedwork.utils import generate_id
from sqlalchemy import text

from ucp.application.use_cases import api_key_authenticator
from ucp.application.use_cases.api_key_authenticator import authenticate_api_key
from ucp.application.use_cases.api_tokens.delete_api_token_use_case import DeleteApiTokenUseCase
from ucp.application.use_cases.api_tokens.update_api_token_use_case import (
    UpdateApiTokenCommand,
    UpdateApiTokenUseCase,
)
from ucp.domain.constants import UcpIdPrefix as DomainIdPrefix
from ucp.testing.fakes import DummyApiTokenRepository, FakeUcpUnitOfWork


class SharedTestApiTokenRepository(DummyApiTokenRepository):
    """In-memory repository representing authoritative shared database state."""

    def __init__(self) -> None:
        super().__init__()
        self.tokens_by_client_id: dict[str, ApiToken] = {}
        self.record_last_used_calls: int = 0

    async def get_by_client_id(
        self, client_id: str, now: datetime | None = None
    ) -> ApiToken | None:
        token = self.tokens_by_client_id.get(client_id)
        if token is None or not token.active or token.is_expired(at=now):
            return None
        return token

    async def record_last_used(
        self,
        token_id: str,
        *,
        used_at: datetime,
        min_interval: timedelta = timedelta(minutes=5),
    ) -> bool:
        self.record_last_used_calls += 1
        token = next((t for t in self.tokens_by_client_id.values() if t.id == token_id), None)
        if token is None:
            return False
        effective_used_at = (
            used_at.replace(tzinfo=UTC) if used_at.tzinfo is None else used_at.astimezone(UTC)
        )
        if (
            token.last_used_at is not None
            and (effective_used_at - token.last_used_at) < min_interval
        ):
            return False
        token.last_used_at = effective_used_at
        return True


@pytest.fixture
def fake_token_repo() -> SharedTestApiTokenRepository:
    return SharedTestApiTokenRepository()


def test_authenticator_has_zero_process_local_mutable_cache() -> None:
    assert not hasattr(api_key_authenticator, "_token_cache")
    assert not hasattr(api_key_authenticator, "invalidate_api_key_cache")


@pytest.mark.asyncio
async def test_authenticate_api_key_success_and_shared_state_revocation(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    client_id = "test_client_id"
    raw_secret = secrets.token_hex(16)
    token = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    token_id = generate_id(DomainIdPrefix.TOKEN)
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    fake_token_repo.tokens_by_client_id[client_id] = ApiToken(
        id=token_id,
        tenant_id=tenant_id,
        client_id=client_id,
        secret_hash=secret_hash,
        name="Non-Expiring Shared Token",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
        last_used_at=None,
        expires_at=None,
        active=True,
    )

    auth_res = await authenticate_api_key(token, fake_token_repo)
    assert auth_res.is_ok
    identity = auth_res.unwrap()
    assert identity.subject == f"machine_{client_id}"
    assert identity.tenant_id == tenant_id
    assert tenant_id in identity.authorized_tenants
    assert "m2m_api_client" in identity.roles
    assert identity.claims["is_m2m"] is True

    # Simulate revocation on another API replica mutating shared DB state directly
    fake_token_repo.tokens_by_client_id[client_id].revoke()

    revoked_res = await authenticate_api_key(token, fake_token_repo)
    assert revoked_res.is_err
    assert revoked_res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED


@pytest.mark.asyncio
async def test_authenticate_api_key_invalid_prefix(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    res = await authenticate_api_key("wrong_prefix.client.secret", fake_token_repo)

    assert res.is_err
    assert res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_PREFIX


@pytest.mark.asyncio
async def test_authenticate_api_key_invalid_format(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    res = await authenticate_api_key(f"{M2M_API_KEY_PREFIX}invalid_format_no_dot", fake_token_repo)

    assert res.is_err
    assert res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_FORMAT


@pytest.mark.asyncio
async def test_authenticate_api_key_not_found(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    token = f"{M2M_API_KEY_PREFIX}unknown_client.secret"
    res = await authenticate_api_key(token, fake_token_repo)

    assert res.is_err
    assert res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED


@pytest.mark.asyncio
async def test_authenticate_api_key_wrong_secret(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    client_id = "test_client_id"
    token = f"{M2M_API_KEY_PREFIX}{client_id}.wrong_secret"
    token_id = generate_id(DomainIdPrefix.TOKEN)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    secret_hash = hashlib.sha256(b"correct_secret").hexdigest()

    fake_token_repo.tokens_by_client_id[client_id] = ApiToken(
        id=token_id,
        tenant_id=tenant_id,
        client_id=client_id,
        secret_hash=secret_hash,
        name="Test Token",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
        last_used_at=None,
        expires_at=None,
        active=True,
    )

    res = await authenticate_api_key(token, fake_token_repo)

    assert res.is_err
    assert res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED


@pytest.mark.asyncio
async def test_authenticate_api_key_rejects_expired_token_even_if_repo_returns_row() -> None:
    class UnfilteredTokenRepo(DummyApiTokenRepository):
        def __init__(self, record: ApiToken) -> None:
            super().__init__()
            self.record = record
            self.tokens.append(record)

        async def get_by_client_id(
            self, client_id: str, now: datetime | None = None
        ) -> ApiToken | None:
            _ = now
            return self.record if client_id == self.record.client_id else None

    now = datetime.now(UTC)
    client_id = "expired_db_client"
    raw_secret = secrets.token_hex(16)
    token = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    token_id = generate_id(DomainIdPrefix.TOKEN)
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    expires_at = now + timedelta(minutes=5)

    repo = UnfilteredTokenRepo(
        ApiToken(
            id=token_id,
            tenant_id=tenant_id,
            client_id=client_id,
            secret_hash=secret_hash,
            name="Short-Lived Token",
            created_at=now,
            updated_at=now,
            last_used_at=None,
            expires_at=expires_at,
            active=True,
        )
    )

    valid_res = await authenticate_api_key(token, repo, now=now + timedelta(minutes=4, seconds=59))
    assert valid_res.is_ok
    assert valid_res.unwrap().tenant_id == tenant_id

    expired_res = await authenticate_api_key(token, repo, now=expires_at)
    assert expired_res.is_err
    assert expired_res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED


@pytest.mark.asyncio
async def test_revoke_and_delete_use_cases_enforce_shared_state_across_instances() -> None:
    uow = FakeUcpUnitOfWork()
    now = datetime.now(UTC)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    client_id = "revocable_client"
    raw_secret = secrets.token_hex(16)
    raw_key = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    seeded = ApiToken.create(
        tenant_id=tenant_id,
        name="Revocable Token",
        client_id=client_id,
        secret_hash=secret_hash,
        expires_at=None,
        now=now,
    ).unwrap()
    await uow.api_token_repo.save(seeded)

    identity = (await authenticate_api_key(raw_key, uow.api_token_repo, now=now)).unwrap()
    assert identity.tenant_id == tenant_id

    revoke_uc = UpdateApiTokenUseCase(uow=uow)
    assert (
        await revoke_uc.execute(
            token_id=seeded.id,
            tenant_id=tenant_id,
            command=UpdateApiTokenCommand(active=False),
        )
    ).is_ok

    revoked_res = await authenticate_api_key(raw_key, uow.api_token_repo, now=now)
    assert revoked_res.is_err
    assert revoked_res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED

    assert (
        await revoke_uc.execute(
            token_id=seeded.id,
            tenant_id=tenant_id,
            command=UpdateApiTokenCommand(active=True),
        )
    ).is_ok
    reactivated_identity = (
        await authenticate_api_key(raw_key, uow.api_token_repo, now=now)
    ).unwrap()
    assert reactivated_identity.tenant_id == tenant_id

    delete_uc = DeleteApiTokenUseCase(uow=uow)
    assert (await delete_uc.execute(token_id=seeded.id, tenant_id=tenant_id)).is_ok

    deleted_res = await authenticate_api_key(raw_key, uow.api_token_repo, now=now)
    assert deleted_res.is_err
    assert deleted_res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED


@pytest.mark.asyncio
async def test_authenticate_api_key_sql_repository_honors_past_reference_now() -> None:
    provider = DatabaseProvider.from_url("sqlite+aiosqlite:///:memory:")
    wall_now = datetime.now(UTC)
    past_now = wall_now - timedelta(minutes=10)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    client_id = "sql_past_ref_client"
    raw_secret = secrets.token_hex(16)
    raw_key = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    async with provider.session_factory() as session:
        await session.execute(text("ATTACH DATABASE ':memory:' AS identity"))
        await session.execute(
            text(
                """
                CREATE TABLE identity.api_tokens (
                    id VARCHAR(128) PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    name VARCHAR(255) NOT NULL,
                    client_id VARCHAR(64) NOT NULL UNIQUE,
                    secret_hash VARCHAR(64) NOT NULL,
                    scopes TEXT NOT NULL DEFAULT '[]',
                    last_used_at TIMESTAMP NULL,
                    expires_at TIMESTAMP NULL,
                    active BOOLEAN NOT NULL,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    deleted_at TIMESTAMP NULL,
                    deleted_by VARCHAR(128) NULL
                )
                """
            )
        )
        await session.execute(
            text(
                """
                CREATE TABLE identity.outbox (
                    id VARCHAR(128) PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    idempotency_key VARCHAR(255) NOT NULL UNIQUE,
                    event_type VARCHAR(100) NOT NULL,
                    trace_id VARCHAR(128) NULL,
                    correlation_id VARCHAR(255) NULL,
                    lane VARCHAR(32) NOT NULL DEFAULT 'realtime',
                    payload TEXT NOT NULL,
                    status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    published_at TIMESTAMP NULL,
                    error_reason TEXT NULL,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    owner_token VARCHAR(128) NULL,
                    lease_expires_at TIMESTAMP NULL
                )
                """
            )
        )
        token_entity = ApiToken.create(
            tenant_id=tenant_id,
            name="Past Window Token",
            client_id=client_id,
            secret_hash=secret_hash,
            expires_at=wall_now - timedelta(minutes=2),
            now=wall_now - timedelta(hours=1),
        ).unwrap()

        sql_repo = SqlAlchemyApiTokenRepository(session)
        await sql_repo.save(token_entity)
        await session.commit()

        # Valid at past_now (8 minutes before expires_at), even though already expired at wall_now
        identity = (await authenticate_api_key(raw_key, sql_repo, now=past_now)).unwrap()
        assert identity.tenant_id == tenant_id
        assert identity.subject == f"machine_{client_id}"
        assert identity.capabilities == set(M2M_DEFAULT_CAPABILITIES)

        # Rejected at current wall-clock time
        now_res = await authenticate_api_key(raw_key, sql_repo)
        assert now_res.is_err
        assert now_res.unwrap_err().code == IdentityErrorCode.APIKEY_INVALID_OR_REVOKED

    await provider.engine.dispose()


def test_api_token_create_uses_default_least_privilege_scopes() -> None:
    res = ApiToken.create(
        tenant_id=generate_id(DomainIdPrefix.TENANT),
        name="Default Scoped Token",
        client_id="cli_default_scopes",
        secret_hash=hashlib.sha256(b"secret").hexdigest(),
    )
    assert res.is_ok
    assert res.unwrap().scopes == M2M_DEFAULT_CAPABILITIES


@pytest.mark.parametrize(
    "bad_scopes",
    [
        [],
        ["*"],
        [Capability.PLATFORM_ADMIN.value],
        [Capability.TENANT_ADMIN.value],
        [Capability.USERS_WRITE.value],
        [Capability.API_KEYS_WRITE.value],
        [Capability.EDI_TRANSACTIONS_WRITE.value, "not:a:real:scope"],
    ],
)
def test_api_token_create_rejects_empty_or_disallowed_machine_scopes(
    bad_scopes: list[str],
) -> None:
    res = ApiToken.create(
        tenant_id=generate_id(DomainIdPrefix.TENANT),
        name="Disallowed Scopes Token",
        client_id="cli_bad_scopes",
        secret_hash=hashlib.sha256(b"secret").hexdigest(),
        scopes=bad_scopes,
    )
    assert res.is_err
    assert res.unwrap_err().code == IdentityErrorCode.INVALID_TOKEN_SCOPES


@pytest.mark.asyncio
async def test_authenticate_api_key_populates_explicit_scoped_machine_capabilities(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    client_id = "scoped_client_id"
    raw_secret = secrets.token_hex(16)
    token = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    fake_token_repo.tokens_by_client_id[client_id] = ApiToken.create(
        tenant_id=tenant_id,
        name="EDI Outbound Only",
        client_id=client_id,
        secret_hash=secret_hash,
        scopes=[Capability.EDI_TRANSACTIONS_WRITE.value],
    ).unwrap()

    identity = (await authenticate_api_key(token, fake_token_repo)).unwrap()
    assert identity.capabilities == {Capability.EDI_TRANSACTIONS_WRITE.value}
    assert identity.claims["scopes"] == [Capability.EDI_TRANSACTIONS_WRITE.value]


@pytest.mark.asyncio
async def test_update_api_token_scopes_persists_canonical_scopes() -> None:
    uow = FakeUcpUnitOfWork()
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    seeded = ApiToken.create(
        tenant_id=tenant_id,
        name="Mutable Scope Token",
        client_id="cli_mutable_scopes",
        secret_hash=hashlib.sha256(b"secret").hexdigest(),
        scopes=[Capability.EDI_TRANSACTIONS_READ.value],
    ).unwrap()
    await uow.api_token_repo.save(seeded)

    update_uc = UpdateApiTokenUseCase(uow=uow)
    updated_res = await update_uc.execute(
        token_id=seeded.id,
        tenant_id=tenant_id,
        command=UpdateApiTokenCommand(
            scopes=(
                Capability.EDI_TRANSACTIONS_WRITE.value,
                Capability.EDI_TRANSACTIONS_READ.value,
            ),
            is_admin_caller=True,
        ),
    )
    assert updated_res.is_ok
    assert updated_res.unwrap().scopes == (
        Capability.EDI_TRANSACTIONS_READ.value,
        Capability.EDI_TRANSACTIONS_WRITE.value,
    )


@pytest.mark.asyncio
async def test_authenticate_api_key_records_throttled_last_used_timestamp(
    fake_token_repo: SharedTestApiTokenRepository,
) -> None:
    client_id = "usage_tracked_client"
    raw_secret = secrets.token_hex(16)
    raw_token = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    t0 = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)

    seeded = ApiToken.create(
        tenant_id=tenant_id,
        name="ERP Sync",
        client_id=client_id,
        secret_hash=secret_hash,
        scopes=[Capability.EDI_TRANSACTIONS_WRITE.value],
        now=t0 - timedelta(hours=1),
    ).unwrap()
    fake_token_repo.tokens_by_client_id[client_id] = seeded

    assert (await authenticate_api_key(raw_token, fake_token_repo, now=t0)).is_ok
    assert seeded.last_used_at == t0
    assert fake_token_repo.record_last_used_calls == 1

    # Within 5-minute throttle window: should NOT invoke write again
    assert (
        await authenticate_api_key(raw_token, fake_token_repo, now=t0 + timedelta(minutes=2))
    ).is_ok
    assert seeded.last_used_at == t0
    assert fake_token_repo.record_last_used_calls == 1

    # Past 5-minute throttle window: updates last_used_at
    t_later = t0 + timedelta(minutes=6)
    assert (await authenticate_api_key(raw_token, fake_token_repo, now=t_later)).is_ok
    assert seeded.last_used_at == t_later
    assert fake_token_repo.record_last_used_calls == 2
