"""Unit tests for UCP backend security invariants (sentinel tenant, role plane, self-lockout)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from identity.domain.authorization import Role
from identity.domain.constants import UserStatus
from identity.domain.identity_context import PLATFORM_ADMIN_CAPABILITY, PLATFORM_TENANT_ID
from identity.domain.user import User
from seedwork.utils import generate_id

from ucp.application.use_cases.create_user_use_case import CreateUserCommand, CreateUserUseCase
from ucp.application.use_cases.delete_tenant_use_case import DeleteTenantUseCase
from ucp.application.use_cases.delete_user_use_case import DeleteUserCommand, DeleteUserUseCase
from ucp.application.use_cases.roles.assign_user_role_use_case import (
    AssignUserRoleCommand,
    AssignUserRoleUseCase,
)
from ucp.application.use_cases.roles.create_role_use_case import (
    CreateRoleCommand,
    CreateRoleUseCase,
)
from ucp.application.use_cases.subscribe_app_use_case import (
    SubscribeAppCommand,
    SubscribeAppUseCase,
)
from ucp.application.use_cases.toggle_tenant_status_use_case import (
    ToggleTenantStatusCommand,
    ToggleTenantStatusUseCase,
)
from ucp.application.use_cases.toggle_user_status_use_case import (
    ToggleUserStatusCommand,
    ToggleUserStatusUseCase,
)
from ucp.application.use_cases.unsubscribe_app_use_case import (
    UnsubscribeAppCommand,
    UnsubscribeAppUseCase,
)
from ucp.application.use_cases.update_tenant_name_use_case import (
    UpdateTenantNameCommand,
    UpdateTenantNameUseCase,
)
from ucp.application.use_cases.update_user_use_case import UpdateUserCommand, UpdateUserUseCase
from ucp.domain.constants import LifecycleStatus
from ucp.domain.constants import UcpIdPrefix as DomainIdPrefix
from ucp.domain.exceptions import UcpErrorCode
from ucp.domain.tenant import Tenant
from ucp.testing.fakes import FakeUcpUnitOfWork


async def _seed_tenant(
    uow: FakeUcpUnitOfWork,
    *,
    tenant_id: str,
    name: str = "Acme Logistics",
    slug: str = "acme-logistics",
    idp_realm_name: str = "soopa-global",
) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=name,
        slug=slug,
        idp_realm_name=idp_realm_name,
        status=LifecycleStatus.ACTIVE,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    await uow.tenant_repo.save(tenant)
    return tenant


async def _seed_user(
    uow: FakeUcpUnitOfWork,
    *,
    tenant_id: str,
    user_id: str,
    idp_user_id: str = "idp_usr_1",
) -> User:
    user = User(
        id=user_id,
        email="operator@flowwolf.io",
        name="Platform Operator",
        idp_user_id=idp_user_id,
        status=UserStatus.ACTIVE,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    await uow.user_repo.save(user)
    uow.user_repo.tenant_memberships.add((tenant_id, user_id))
    return user


@pytest.mark.asyncio
async def test_delete_tenant_rejects_platform_sentinel_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )

    res = await DeleteTenantUseCase(uow=uow).execute(PLATFORM_TENANT_ID)

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.PROTECTED_TENANT_FORBIDDEN
    assert await uow.tenant_repo.find_by_id(PLATFORM_TENANT_ID) is not None


@pytest.mark.asyncio
async def test_toggle_tenant_status_rejects_platform_sentinel_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )

    res = await ToggleTenantStatusUseCase(uow=uow).execute(
        ToggleTenantStatusCommand(tenant_id=PLATFORM_TENANT_ID, is_active=False)
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.PROTECTED_TENANT_FORBIDDEN


@pytest.mark.asyncio
async def test_update_tenant_name_rejects_platform_sentinel_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )

    res = await UpdateTenantNameUseCase(uow=uow).execute(
        UpdateTenantNameCommand(tenant_id=PLATFORM_TENANT_ID, name="Renamed")
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.PROTECTED_TENANT_FORBIDDEN


@pytest.mark.asyncio
async def test_create_user_rejects_platform_admin_role_on_customer_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    customer_tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_tenant(uow, tenant_id=customer_tenant_id)

    platform_role_id = generate_id(DomainIdPrefix.ROLE)
    await uow.role_repo.save(
        Role(
            id=platform_role_id,
            name="PlatformAdmin",
            description="Global admin",
            capabilities=[PLATFORM_ADMIN_CAPABILITY],
            tenant_id=PLATFORM_TENANT_ID,
        )
    )

    res = await CreateUserUseCase(uow=uow).execute(
        CreateUserCommand(
            tenant_id=customer_tenant_id,
            email="attacker@customer.io",
            first_name="Eve",
            last_name="Escalator",
            role=platform_role_id,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_SCOPE_FORBIDDEN


@pytest.mark.asyncio
async def test_create_user_rejects_customer_role_on_platform_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )

    customer_role_id = generate_id(DomainIdPrefix.ROLE)
    await uow.role_repo.save(
        Role(
            id=customer_role_id,
            name="TenantAdmin",
            description="Customer admin",
            capabilities=["users:write"],
            tenant_id=PLATFORM_TENANT_ID,
        )
    )

    res = await CreateUserUseCase(uow=uow).execute(
        CreateUserCommand(
            tenant_id=PLATFORM_TENANT_ID,
            email="ops@flowwolf.io",
            first_name="Ops",
            last_name="User",
            role=customer_role_id,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_SCOPE_FORBIDDEN


@pytest.mark.asyncio
async def test_update_user_rejects_platform_admin_role_on_customer_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    customer_tenant_id = generate_id(DomainIdPrefix.TENANT)
    user_id = generate_id(DomainIdPrefix.USER)
    await _seed_tenant(uow, tenant_id=customer_tenant_id)
    await _seed_user(uow, tenant_id=customer_tenant_id, user_id=user_id)

    platform_role_id = generate_id(DomainIdPrefix.ROLE)
    await uow.role_repo.save(
        Role(
            id=platform_role_id,
            name="PlatformAdmin",
            description="Global admin",
            capabilities=[PLATFORM_ADMIN_CAPABILITY],
            tenant_id=PLATFORM_TENANT_ID,
        )
    )

    res = await UpdateUserUseCase(uow=uow).execute(
        UpdateUserCommand(
            tenant_id=customer_tenant_id,
            user_id=user_id,
            first_name="Eve",
            last_name="Escalator",
            role=platform_role_id,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_SCOPE_FORBIDDEN


@pytest.mark.asyncio
async def test_toggle_user_status_rejects_self_deactivation() -> None:
    uow = FakeUcpUnitOfWork()
    user_id = generate_id(DomainIdPrefix.USER)
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )
    await _seed_user(uow, tenant_id=PLATFORM_TENANT_ID, user_id=user_id)

    res = await ToggleUserStatusUseCase(uow=uow).execute(
        ToggleUserStatusCommand(
            tenant_id=PLATFORM_TENANT_ID,
            user_id=user_id,
            is_active=False,
            actor_user_id=user_id,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.SELF_MODIFICATION_FORBIDDEN


@pytest.mark.asyncio
async def test_delete_user_rejects_self_deletion_by_idp_subject() -> None:
    uow = FakeUcpUnitOfWork()
    user_id = generate_id(DomainIdPrefix.USER)
    idp_sub = "casdoor_sub_self_123"
    await _seed_user(uow, tenant_id=PLATFORM_TENANT_ID, user_id=user_id, idp_user_id=idp_sub)

    res = await DeleteUserUseCase(uow=uow).execute(
        DeleteUserCommand(
            tenant_id=PLATFORM_TENANT_ID,
            user_id=user_id,
            actor_user_id=idp_sub,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.SELF_MODIFICATION_FORBIDDEN
    assert await uow.user_repo.find_by_id(user_id) is not None


@pytest.mark.asyncio
async def test_subscribe_app_rejects_platform_sentinel_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )

    res = await SubscribeAppUseCase(uow=uow).execute(
        SubscribeAppCommand(tenant_id=PLATFORM_TENANT_ID, app_id="app_edi")
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.PROTECTED_TENANT_FORBIDDEN


@pytest.mark.asyncio
async def test_unsubscribe_app_rejects_platform_sentinel_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    await _seed_tenant(
        uow,
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Organization",
        slug="platform",
        idp_realm_name="soopa-platform",
    )

    res = await UnsubscribeAppUseCase(uow=uow).execute(
        UnsubscribeAppCommand(tenant_id=PLATFORM_TENANT_ID, app_id="app_edi")
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.PROTECTED_TENANT_FORBIDDEN


@pytest.mark.asyncio
async def test_create_user_rejects_wildcard_role_on_customer_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    customer_tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_tenant(uow, tenant_id=customer_tenant_id)

    wildcard_role_id = generate_id(DomainIdPrefix.ROLE)
    await uow.role_repo.save(
        Role(
            id=wildcard_role_id,
            name="SuperAdmin",
            description="Wildcard global role",
            capabilities=["*"],
            tenant_id=PLATFORM_TENANT_ID,
        )
    )

    res = await CreateUserUseCase(uow=uow).execute(
        CreateUserCommand(
            tenant_id=customer_tenant_id,
            email="attacker@customer.io",
            first_name="Eve",
            last_name="Wildcard",
            role=wildcard_role_id,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_SCOPE_FORBIDDEN


@pytest.mark.asyncio
async def test_update_user_rejects_foreign_tenant_custom_role() -> None:
    uow = FakeUcpUnitOfWork()
    tenant_a = generate_id(DomainIdPrefix.TENANT)
    tenant_b = generate_id(DomainIdPrefix.TENANT)
    user_id = generate_id(DomainIdPrefix.USER)
    await _seed_tenant(uow, tenant_id=tenant_a, slug="tenant-a")
    await _seed_user(uow, tenant_id=tenant_a, user_id=user_id)

    foreign_role_id = generate_id(DomainIdPrefix.ROLE)
    await uow.role_repo.save(
        Role(
            id=foreign_role_id,
            name="TenantBCustomRole",
            description="Custom role owned by tenant B",
            capabilities=["users:read"],
            tenant_id=tenant_b,
        )
    )

    res = await UpdateUserUseCase(uow=uow).execute(
        UpdateUserCommand(
            tenant_id=tenant_a,
            user_id=user_id,
            first_name="Alex",
            last_name="Rivera",
            role=foreign_role_id,
        )
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_NOT_FOUND


@pytest.mark.asyncio
async def test_assign_user_role_rejects_platform_role_on_customer_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    customer_tenant_id = generate_id(DomainIdPrefix.TENANT)
    user_id = generate_id(DomainIdPrefix.USER)
    await _seed_tenant(uow, tenant_id=customer_tenant_id)
    await _seed_user(uow, tenant_id=customer_tenant_id, user_id=user_id)

    platform_role_id = generate_id(DomainIdPrefix.ROLE)
    await uow.role_repo.save(
        Role(
            id=platform_role_id,
            name="PlatformAdmin",
            description="Global admin",
            capabilities=[PLATFORM_ADMIN_CAPABILITY],
            tenant_id=None,
        )
    )

    res = await AssignUserRoleUseCase(uow=uow).execute(
        customer_tenant_id,
        AssignUserRoleCommand(user_id=user_id, role_id=platform_role_id),
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_SCOPE_FORBIDDEN


@pytest.mark.asyncio
async def test_create_role_rejects_platform_capability_for_customer_tenant() -> None:
    uow = FakeUcpUnitOfWork()
    customer_tenant_id = generate_id(DomainIdPrefix.TENANT)

    res = await CreateRoleUseCase(uow=uow).execute(
        customer_tenant_id,
        CreateRoleCommand(
            name="EscalatedRole",
            capabilities=(PLATFORM_ADMIN_CAPABILITY,),
        ),
    )

    assert res.is_err
    assert res.unwrap_err().code == UcpErrorCode.ROLE_SCOPE_FORBIDDEN
