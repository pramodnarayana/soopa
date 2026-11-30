"""In-memory Control Plane test fakes matching the V1 Self-Service EDI & AS2 Ports."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime

from database.exceptions import DuplicateEntityError
from database.outbox_serializer import serialize_domain_event
from identity.domain.identity_context import PLATFORM_TENANT_ID
from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.types import JsonValue
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id

from edi.domain.authorization.tenant import TenantFeatureFlags, TenantSummary
from edi.domain.events import OutboxEvent
from edi.domain.exceptions import IdempotencyConflictError
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment, TradingPartnerStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolution,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute, select_outbound_route
from edi.domain.routing.webhook import Webhook
from edi.ports.outbound.tenant_repository import TenantRepositoryPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantRoutingInfo


class FakeOutboxBase:
    """Shared outbox store across repositories within a UoW to accumulate events."""

    def __init__(self) -> None:
        self.outbox_events: list[OutboxEvent] = []
        self.reservations: dict[str, OutboxEvent] = {}

    def append(self, event: OutboxEvent) -> None:
        if event.idempotency_key and event.idempotency_key in self.reservations:
            reserved = self.reservations.pop(event.idempotency_key)
            base_payload = reserved.payload if isinstance(reserved.payload, dict) else {}
            next_payload = event.payload if isinstance(event.payload, dict) else {}
            event = OutboxEvent(
                id=reserved.id,
                tenant_id=event.tenant_id,
                event_type=event.event_type,
                payload={**base_payload, **next_payload},
                idempotency_key=event.idempotency_key,
            )
        self.outbox_events.append(event)


def _flush_aggregate_events(
    outbox: FakeOutboxBase, aggregate: AggregateRoot
) -> list[EventEnvelope]:
    for event in aggregate.domain_events:
        outbox.append(
            OutboxEvent(
                id=generate_id(SystemIdPrefix.GENERIC),
                tenant_id=str(event.get_routing_tenant_id() or PLATFORM_TENANT_ID),
                event_type=str(event.event_name),
                payload=serialize_domain_event(event),
                idempotency_key=event.idempotency_key,
            )
        )
    aggregate.clear_domain_events()
    return []


class FakeLocalAs2ProfileRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.profiles: dict[str, LocalAs2Profile] = {}
        self.outbox = outbox
        self._connections_repo: FakeAs2ConnectionRepository | None = None

    async def save(self, profile: LocalAs2Profile) -> None:
        for existing in self.profiles.values():
            if existing.id == profile.id:
                continue
            if existing.tenant_id == profile.tenant_id and existing.as2_id == profile.as2_id:
                raise DuplicateEntityError(f"Duplicate as2_id {profile.as2_id}")
            if (
                profile.is_default
                and existing.is_default
                and existing.tenant_id == profile.tenant_id
                and existing.environment == profile.environment
            ):
                raise DuplicateEntityError("Duplicate default profile for environment")
        self.profiles[profile.id] = profile
        _flush_aggregate_events(self.outbox, profile)

    async def get_by_id(self, tenant_id: str, profile_id: str) -> LocalAs2Profile | None:
        p = self.profiles.get(profile_id)
        return p if p and p.tenant_id == tenant_id else None

    async def get_by_as2_id(self, tenant_id: str, as2_id: str) -> LocalAs2Profile | None:
        return next(
            (p for p in self.profiles.values() if p.tenant_id == tenant_id and p.as2_id == as2_id),
            None,
        )

    async def get_default(
        self,
        tenant_id: str,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
    ) -> LocalAs2Profile | None:
        return next(
            (
                p
                for p in self.profiles.values()
                if p.tenant_id == tenant_id and p.environment == environment and p.is_default
            ),
            None,
        )

    async def list_profiles(self, tenant_id: str) -> Sequence[LocalAs2Profile]:
        return [p for p in self.profiles.values() if p.tenant_id == tenant_id]

    async def delete(self, profile: LocalAs2Profile) -> None:
        self.profiles.pop(profile.id, None)
        _flush_aggregate_events(self.outbox, profile)

    async def is_referenced_by_connections(self, tenant_id: str, profile_id: str) -> bool:
        if self._connections_repo is None:
            return False
        return any(
            c.tenant_id == tenant_id and c.local_profile_id == profile_id
            for c in self._connections_repo.connections.values()
        )


class FakeTradingPartnerRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.partners: dict[str, TradingPartner] = {}
        self.outbox = outbox
        self._as2_repo: FakeAs2ConnectionRepository | None = None
        self._sftp_repo: FakeSftpConnectionRepository | None = None
        self._inbound_repo: FakeInboundRouteRepository | None = None
        self._outbound_repo: FakeOutboundRouteRepository | None = None
        self._edi_envelopes_repo: FakeEdiEnvelopeRepository | None = None
        self._partner_accounts_repo: FakePartnerAccountRepository | None = None

    async def save(self, partner: TradingPartner) -> None:
        for existing in self.partners.values():
            if (
                existing.id != partner.id
                and existing.deleted_at is None
                and existing.tenant_id == partner.tenant_id
                and existing.name.strip().lower() == partner.name.strip().lower()
            ):
                raise DuplicateEntityError(f"Duplicate trading partner name {partner.name}")
        self.partners[partner.id] = partner
        _flush_aggregate_events(self.outbox, partner)

    async def get_by_id(self, tenant_id: str, partner_id: str) -> TradingPartner | None:
        p = self.partners.get(partner_id)
        return p if p and p.tenant_id == tenant_id and p.deleted_at is None else None

    async def get_by_name(self, tenant_id: str, name: str) -> TradingPartner | None:
        norm = name.strip().lower()
        return next(
            (
                p
                for p in self.partners.values()
                if p.tenant_id == tenant_id
                and p.name.strip().lower() == norm
                and p.deleted_at is None
            ),
            None,
        )

    async def list_partners(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[TradingPartner]:
        items = [
            p for p in self.partners.values() if p.tenant_id == tenant_id and p.deleted_at is None
        ]
        return items[offset : offset + limit]

    async def delete(self, partner: TradingPartner) -> None:
        if partner.id in self.partners:
            self.partners[partner.id].deleted_at = datetime.now(UTC)
        _flush_aggregate_events(self.outbox, partner)

    async def has_active_dependencies(self, tenant_id: str, partner_id: str) -> bool:
        if self._as2_repo and any(
            c.tenant_id == tenant_id and c.trading_partner_id == partner_id
            for c in self._as2_repo.connections.values()
        ):
            return True
        if self._sftp_repo and any(
            c.tenant_id == tenant_id and c.trading_partner_id == partner_id and c.deleted_at is None
            for c in self._sftp_repo.connections.values()
        ):
            return True
        if self._inbound_repo and any(
            r.tenant_id == tenant_id and r.trading_partner_id == partner_id
            for r in self._inbound_repo.inbound_routes.values()
        ):
            return True
        if self._edi_envelopes_repo and any(
            e.tenant_id == tenant_id and e.trading_partner_id == partner_id
            for e in self._edi_envelopes_repo._envelopes.values()
        ):
            return True
        if self._partner_accounts_repo and any(
            a.tenant_id == tenant_id and a.trading_partner_id == partner_id and a.deleted_at is None
            for a in self._partner_accounts_repo.accounts.values()
        ):
            return True
        return bool(
            self._outbound_repo
            and any(
                r.tenant_id == tenant_id and r.trading_partner_id == partner_id
                for r in self._outbound_repo.outbound_routes.values()
            )
        )


class FakePartnerAccountRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.accounts: dict[str, PartnerAccount] = {}
        self.outbox = outbox
        self._inbound_repo: FakeInboundRouteRepository | None = None
        self._outbound_repo: FakeOutboundRouteRepository | None = None

    async def save(self, account: PartnerAccount) -> None:
        norm_account_id = account.account_id.strip().lower()
        for existing in self.accounts.values():
            if existing.id == account.id or existing.deleted_at is not None:
                continue
            if (
                existing.tenant_id == account.tenant_id
                and existing.account_id.strip().lower() == norm_account_id
            ):
                raise DuplicateEntityError(
                    f"Active partner account with account_id '{account.account_id}' already exists"
                )
        self.accounts[account.id] = account
        _flush_aggregate_events(self.outbox, account)

    async def delete(self, account: PartnerAccount) -> None:
        if account.id in self.accounts:
            self.accounts[account.id].deleted_at = datetime.now(UTC)
        _flush_aggregate_events(self.outbox, account)

    async def get_by_id(self, tenant_id: str, partner_account_id: str) -> PartnerAccount | None:
        acct = self.accounts.get(partner_account_id)
        return acct if acct and acct.tenant_id == tenant_id and acct.deleted_at is None else None

    async def get_by_account_id(self, tenant_id: str, account_id: str) -> PartnerAccount | None:
        norm = account_id.strip().lower()
        return next(
            (
                a
                for a in self.accounts.values()
                if a.tenant_id == tenant_id
                and a.deleted_at is None
                and a.account_id.strip().lower() == norm
            ),
            None,
        )

    async def list_accounts(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[PartnerAccount]:
        return [
            a
            for a in self.accounts.values()
            if a.tenant_id == tenant_id
            and a.deleted_at is None
            and (trading_partner_id is None or a.trading_partner_id == trading_partner_id)
        ]

    async def is_in_use(self, tenant_id: str, partner_account_id: str) -> bool:
        if self._inbound_repo and any(
            r.tenant_id == tenant_id and r.partner_account_id == partner_account_id
            for r in self._inbound_repo.inbound_routes.values()
        ):
            return True
        return bool(
            self._outbound_repo
            and any(
                r.tenant_id == tenant_id and r.partner_account_id == partner_account_id
                for r in self._outbound_repo.outbound_routes.values()
            )
        )


class FakeAs2ConnectionRepository:
    def __init__(
        self,
        outbox: FakeOutboxBase,
        local_profiles: FakeLocalAs2ProfileRepository,
        trading_partners: FakeTradingPartnerRepository | None = None,
    ) -> None:
        self.connections: dict[str, As2Connection] = {}
        self.outbox = outbox
        self._local_profiles = local_profiles
        self._trading_partners = trading_partners
        self._inbound_repo: FakeInboundRouteRepository | None = None
        self._outbound_repo: FakeOutboundRouteRepository | None = None

    async def save(self, connection: As2Connection) -> None:
        for existing in self.connections.values():
            if (
                existing.id != connection.id
                and existing.tenant_id == connection.tenant_id
                and existing.local_profile_id == connection.local_profile_id
                and existing.remote_as2_id == connection.remote_as2_id
            ):
                raise DuplicateEntityError("Duplicate AS2 connection pair")
        self.connections[connection.id] = connection
        _flush_aggregate_events(self.outbox, connection)

    async def get_by_id(self, tenant_id: str, connection_id: str) -> As2Connection | None:
        c = self.connections.get(connection_id)
        return c if c and c.tenant_id == tenant_id else None

    async def get_by_as2_headers(
        self,
        *,
        tenant_id: str,
        local_as2_id: str,
        remote_as2_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        for conn in self.connections.values():
            if conn.tenant_id != tenant_id or not conn.active:
                continue
            if conn.remote_as2_id != remote_as2_id:
                continue
            if self._trading_partners is not None:
                partner = self._trading_partners.partners.get(conn.trading_partner_id)
                if (
                    partner is None
                    or partner.tenant_id != tenant_id
                    or partner.deleted_at is not None
                    or partner.status != TradingPartnerStatus.ACTIVE
                ):
                    continue
            profile = self._local_profiles.profiles.get(conn.local_profile_id)
            if (
                profile is not None
                and profile.tenant_id == tenant_id
                and profile.active
                and profile.as2_id == local_as2_id
            ):
                return (conn, profile)
        return None

    async def get_with_local_profile(
        self, tenant_id: str, connection_id: str
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        conn = await self.get_by_id(tenant_id, connection_id)
        if conn is None:
            return None
        profile = self._local_profiles.profiles.get(conn.local_profile_id)
        if profile is None or profile.tenant_id != tenant_id:
            return None
        return (conn, profile)

    async def list_connections(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[As2Connection]:
        return [
            c
            for c in self.connections.values()
            if c.tenant_id == tenant_id
            and (trading_partner_id is None or c.trading_partner_id == trading_partner_id)
        ]

    async def delete(self, connection: As2Connection) -> None:
        self.connections.pop(connection.id, None)
        _flush_aggregate_events(self.outbox, connection)

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool:
        if self._inbound_repo and any(
            r.tenant_id == tenant_id and r.as2_connection_id == connection_id
            for r in self._inbound_repo.inbound_routes.values()
        ):
            return True
        return bool(
            self._outbound_repo
            and any(
                r.tenant_id == tenant_id and r.as2_connection_id == connection_id
                for r in self._outbound_repo.outbound_routes.values()
            )
        )


class FakeSftpConnectionRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.connections: dict[str, SftpConnection] = {}
        self.outbox = outbox
        self._inbound_repo: FakeInboundRouteRepository | None = None
        self._outbound_repo: FakeOutboundRouteRepository | None = None

    async def save(self, connection: SftpConnection) -> None:
        self.connections[connection.id] = connection
        _flush_aggregate_events(self.outbox, connection)

    async def get_by_id(self, tenant_id: str, connection_id: str) -> SftpConnection | None:
        c = self.connections.get(connection_id)
        return c if c and c.tenant_id == tenant_id and c.deleted_at is None else None

    async def list_connections(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[SftpConnection]:
        return [
            c
            for c in self.connections.values()
            if c.tenant_id == tenant_id
            and c.deleted_at is None
            and (trading_partner_id is None or c.trading_partner_id == trading_partner_id)
        ]

    async def delete(self, connection: SftpConnection) -> None:
        if connection.id in self.connections:
            self.connections[connection.id].deleted_at = datetime.now(UTC)
        _flush_aggregate_events(self.outbox, connection)

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool:
        if self._inbound_repo and any(
            r.tenant_id == tenant_id and r.sftp_connection_id == connection_id
            for r in self._inbound_repo.inbound_routes.values()
        ):
            return True
        return bool(
            self._outbound_repo
            and any(
                r.tenant_id == tenant_id and r.sftp_connection_id == connection_id
                for r in self._outbound_repo.outbound_routes.values()
            )
        )


class FakeInboundRouteRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.inbound_routes: dict[str, InboundRoute] = {}
        self.outbox = outbox

    async def get_inbound_route(
        self,
        isa_sender_id: str | None,
        isa_receiver_id: str | None,
        tenant_id: str,
        transaction_type: str | None = None,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRoute | None:
        resolution = await self.resolve_for_inbound(
            tenant_id,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender_id=isa_sender_id,
            isa_receiver_id=isa_receiver_id,
            gs_sender_id=gs_sender_id,
            gs_receiver_id=gs_receiver_id,
            transaction_type=transaction_type,
            payload=payload,
        )
        if resolution.status != InboundRouteResolutionStatus.ACTIVE or not resolution.route_id:
            return None
        return await self.get_inbound_route_by_id(tenant_id, resolution.route_id)

    async def get_inbound_route_by_id(self, tenant_id: str, route_id: str) -> InboundRoute | None:
        route = self.inbound_routes.get(route_id)
        return route if route and route.tenant_id == tenant_id else None

    async def list_inbound_routes(self, tenant_id: str) -> list[InboundRoute]:
        return [r for r in self.inbound_routes.values() if r.tenant_id == tenant_id]

    async def resolve_for_inbound(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRouteResolution:
        candidates = [
            InboundRouteCandidate(
                route_id=r.id,
                tenant_id=r.tenant_id,
                name=r.name,
                active=r.active,
                trading_partner_id=r.trading_partner_id,
                partner_account_id=r.partner_account_id,
                isa_sender_id=r.isa_sender_id,
                isa_receiver_id=r.isa_receiver_id,
                gs_sender_id=r.gs_sender_id,
                gs_receiver_id=r.gs_receiver_id,
                transaction_type=r.transaction_type,
                content_match_rule=r.content_match_rule,
            )
            for r in self.inbound_routes.values()
            if r.tenant_id == tenant_id
        ]
        return resolve_inbound_route_candidates(
            candidates,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender=isa_sender_id,
            isa_receiver=isa_receiver_id,
            gs_sender=gs_sender_id,
            gs_receiver=gs_receiver_id,
            transaction_type=transaction_type,
            payload=payload,
        )

    async def save(self, aggregate: InboundRoute) -> None:
        self.inbound_routes[aggregate.id] = aggregate
        _flush_aggregate_events(self.outbox, aggregate)

    async def delete(self, aggregate: InboundRoute) -> None:
        self.inbound_routes.pop(aggregate.id, None)
        _flush_aggregate_events(self.outbox, aggregate)


class FakeOutboundRouteRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.outbound_routes: dict[str, OutboundRoute] = {}
        self.outbox = outbox

    async def get_outbound_route(self, tenant_id: str, route_id: str) -> OutboundRoute | None:
        route = self.outbound_routes.get(route_id)
        return route if route and route.tenant_id == tenant_id else None

    async def get_outbound_route_by_trading_partner_id(
        self,
        tenant_id: str,
        trading_partner_id: str,
        *,
        transaction_type: str | None = None,
        partner_account_id: str | None = None,
    ) -> OutboundRoute | None:
        active_routes = [
            r
            for r in self.outbound_routes.values()
            if r.tenant_id == tenant_id and r.trading_partner_id == trading_partner_id and r.active
        ]
        return select_outbound_route(
            active_routes,
            transaction_type=transaction_type,
            partner_account_id=partner_account_id,
        )

    async def list_outbound_routes(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[OutboundRoute]:
        results = [r for r in self.outbound_routes.values() if r.tenant_id == tenant_id]
        return results[offset : offset + limit]

    async def save(self, aggregate: OutboundRoute) -> None:
        if aggregate.active:
            for existing in self.outbound_routes.values():
                if (
                    existing.id != aggregate.id
                    and existing.tenant_id == aggregate.tenant_id
                    and existing.trading_partner_id == aggregate.trading_partner_id
                    and (existing.partner_account_id or "") == (aggregate.partner_account_id or "")
                    and existing.transaction_type == aggregate.transaction_type
                    and existing.active
                ):
                    raise DuplicateEntityError(
                        f"Active outbound route already exists for ({aggregate.trading_partner_id}, {aggregate.partner_account_id or 'shared'}, {aggregate.transaction_type})"
                    )
        self.outbound_routes[aggregate.id] = aggregate
        _flush_aggregate_events(self.outbox, aggregate)

    async def delete(self, aggregate: OutboundRoute) -> None:
        self.outbound_routes.pop(aggregate.id, None)
        _flush_aggregate_events(self.outbox, aggregate)


class FakeWebhookRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.webhooks: dict[str, Webhook] = {}
        self.outbox = outbox

    async def list_webhooks(self, tenant_id: str) -> Sequence[Webhook]:
        return [p for p in self.webhooks.values() if p.tenant_id == tenant_id]

    async def get_webhook(self, tenant_id: str, webhook_id: str) -> Webhook | None:
        p = self.webhooks.get(webhook_id)
        return p if p and p.tenant_id == tenant_id else None

    async def get_webhooks_by_ids(self, tenant_id: str, ids: list[str]) -> dict[str, str]:
        return {
            wid: self.webhooks[wid].name
            for wid in ids
            if wid in self.webhooks and self.webhooks[wid].tenant_id == str(tenant_id)
        }


class FakeControlPlaneOutboxRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self.outbox = outbox

    async def create_reservation(
        self, tenant_id: str, idempotency_key: str, fingerprint: str
    ) -> None:
        if idempotency_key in self.outbox.reservations or any(
            e.idempotency_key == idempotency_key for e in self.outbox.outbox_events
        ):
            raise IdempotencyConflictError() from DuplicateEntityError(
                "Idempotency key already exists"
            )
        self.outbox.reservations[idempotency_key] = OutboxEvent(
            id=f"reservation_{idempotency_key}",
            tenant_id=tenant_id,
            event_type="RESERVATION",
            payload={"fingerprint": fingerprint},
            idempotency_key=idempotency_key,
        )

    async def get_event_by_idempotency_key(self, idempotency_key: str) -> OutboxEvent | None:
        if idempotency_key in self.outbox.reservations:
            return self.outbox.reservations[idempotency_key]
        return next(
            (e for e in self.outbox.outbox_events if e.idempotency_key == idempotency_key), None
        )


class FakeEdiEnvelopeRepository:
    def __init__(self, outbox: FakeOutboxBase) -> None:
        self._envelopes: dict[str, EdiEnvelope] = {}
        self.outbox = outbox
        self._outbound_routes_repo: FakeOutboundRouteRepository | None = None
        self._partner_accounts_repo: FakePartnerAccountRepository | None = None

    async def get_by_id(self, tenant_id: str, envelope_id: str) -> EdiEnvelope | None:
        env = self._envelopes.get(envelope_id)
        return env if env and env.tenant_id == tenant_id else None

    async def list_by_tenant(self, tenant_id: str) -> Sequence[EdiEnvelope]:
        return [e for e in self._envelopes.values() if e.tenant_id == tenant_id]

    async def list_by_partner(
        self, tenant_id: str, trading_partner_id: str
    ) -> Sequence[EdiEnvelope]:
        return [
            e
            for e in self._envelopes.values()
            if e.tenant_id == tenant_id and e.trading_partner_id == trading_partner_id
        ]

    async def is_in_use(self, tenant_id: str, envelope_id: str) -> bool:
        return bool(
            self._outbound_routes_repo is not None
            and any(
                r.tenant_id == tenant_id and r.edi_envelope_id == envelope_id
                for r in self._outbound_routes_repo.outbound_routes.values()
            )
        )

    async def save(self, aggregate: EdiEnvelope) -> None:
        norm_name = aggregate.name.strip().lower()
        for existing in self._envelopes.values():
            if (
                existing.id != aggregate.id
                and existing.tenant_id == aggregate.tenant_id
                and existing.trading_partner_id == aggregate.trading_partner_id
                and existing.name.strip().lower() == norm_name
            ):
                raise DuplicateEntityError(
                    f"Active EDI envelope '{aggregate.name}' already exists for partner '{aggregate.trading_partner_id}'"
                )
        self._envelopes[aggregate.id] = aggregate
        _flush_aggregate_events(self.outbox, aggregate)

    async def delete(self, aggregate: EdiEnvelope) -> None:
        self._envelopes.pop(aggregate.id, None)
        _flush_aggregate_events(self.outbox, aggregate)


class FakeTenantRepository(TenantRepositoryPort):
    def __init__(self) -> None:
        self.flags: dict[str, TenantFeatureFlags] = {}
        self.tenants: dict[str, TenantSummary] = {}

    async def get_tenant_flags(self, tenant_id: str) -> TenantFeatureFlags | None:
        return self.flags.get(tenant_id)

    async def get_tenant(self, tenant_id: str) -> TenantSummary | None:
        return self.tenants.get(tenant_id)


class FakeTenantSlugResolver:
    def __init__(self, tenants: dict[str, TenantRoutingInfo] | None = None) -> None:
        self.by_slug: dict[str, TenantRoutingInfo] = dict(tenants or {})

    def register(self, tenant_id: str, slug: str, status: str = "active") -> None:
        self.by_slug[slug.strip().lower()] = TenantRoutingInfo(
            tenant_id=tenant_id, slug=slug.strip().lower(), status=status
        )

    async def resolve_by_slug(self, slug: str) -> TenantRoutingInfo | None:
        return self.by_slug.get(slug.strip().lower())

    async def get_slug_by_tenant_id(self, tenant_id: str) -> str | None:
        for info in self.by_slug.values():
            if info.tenant_id == tenant_id:
                return info.slug
        return None


class FakeControlPlaneUnitOfWork:
    def __init__(self) -> None:
        outbox = FakeOutboxBase()
        self.local_as2_profiles = FakeLocalAs2ProfileRepository(outbox)
        self.trading_partners = FakeTradingPartnerRepository(outbox)
        self.partner_accounts = FakePartnerAccountRepository(outbox)
        self.as2_connections = FakeAs2ConnectionRepository(
            outbox, self.local_as2_profiles, self.trading_partners
        )
        self.sftp_connections = FakeSftpConnectionRepository(outbox)
        self.inbound_routes = FakeInboundRouteRepository(outbox)
        self.outbound_routes = FakeOutboundRouteRepository(outbox)
        self.control_plane_outbox = FakeControlPlaneOutboxRepository(outbox)
        self.tenants = FakeTenantRepository()
        self.webhooks = FakeWebhookRepository(outbox)
        self.edi_envelopes = FakeEdiEnvelopeRepository(outbox)
        self.outbox = outbox

        # Wire cross-repo dependency checks
        self.edi_envelopes._outbound_routes_repo = self.outbound_routes
        self.edi_envelopes._partner_accounts_repo = self.partner_accounts
        self.partner_accounts._inbound_repo = self.inbound_routes
        self.partner_accounts._outbound_repo = self.outbound_routes
        self.local_as2_profiles._connections_repo = self.as2_connections
        self.trading_partners._as2_repo = self.as2_connections
        self.trading_partners._sftp_repo = self.sftp_connections
        self.trading_partners._inbound_repo = self.inbound_routes
        self.trading_partners._outbound_repo = self.outbound_routes
        self.trading_partners._edi_envelopes_repo = self.edi_envelopes
        self.trading_partners._partner_accounts_repo = self.partner_accounts
        self.as2_connections._inbound_repo = self.inbound_routes
        self.as2_connections._outbound_repo = self.outbound_routes
        self.sftp_connections._inbound_repo = self.inbound_routes
        self.sftp_connections._outbound_repo = self.outbound_routes
        self._post_commit_hooks: list[Callable[[], Awaitable[None]]] = []
        self.committed: bool = False
        self.rolled_back: bool = False

    def add_post_commit_hook(self, hook: Callable[[], Awaitable[None]]) -> None:
        self._post_commit_hooks.append(hook)

    async def __aenter__(self) -> FakeControlPlaneUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: object | None,
    ) -> None:
        pass

    async def commit(self) -> None:
        self.committed = True
        hooks = self._post_commit_hooks
        self._post_commit_hooks = []
        for hook in hooks:
            await hook()

    async def rollback(self) -> None:
        self.rolled_back = True
        self._post_commit_hooks.clear()
