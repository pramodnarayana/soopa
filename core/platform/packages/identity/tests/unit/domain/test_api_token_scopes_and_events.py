"""Pure domain unit tests for ApiToken domain events and machine scope grantability rules."""

from __future__ import annotations

from identity.domain.api_token import ApiToken
from identity.domain.authorization import (
    Capability,
    CapabilityDescriptor,
    filter_grantable_machine_capabilities,
)
from identity.domain.events import (
    ApiTokenActivatedEvent,
    ApiTokenCreatedEvent,
    ApiTokenRevokedEvent,
    ApiTokenScopesUpdatedEvent,
)


def _sample_catalog() -> list[CapabilityDescriptor]:
    return [
        CapabilityDescriptor(
            code=Capability.EDI_TRANSACTIONS_WRITE.value,
            domain="edi",
            resource="transactions",
            action="write",
            display_name="EDI Transactions Write",
            description="Send outbound EDI JSON messages.",
            is_sensitive=True,
            machine_allowed=True,
        ),
        CapabilityDescriptor(
            code=Capability.EDI_TRANSACTIONS_READ.value,
            domain="edi",
            resource="transactions",
            action="read",
            display_name="EDI Transactions Read",
            description="Read EDI transactions.",
            machine_allowed=True,
        ),
        CapabilityDescriptor(
            code=Capability.IP_FLOWS_EXECUTE.value,
            domain="ip",
            resource="flows",
            action="execute",
            display_name="Execute Flows",
            description="Run integration flows.",
            machine_allowed=True,
        ),
        CapabilityDescriptor(
            code=Capability.WEBHOOKS_READ.value,
            domain="integration",
            resource="webhooks",
            action="read",
            display_name="View Webhooks",
            description="Read webhooks.",
            machine_allowed=True,
        ),
        CapabilityDescriptor(
            code=Capability.USERS_WRITE.value,
            domain="identity",
            resource="users",
            action="write",
            display_name="Manage Users",
            description="Manage tenant users.",
            is_sensitive=True,
            machine_allowed=False,
        ),
    ]


def test_api_token_create_emits_created_domain_event() -> None:
    token = ApiToken.create(
        tenant_id="iam_ten_1",
        name="ERP Sync",
        client_id="cli_1",
        secret_hash="hash_1",
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,),
    ).unwrap()

    events = token.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ApiTokenCreatedEvent)
    assert events[0].token_id == token.id
    assert events[0].tenant_id == "iam_ten_1"
    assert events[0].scopes == (Capability.EDI_TRANSACTIONS_WRITE.value,)


def test_api_token_update_scopes_emits_scopes_updated_event_only_when_changed() -> None:
    token = ApiToken.create(
        tenant_id="iam_ten_1",
        name="ERP Sync",
        client_id="cli_1",
        secret_hash="hash_1",
        scopes=(Capability.EDI_TRANSACTIONS_READ.value,),
    ).unwrap()
    token.clear_domain_events()

    assert token.update_scopes((Capability.EDI_TRANSACTIONS_READ.value,)).is_ok
    assert token.domain_events == []

    assert token.update_scopes((Capability.EDI_TRANSACTIONS_WRITE.value,)).is_ok
    events = token.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], ApiTokenScopesUpdatedEvent)
    assert events[0].previous_scopes == (Capability.EDI_TRANSACTIONS_READ.value,)
    assert events[0].scopes == (Capability.EDI_TRANSACTIONS_WRITE.value,)


def test_api_token_revoke_and_activate_emit_lifecycle_domain_events() -> None:
    token = ApiToken.create(
        tenant_id="iam_ten_1",
        name="ERP Sync",
        client_id="cli_1",
        secret_hash="hash_1",
    ).unwrap()
    token.clear_domain_events()

    assert token.revoke().is_ok
    revoked_events = token.pull_domain_events()
    assert len(revoked_events) == 1
    assert isinstance(revoked_events[0], ApiTokenRevokedEvent)

    assert token.activate().is_ok
    activated_events = token.pull_domain_events()
    assert len(activated_events) == 1
    assert isinstance(activated_events[0], ApiTokenActivatedEvent)


def test_filter_grantable_machine_capabilities_excludes_unsubscribed_apps_and_human_only() -> None:
    grantable = filter_grantable_machine_capabilities(
        _sample_catalog(),
        enabled_app_slugs=frozenset({"edi"}),
        caller_capabilities=frozenset(),
        is_admin_caller=True,
    )
    codes = {cap.code for cap in grantable}
    assert codes == {
        Capability.EDI_TRANSACTIONS_READ.value,
        Capability.EDI_TRANSACTIONS_WRITE.value,
        Capability.WEBHOOKS_READ.value,
    }


def test_filter_grantable_machine_capabilities_enforces_non_admin_caller_ceiling() -> None:
    grantable = filter_grantable_machine_capabilities(
        _sample_catalog(),
        enabled_app_slugs=frozenset({"edi", "ip"}),
        caller_capabilities=frozenset(
            {Capability.EDI_TRANSACTIONS_READ.value, Capability.USERS_WRITE.value}
        ),
        is_admin_caller=False,
    )
    assert [cap.code for cap in grantable] == [Capability.EDI_TRANSACTIONS_READ.value]
