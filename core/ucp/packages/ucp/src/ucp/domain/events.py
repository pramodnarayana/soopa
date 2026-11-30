from dataclasses import dataclass

from seedwork.events import DomainEvent

from ucp.domain.constants import UcpEventType


@dataclass(frozen=True, kw_only=True)
class RoleCreatedEvent(DomainEvent):
    role_id: str
    name: str
    capabilities: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", tuple(self.capabilities))

    @property
    def event_name(self) -> str:
        return UcpEventType.ROLE_CREATED.value

    def get_routing_tenant_id(self) -> str | None:
        return None  # Global event


@dataclass(frozen=True, kw_only=True)
class UserRoleAssignedEvent(DomainEvent):
    user_id: str
    role_id: str
    role_name: str
    tenant_id: str | None
    idp_user_id: str | None

    @property
    def event_name(self) -> str:
        return UcpEventType.USER_ROLE_ASSIGNED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class TenantProvisionedEvent(DomainEvent):
    tenant_id: str
    tenant_name: str
    subscriptions: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "subscriptions", tuple(self.subscriptions))

    @property
    def event_name(self) -> str:
        return UcpEventType.TENANT_PROVISIONED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class AppSubscribedEvent(DomainEvent):
    tenant_id: str
    app_id: str
    app_slug: str | None = None
    idp_project_id: str | None = None

    @property
    def event_name(self) -> str:
        return UcpEventType.APP_SUBSCRIBED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class AppUnsubscribedEvent(DomainEvent):
    tenant_id: str
    app_id: str
    idp_project_id: str | None = None

    @property
    def event_name(self) -> str:
        return UcpEventType.APP_UNSUBSCRIBED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class TenantNameUpdatedEvent(DomainEvent):
    tenant_id: str
    name: str
    idp_realm_name: str | None = None

    @property
    def event_name(self) -> str:
        return UcpEventType.TENANT_NAME_UPDATED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class TenantStatusToggledEvent(DomainEvent):
    tenant_id: str
    active: bool
    idp_realm_name: str | None = None

    @property
    def event_name(self) -> str:
        return UcpEventType.TENANT_STATUS_TOGGLED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class TenantDeletedEvent(DomainEvent):
    tenant_id: str
    idp_realm_name: str | None = None

    @property
    def event_name(self) -> str:
        return UcpEventType.TENANT_DELETED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class UserUpdatedEvent(DomainEvent):
    idp_user_id: str
    tenant_id: str
    first_name: str
    last_name: str
    role: str

    @property
    def event_name(self) -> str:
        return UcpEventType.USER_UPDATED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class UserStatusToggledEvent(DomainEvent):
    idp_user_id: str
    tenant_id: str
    action: str

    @property
    def event_name(self) -> str:
        return UcpEventType.USER_STATUS_TOGGLED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class UserDeletedEvent(DomainEvent):
    idp_user_id: str

    @property
    def event_name(self) -> str:
        return UcpEventType.USER_DELETED.value

    def get_routing_tenant_id(self) -> str | None:
        return None  # Global event


@dataclass(frozen=True, kw_only=True)
class UserMembershipRemovedEvent(DomainEvent):
    idp_user_id: str
    tenant_id: str

    @property
    def event_name(self) -> str:
        return UcpEventType.USER_MEMBERSHIP_REMOVED.value

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class WebhookCreatedEvent(DomainEvent):
    """
    Emitted when a new Webhook is created.
    """

    tenant_id: str
    webhook_id: str
    event_type: str = "webhook.created"

    @property
    def event_name(self) -> str:
        return self.event_type

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class WebhookUpdatedEvent(DomainEvent):
    """
    Emitted when a Webhook is updated.
    """

    tenant_id: str
    webhook_id: str
    event_type: str = "webhook.updated"

    @property
    def event_name(self) -> str:
        return self.event_type

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id


@dataclass(frozen=True, kw_only=True)
class WebhookDeletedEvent(DomainEvent):
    """
    Emitted when a Webhook is deleted.
    """

    tenant_id: str
    webhook_id: str
    event_type: str = "webhook.deleted"

    @property
    def event_name(self) -> str:
        return self.event_type

    def get_routing_tenant_id(self) -> str | None:
        return self.tenant_id
