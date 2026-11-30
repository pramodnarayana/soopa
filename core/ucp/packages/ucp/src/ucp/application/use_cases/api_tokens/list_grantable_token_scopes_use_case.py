"""CQRS Query Use Case returning grantable M2M API token scopes for a tenant and caller."""

from __future__ import annotations

from dataclasses import dataclass

from identity.domain.authorization import filter_grantable_machine_capabilities

from ucp.application.use_cases.api_tokens._scope_grant_policy import (
    resolve_effective_caller_authority,
)
from ucp.ports.outbound.uow_port import UcpUnitOfWorkPort


@dataclass(frozen=True)
class ListGrantableTokenScopesQuery:
    tenant_id: str
    caller_capabilities: frozenset[str] = frozenset()
    is_admin_caller: bool = False
    caller_user_id: str | None = None


@dataclass(frozen=True)
class GrantableTokenScopeDTO:
    code: str
    domain: str
    resource: str
    action: str
    display_name: str
    description: str
    is_sensitive: bool


class ListGrantableTokenScopesUseCase:
    def __init__(self, uow: UcpUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(self, query: ListGrantableTokenScopesQuery) -> list[GrantableTokenScopeDTO]:
        async with self.uow:
            effective_caps, effective_admin = await resolve_effective_caller_authority(
                self.uow,
                tenant_id=query.tenant_id,
                caller_user_id=query.caller_user_id,
                caller_capabilities=query.caller_capabilities,
                is_admin_caller=query.is_admin_caller,
            )
            catalog = await self.uow.capability_repo.list_all()
            enabled_apps = await self.uow.tenant_entitlement_repo.get_enabled_app_slugs(
                tenant_id=query.tenant_id
            )

        grantable = filter_grantable_machine_capabilities(
            catalog,
            enabled_app_slugs=enabled_apps,
            caller_capabilities=effective_caps,
            is_admin_caller=effective_admin,
        )
        return [
            GrantableTokenScopeDTO(
                code=cap.code,
                domain=cap.domain,
                resource=cap.resource,
                action=cap.action,
                display_name=cap.display_name,
                description=cap.description,
                is_sensitive=cap.is_sensitive,
            )
            for cap in grantable
        ]
