from datetime import UTC, datetime, timedelta

import pytest
from identity.domain.authorization import Capability, Role
from identity.domain.identity_context import (
    M2M_API_KEY_PREFIX,
    M2M_CLIENT_ID_PREFIX,
    M2M_CLIENT_SECRET_PREFIX,
)
from seedwork.utils import generate_id

from ucp.application.use_cases.api_tokens.create_api_token_use_case import (
    CreateApiTokenCommand,
    CreateApiTokenUseCase,
)
from ucp.application.use_cases.api_tokens.list_grantable_token_scopes_use_case import (
    ListGrantableTokenScopesQuery,
    ListGrantableTokenScopesUseCase,
)
from ucp.domain.constants import UcpIdPrefix as DomainIdPrefix
from ucp.domain.exceptions import UcpErrorCode
from ucp.testing.fakes import FakeUcpUnitOfWork


@pytest.fixture
def fake_uow() -> FakeUcpUnitOfWork:
    return FakeUcpUnitOfWork()


@pytest.fixture
def create_api_token_use_case(fake_uow: FakeUcpUnitOfWork) -> CreateApiTokenUseCase:
    return CreateApiTokenUseCase(uow=fake_uow)


@pytest.mark.asyncio
async def test_create_api_token_success(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    command = CreateApiTokenCommand(
        name="My Token",
        expires_at=datetime.now(UTC) + timedelta(days=30),
        is_admin_caller=True,
    )

    res = await create_api_token_use_case.execute(
        tenant_id=generate_id(DomainIdPrefix.TENANT), command=command
    )

    assert res.is_ok
    result = res.unwrap()
    assert result.name == "My Token"
    assert result.client_id.startswith(M2M_CLIENT_ID_PREFIX)
    assert result.token.startswith(f"{M2M_API_KEY_PREFIX}{M2M_CLIENT_ID_PREFIX}")
    assert f".{M2M_CLIENT_SECRET_PREFIX}" in result.token
    assert result.token.count(".") == 1
    assert fake_uow.committed is True


@pytest.mark.asyncio
async def test_create_api_token_empty_name_fails_without_commit(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    command = CreateApiTokenCommand(name="   ", is_admin_caller=True)

    res = await create_api_token_use_case.execute(
        tenant_id=generate_id(DomainIdPrefix.TENANT), command=command
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.VALIDATION_FAILED
    assert fake_uow.committed is False


@pytest.mark.asyncio
async def test_create_api_token_past_expires_at_fails_without_commit(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    command = CreateApiTokenCommand(
        name="Already Expired Key",
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
        is_admin_caller=True,
    )

    res = await create_api_token_use_case.execute(
        tenant_id=generate_id(DomainIdPrefix.TENANT), command=command
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.VALIDATION_FAILED
    assert fake_uow.committed is False


@pytest.mark.asyncio
async def test_create_api_token_blocks_caller_scope_escalation(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    command = CreateApiTokenCommand(
        name="Escalation Attempt",
        scopes=(Capability.EDI_AS2_WRITE.value,),
        caller_capabilities=frozenset(
            {Capability.API_KEYS_WRITE.value, Capability.EDI_TRANSACTIONS_READ.value}
        ),
        is_admin_caller=False,
    )

    res = await create_api_token_use_case.execute(tenant_id=tenant_id, command=command)

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.TOKEN_SCOPE_FORBIDDEN
    assert fake_uow.committed is False


@pytest.mark.asyncio
async def test_create_api_token_allows_non_admin_within_own_capabilities(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    command = CreateApiTokenCommand(
        name="Scoped Developer Token",
        scopes=(Capability.EDI_TRANSACTIONS_READ.value,),
        caller_capabilities=frozenset(
            {Capability.API_KEYS_WRITE.value, Capability.EDI_TRANSACTIONS_READ.value}
        ),
        is_admin_caller=False,
    )

    res = await create_api_token_use_case.execute(tenant_id=tenant_id, command=command)

    assert res.is_ok
    assert res.unwrap().scopes == (Capability.EDI_TRANSACTIONS_READ.value,)
    assert fake_uow.committed is True


@pytest.mark.asyncio
async def test_create_api_token_rejects_unsubscribed_app_scopes(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    fake_uow.tenant_entitlement_repo.enabled_apps_by_tenant[tenant_id] = frozenset({"edi"})
    command = CreateApiTokenCommand(
        name="IP Token On EDI-Only Tenant",
        scopes=(Capability.IP_FLOWS_EXECUTE.value,),
        is_admin_caller=True,
    )

    res = await create_api_token_use_case.execute(tenant_id=tenant_id, command=command)

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.VALIDATION_FAILED
    assert fake_uow.committed is False


@pytest.mark.asyncio
async def test_create_api_token_enforces_target_tenant_db_role_ceiling(
    create_api_token_use_case: CreateApiTokenUseCase,
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    tenant_b = generate_id(DomainIdPrefix.TENANT)
    user_id = generate_id(DomainIdPrefix.USER)
    dev_role = Role(
        id=generate_id(DomainIdPrefix.ROLE),
        tenant_id=tenant_b,
        name="LimitedDev",
        description="Read-only EDI developer",
        capabilities=[Capability.API_KEYS_WRITE.value, Capability.EDI_TRANSACTIONS_READ.value],
    )
    await fake_uow.role_repo.save(dev_role)
    await fake_uow.role_repo.assign_user_role(tenant_b, user_id, dev_role.id)

    command = CreateApiTokenCommand(
        name="Cross-Tenant Escalation Attempt",
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,),
        caller_capabilities=frozenset(),
        is_admin_caller=False,
        caller_user_id=user_id,
    )

    res = await create_api_token_use_case.execute(tenant_id=tenant_b, command=command)

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.TOKEN_SCOPE_FORBIDDEN
    assert fake_uow.committed is False


@pytest.mark.asyncio
async def test_list_grantable_token_scopes_filters_by_entitlement_and_caller_ceiling(
    fake_uow: FakeUcpUnitOfWork,
) -> None:
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    fake_uow.tenant_entitlement_repo.enabled_apps_by_tenant[tenant_id] = frozenset({"edi"})
    list_uc = ListGrantableTokenScopesUseCase(uow=fake_uow)

    admin_scopes = await list_uc.execute(
        ListGrantableTokenScopesQuery(
            tenant_id=tenant_id,
            is_admin_caller=True,
        )
    )
    admin_codes = {s.code for s in admin_scopes}
    assert Capability.EDI_TRANSACTIONS_WRITE.value in admin_codes
    assert Capability.WEBHOOKS_READ.value in admin_codes
    assert Capability.IP_FLOWS_EXECUTE.value not in admin_codes
    assert Capability.USERS_WRITE.value not in admin_codes

    dev_scopes = await list_uc.execute(
        ListGrantableTokenScopesQuery(
            tenant_id=tenant_id,
            caller_capabilities=frozenset(
                {Capability.API_KEYS_READ.value, Capability.EDI_TRANSACTIONS_READ.value}
            ),
            is_admin_caller=False,
        )
    )
    assert [s.code for s in dev_scopes] == [Capability.EDI_TRANSACTIONS_READ.value]
