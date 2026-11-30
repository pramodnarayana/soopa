"""Outbound Route Behavioral Aggregate Root."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType, resolve_unset
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id, trim

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiEventType
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiRoutingError
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.destination import RouteDestination
from edi.domain.routing.enums import EdiConnectionType, EdiDirection, OutboundRouteType

__all__ = ["OutboundRoute", "select_outbound_route"]


def _normalize_transaction_type(value: str | None) -> str:
    if value is None:
        return WILDCARD_TRANSACTION_TYPE
    stripped = value.strip()
    if not stripped or stripped == WILDCARD_TRANSACTION_TYPE:
        return WILDCARD_TRANSACTION_TYPE
    return stripped.upper()


@dataclass(kw_only=True, eq=False)
class OutboundRoute(AggregateRoot):
    """Behavioral Aggregate Root governing Outbound EDI Route egress & envelope binding."""

    ID_PREFIX = DomainIdPrefix.EDI_OUTBOUND_ROUTE.value

    id: str
    tenant_id: str
    trading_partner_id: str
    partner_account_id: str | None = None
    name: str | None = None
    transaction_type: str = WILDCARD_TRANSACTION_TYPE
    edi_envelope_id: str | None = None
    active: bool
    created_at: datetime
    updated_at: datetime
    direction: EdiDirection = EdiDirection.OUTBOUND
    destination: RouteDestination | None = None

    def __init__(
        self,
        *,
        id: str,
        tenant_id: str,
        trading_partner_id: str,
        partner_account_id: str | None = None,
        name: str | None = None,
        transaction_type: str = WILDCARD_TRANSACTION_TYPE,
        edi_envelope_id: str | None = None,
        active: bool,
        created_at: datetime,
        updated_at: datetime,
        direction: EdiDirection = EdiDirection.OUTBOUND,
        destination: RouteDestination | None = None,
        as2_connection_id: str | None = None,
        sftp_connection_id: str | None = None,
        connection_type: EdiConnectionType | None = None,
        destination_name: str | None = None,
    ) -> None:
        super().__init__()
        self.id = id
        self.tenant_id = tenant_id
        self.trading_partner_id = trading_partner_id
        self.partner_account_id = trim(partner_account_id)
        self.name = name
        self.transaction_type = _normalize_transaction_type(transaction_type)
        self.edi_envelope_id = trim(edi_envelope_id)
        self.active = active
        self.created_at = created_at
        self.updated_at = updated_at
        self.direction = direction

        if destination is not None:
            self.destination = destination
        else:
            self.destination = RouteDestination.from_optional(
                as2_connection_id=as2_connection_id,
                sftp_connection_id=sftp_connection_id,
                connection_type=connection_type,
                destination_name=destination_name,
            )

    @property
    def as2_connection_id(self) -> str | None:
        if self.destination and self.destination.target_type == OutboundRouteType.AS2:
            return self.destination.target_id
        return None

    @property
    def sftp_connection_id(self) -> str | None:
        if self.destination and self.destination.target_type == OutboundRouteType.SFTP:
            return self.destination.target_id
        return None

    @property
    def connection_type(self) -> EdiConnectionType | None:
        return self.destination.connection_type if self.destination else None

    @property
    def destination_name(self) -> str | None:
        return self.destination.destination_name if self.destination else None

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trading_partner_id: str,
        partner_account_id: str | None = None,
        id: str | None = None,
        name: str | None = None,
        transaction_type: str | None = WILDCARD_TRANSACTION_TYPE,
        edi_envelope_id: str | None = None,
        destination: RouteDestination | None = None,
        as2_connection_id: str | None = None,
        sftp_connection_id: str | None = None,
        connection_type: EdiConnectionType | None = None,
        destination_name: str | None = None,
        active: bool = True,
        idempotency_key: str | None = None,
    ) -> Result[OutboundRoute, EdiRoutingError]:
        """Create a new Outbound Route aggregate enforcing AS2 XOR SFTP destination exclusivity."""
        norm_tp = trading_partner_id.strip()
        if not norm_tp:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="trading_partner_id is required for an OutboundRoute.",
                )
            )

        resolved_dest = destination
        if resolved_dest is None:
            dest_res = RouteDestination.from_targets(
                as2_connection_id=as2_connection_id,
                sftp_connection_id=sftp_connection_id,
                connection_type=connection_type,
                destination_name=destination_name,
            )
            if dest_res.is_err:
                return Result.fail(dest_res.unwrap_err())
            resolved_dest = dest_res.unwrap()

        if resolved_dest.target_type not in (OutboundRouteType.AS2, OutboundRouteType.SFTP):
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="OutboundRoute destination must be an AS2 or SFTP connection.",
                )
            )

        route_id = id or cls.new_id()
        now = datetime.now(UTC)

        route = cls(
            id=route_id,
            tenant_id=tenant_id,
            trading_partner_id=norm_tp,
            partner_account_id=trim(partner_account_id),
            name=name,
            transaction_type=_normalize_transaction_type(transaction_type),
            edi_envelope_id=trim(edi_envelope_id),
            active=active,
            created_at=now,
            updated_at=now,
            direction=EdiDirection.OUTBOUND,
            destination=resolved_dest,
        )

        route.add_domain_event(
            ProvisioningEvent(
                tenant_id=tenant_id,
                event_type=EdiEventType.edi_outbound_route_created,
                resource_id=route_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(route)

    def bind_destination(
        self,
        destination: RouteDestination | None = None,
        *,
        as2_connection_id: str | None = None,
        sftp_connection_id: str | None = None,
        connection_type: EdiConnectionType | None = None,
        destination_name: str | None = None,
        idempotency_key: str | None = None,
    ) -> Result[OutboundRoute, EdiRoutingError]:
        """Atomically switch destination target ensuring AS2 XOR SFTP exclusivity."""
        if destination is not None:
            next_dest = destination
        else:
            dest_res = RouteDestination.from_targets(
                as2_connection_id=as2_connection_id,
                sftp_connection_id=sftp_connection_id,
                connection_type=connection_type,
                destination_name=destination_name,
            )
            if dest_res.is_err:
                return Result.fail(dest_res.unwrap_err())
            next_dest = dest_res.unwrap()

        if next_dest.target_type not in (OutboundRouteType.AS2, OutboundRouteType.SFTP):
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="OutboundRoute destination must be an AS2 or SFTP connection.",
                )
            )

        self.destination = next_dest
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_outbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def activate(
        self, idempotency_key: str | None = None
    ) -> Result[OutboundRoute, EdiRoutingError]:
        """Activate the outbound route."""
        if self.active:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.ROUTE_ALREADY_ACTIVE,
                    message=f"Outbound route '{self.id}' is already active.",
                    details={"route_id": self.id},
                )
            )
        self.active = True
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_outbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def deactivate(
        self, idempotency_key: str | None = None
    ) -> Result[OutboundRoute, EdiRoutingError]:
        """Deactivate the outbound route."""
        if not self.active:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.ROUTE_ALREADY_INACTIVE,
                    message=f"Outbound route '{self.id}' is already inactive.",
                    details={"route_id": self.id},
                )
            )
        self.active = False
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_outbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def update(
        self,
        *,
        name: str | UnsetType | None = UNSET,
        trading_partner_id: str | UnsetType | None = UNSET,
        partner_account_id: str | UnsetType | None = UNSET,
        transaction_type: str | UnsetType | None = UNSET,
        edi_envelope_id: str | UnsetType | None = UNSET,
        as2_connection_id: str | UnsetType | None = UNSET,
        sftp_connection_id: str | UnsetType | None = UNSET,
        connection_type: EdiConnectionType | UnsetType | None = UNSET,
        active: bool | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[OutboundRoute, EdiRoutingError]:
        """Atomically update outbound route attributes, envelope link, and transport destination."""
        next_destination = self.destination
        has_dest_update = any(
            not isinstance(v, UnsetType)
            for v in (as2_connection_id, sftp_connection_id, connection_type)
        )
        if has_dest_update:
            dest_res = RouteDestination.from_targets(
                as2_connection_id=resolve_unset(as2_connection_id, self.as2_connection_id),
                sftp_connection_id=resolve_unset(sftp_connection_id, self.sftp_connection_id),
                connection_type=resolve_unset(connection_type, None),
                destination_name=self.destination_name,
            )
            if dest_res.is_err:
                return Result.fail(dest_res.unwrap_err())
            next_destination = dest_res.unwrap()

        next_tp = trim(resolve_unset(trading_partner_id, self.trading_partner_id))
        if not next_tp:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="trading_partner_id cannot be blank.",
                )
            )

        updated_partner_account_id = trim(
            resolve_unset(partner_account_id, self.partner_account_id)
        )
        next_name = resolve_unset(name, self.name)
        next_txn_type = _normalize_transaction_type(
            resolve_unset(transaction_type, self.transaction_type)
        )
        next_envelope_id = trim(resolve_unset(edi_envelope_id, self.edi_envelope_id))
        next_active = resolve_unset(active, self.active)

        if (
            next_destination,
            next_name,
            next_tp,
            updated_partner_account_id,
            next_txn_type,
            next_envelope_id,
            next_active,
        ) == (
            self.destination,
            self.name,
            self.trading_partner_id,
            self.partner_account_id,
            self.transaction_type,
            self.edi_envelope_id,
            self.active,
        ):
            return Result.ok(self)

        self.destination = next_destination
        self.name = next_name
        self.trading_partner_id = next_tp
        self.partner_account_id = updated_partner_account_id
        self.transaction_type = next_txn_type
        self.edi_envelope_id = next_envelope_id
        self.active = next_active

        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_outbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(
        self, idempotency_key: str | None = None
    ) -> Result[OutboundRoute, EdiRoutingError]:
        """Mark the outbound route as deleted and emit its deletion provisioning event."""
        self.active = False
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_outbound_route_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)


def _pick_outbound_route_for_scope(
    scoped: Sequence[OutboundRoute], norm_txn: str | None
) -> OutboundRoute | None:
    if not scoped:
        return None
    if norm_txn and norm_txn != WILDCARD_TRANSACTION_TYPE:
        exact = next((r for r in scoped if r.transaction_type == norm_txn), None)
        if exact is not None:
            return exact
    wildcard = next((r for r in scoped if r.transaction_type == WILDCARD_TRANSACTION_TYPE), None)
    if wildcard is not None:
        return wildcard
    return scoped[0] if not norm_txn else None


def select_outbound_route(
    routes: Sequence[OutboundRoute],
    *,
    transaction_type: str | None = None,
    partner_account_id: str | None = None,
) -> OutboundRoute | None:
    """Deterministic 4-tier outbound route precedence shared by CP, DP, and fakes.

    Tiers:
      1. Account-specific (`partner_account_id`) + exact `transaction_type`
      2. Account-specific (`partner_account_id`) + wildcard `*`
      3. Partner-wide (`partner_account_id is None`) + exact `transaction_type`
      4. Partner-wide (`partner_account_id is None`) + wildcard `*`
    """
    active_routes = [r for r in routes if r.active]
    if not active_routes:
        return None

    trimmed_txn = trim(transaction_type)
    norm_txn = trimmed_txn.upper() if trimmed_txn else None
    norm_account = trim(partner_account_id)

    if norm_account is not None:
        account_routes = [r for r in active_routes if r.partner_account_id == norm_account]
        picked = _pick_outbound_route_for_scope(account_routes, norm_txn)
        if picked is not None:
            return picked

    partner_wide_routes = [r for r in active_routes if r.partner_account_id is None]
    picked = _pick_outbound_route_for_scope(partner_wide_routes, norm_txn)
    if picked is not None:
        return picked
    return active_routes[0] if (not norm_txn and norm_account is None) else None
