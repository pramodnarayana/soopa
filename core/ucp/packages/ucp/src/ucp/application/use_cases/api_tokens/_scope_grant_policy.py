"""Shared application policy enforcing M2M API token scope entitlements and caller privilege ceiling."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from identity.domain.api_token import validate_token_scopes
from identity.domain.authorization import (
    M2M_ALLOWED_CAPABILITIES,
    M2M_DEFAULT_CAPABILITIES,
    Capability,
    CapabilityDescriptor,
    filter_grantable_machine_capabilities,
    is_capability_domain_enabled_for_tenant,
)
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonValue

from ucp.application.use_cases._identity_error_translator import translate_identity_error
from ucp.domain.exceptions import TokenScopeForbiddenError, UcpError, UcpValidationError
from ucp.ports.outbound.uow_port import UcpUnitOfWorkPort


async def resolve_effective_caller_authority(
    uow: UcpUnitOfWorkPort,
    *,
    tenant_id: str,
    caller_user_id: str | None,
    caller_capabilities: frozenset[str],
    is_admin_caller: bool,
) -> tuple[frozenset[str], bool]:
    """
    Resolve the caller's authoritative capability ceiling for `tenant_id`.

    Prevents cross-tenant privilege leakage when a multi-tenant user holds admin
    privileges in Tenant A but only limited delegated privileges in Tenant B.
    """
    if is_admin_caller:
        return caller_capabilities, True

    if caller_user_id:
        tenant_db_caps = await uow.role_repo.get_user_capabilities(tenant_id, caller_user_id)
        if tenant_db_caps:
            effective_caps = frozenset(tenant_db_caps)
            effective_admin = (
                Capability.TENANT_ADMIN.value in effective_caps
                or Capability.PLATFORM_ADMIN.value in effective_caps
            )
            return effective_caps, effective_admin

    effective_admin = (
        Capability.TENANT_ADMIN.value in caller_capabilities
        or Capability.PLATFORM_ADMIN.value in caller_capabilities
    )
    return caller_capabilities, effective_admin


def _evaluate_explicit_scopes(
    canonical_scopes: tuple[str, ...],
    *,
    catalog_by_code: Mapping[str, CapabilityDescriptor],
    enabled_apps: frozenset[str],
    effective_caps: frozenset[str],
    effective_admin: bool,
) -> Result[tuple[str, ...], UcpError]:
    disallowed_by_catalog: list[str] = []
    unsubscribed_scopes: list[str] = []
    escalated_scopes: list[str] = []

    for scope in canonical_scopes:
        descriptor = catalog_by_code.get(scope)
        if (
            descriptor is None
            or not descriptor.machine_allowed
            or descriptor.code not in M2M_ALLOWED_CAPABILITIES
        ):
            disallowed_by_catalog.append(scope)
        elif not is_capability_domain_enabled_for_tenant(descriptor.domain, enabled_apps):
            unsubscribed_scopes.append(scope)
        elif not effective_admin and scope not in effective_caps:
            escalated_scopes.append(scope)

    if disallowed_by_catalog:
        details_list: list[JsonValue] = list(disallowed_by_catalog)
        return Result.fail(
            UcpValidationError.with_message(
                f"Capabilities are not enabled for machine API tokens: "
                f"{', '.join(disallowed_by_catalog)}.",
                details={"invalid_scopes": details_list},
            )
        )

    if unsubscribed_scopes:
        unsub_details: list[JsonValue] = list(unsubscribed_scopes)
        return Result.fail(
            UcpValidationError.with_message(
                f"Requested scopes require application subscriptions not active for this tenant: "
                f"{', '.join(unsubscribed_scopes)}.",
                details={"unsubscribed_scopes": unsub_details},
            )
        )

    if escalated_scopes:
        esc_details: list[JsonValue] = list(escalated_scopes)
        return Result.fail(
            TokenScopeForbiddenError(
                message=(
                    f"Cannot grant API token scopes exceeding caller privileges: "
                    f"{', '.join(escalated_scopes)}."
                ),
                details={"forbidden_scopes": esc_details},
            )
        )

    return Result.ok(canonical_scopes)


async def authorize_api_token_scopes(
    uow: UcpUnitOfWorkPort,
    *,
    tenant_id: str,
    requested_scopes: Sequence[str] | None,
    caller_capabilities: frozenset[str],
    is_admin_caller: bool,
    caller_user_id: str | None = None,
) -> Result[tuple[str, ...], UcpError]:
    """
    Validate and authorize requested M2M API token scopes against:
    1. Canonical machine-eligible capability catalog (`machine_allowed = True`).
    2. Active tenant application entitlements (`ucp.app_subscriptions`).
    3. Caller privilege ceiling (prevents confused-deputy scope escalation).

    When `requested_scopes is None`, selects the least-privilege default scopes
    intersected with what is actually grantable for this tenant and caller.
    """
    effective_caps, effective_admin = await resolve_effective_caller_authority(
        uow,
        tenant_id=tenant_id,
        caller_user_id=caller_user_id,
        caller_capabilities=caller_capabilities,
        is_admin_caller=is_admin_caller,
    )
    catalog = await uow.capability_repo.list_all()
    enabled_apps = await uow.tenant_entitlement_repo.get_enabled_app_slugs(tenant_id=tenant_id)

    if requested_scopes is None:
        grantable = filter_grantable_machine_capabilities(
            catalog,
            enabled_app_slugs=enabled_apps,
            caller_capabilities=effective_caps,
            is_admin_caller=effective_admin,
        )
        grantable_codes = {cap.code for cap in grantable}
        default_scopes = tuple(
            scope for scope in M2M_DEFAULT_CAPABILITIES if scope in grantable_codes
        )
        if not default_scopes:
            return Result.fail(
                UcpValidationError.with_message(
                    "Default API token scopes are not available for this tenant or caller. "
                    "Specify explicit scopes from GET /tokens/scopes."
                )
            )
        return Result.ok(default_scopes)

    syntax_res = validate_token_scopes(requested_scopes)
    if syntax_res.is_err:
        return Result.fail(translate_identity_error(syntax_res.unwrap_err()))

    return _evaluate_explicit_scopes(
        syntax_res.unwrap(),
        catalog_by_code={cap.code: cap for cap in catalog},
        enabled_apps=enabled_apps,
        effective_caps=effective_caps,
        effective_admin=effective_admin,
    )
