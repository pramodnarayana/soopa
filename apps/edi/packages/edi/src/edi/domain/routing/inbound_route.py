"""Inbound Route Behavioral Aggregate Root."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, JsonValue, UnsetType, resolve_unset
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id, trim

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiEventType, coerce_functional_ack_mode
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiRoutingError
from edi.domain.routing.content_match_rule import ContentMatchRule, parse_content_match_rule
from edi.domain.routing.destination import RouteDestination
from edi.domain.routing.enums import (
    EdiConnectionType,
    EdiDirection,
    FunctionalAckMode,
    OutboundRouteType,
    ProcessingMode,
    WebhookPayloadFormat,
)

__all__ = ["InboundRoute"]


def _parse_webhook_payload_format(
    value: str | WebhookPayloadFormat | None,
) -> Result[WebhookPayloadFormat, EdiRoutingError]:
    if value is None:
        return Result.ok(WebhookPayloadFormat.EDI_JSON)
    if isinstance(value, WebhookPayloadFormat):
        return Result.ok(value)
    cleaned = value.strip().upper()
    if not cleaned:
        return Result.ok(WebhookPayloadFormat.EDI_JSON)
    try:
        return Result.ok(WebhookPayloadFormat(cleaned))
    except ValueError:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=(
                    f"Invalid webhook_payload_format '{value}'. "
                    "Expected 'EDI_JSON' or 'BUSINESS_JSON'."
                ),
                details={"webhook_payload_format": value},
            )
        )


def _parse_optional_ack_and_payload_format(
    ack_value: str | FunctionalAckMode | None,
    format_value: str | WebhookPayloadFormat | None,
) -> Result[tuple[FunctionalAckMode | None, WebhookPayloadFormat], EdiRoutingError]:
    resolved_ack: FunctionalAckMode | None = None
    ack_res = _parse_optional_ack_mode(ack_value)
    if ack_res is not None:
        if ack_res.is_err:
            return Result.fail(ack_res.unwrap_err())
        resolved_ack = ack_res.unwrap()

    fmt_res = _parse_webhook_payload_format(format_value)
    if fmt_res.is_err:
        return Result.fail(fmt_res.unwrap_err())

    return Result.ok((resolved_ack, fmt_res.unwrap()))


def _parse_optional_ack_mode(
    value: str | FunctionalAckMode | None,
) -> Result[FunctionalAckMode, EdiRoutingError] | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    parsed = coerce_functional_ack_mode(value)
    if parsed is not None:
        return Result.ok(parsed)
    return Result.fail(
        EdiRoutingError(
            code=EdiErrorCode.VALIDATION_FAILED,
            message=(
                f"Invalid functional_ack_mode '{value}'. Expected None (inherit), 'NONE', 'ON_ACCEPT', or 'ALWAYS'."
            ),
            details={"functional_ack_mode": value},
        )
    )


def _validate_matching_criteria(
    *,
    trading_partner_id: str | None,
    isa_sender_id: str | None,
    isa_receiver_id: str | None,
) -> Result[str, EdiRoutingError]:
    """Enforce Clean V1 InboundRoute invariants: required TradingPartner and paired ISA headers."""
    norm_partner = trim(trading_partner_id)
    if not norm_partner:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.INVALID_MATCHING_CRITERIA,
                message="Inbound route requires a valid trading_partner_id.",
                details={"trading_partner_id": trading_partner_id},
            )
        )

    has_isa_sender = bool(isa_sender_id and isa_sender_id.strip())
    has_isa_receiver = bool(isa_receiver_id and isa_receiver_id.strip())
    if has_isa_sender != has_isa_receiver:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.INVALID_MATCHING_CRITERIA,
                message="isa_sender_id and isa_receiver_id must either both be set or both be omitted.",
                details={
                    "isa_sender_id": isa_sender_id,
                    "isa_receiver_id": isa_receiver_id,
                },
            )
        )

    return Result.ok(norm_partner)


@dataclass(kw_only=True, eq=False)
class InboundRoute(AggregateRoot):
    """Behavioral Aggregate Root governing tenant-scoped Inbound EDI Route matching and dispatch."""

    ID_PREFIX = DomainIdPrefix.EDI_INBOUND_ROUTE.value

    id: str
    tenant_id: str
    trading_partner_id: str
    name: str | None = None
    isa_sender_id: str | None = None
    isa_receiver_id: str | None = None
    active: bool
    created_at: datetime
    updated_at: datetime
    partner_account_id: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    transaction_type: str | None = None
    content_match_rule: ContentMatchRule | None = None
    processing_mode: ProcessingMode | None = None
    direction: EdiDirection = EdiDirection.INBOUND
    destination: RouteDestination | None = None
    functional_ack_mode: FunctionalAckMode | None = None
    webhook_payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON

    def __init__(
        self,
        *,
        id: str,
        tenant_id: str,
        trading_partner_id: str,
        name: str | None = None,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        active: bool,
        created_at: datetime,
        updated_at: datetime,
        partner_account_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
        content_match_rule: ContentMatchRule | None = None,
        processing_mode: ProcessingMode | None = None,
        direction: EdiDirection = EdiDirection.INBOUND,
        destination: RouteDestination | None = None,
        webhook_id: str | None = None,
        as2_connection_id: str | None = None,
        sftp_connection_id: str | None = None,
        connection_type: EdiConnectionType | None = None,
        destination_name: str | None = None,
        functional_ack_mode: FunctionalAckMode | str | None = None,
        webhook_payload_format: WebhookPayloadFormat | str | None = None,
    ) -> None:
        super().__init__()
        self.id = id
        self.tenant_id = tenant_id
        self.trading_partner_id = trading_partner_id
        self.name = name
        self.isa_sender_id = isa_sender_id
        self.isa_receiver_id = isa_receiver_id
        self.active = active
        self.created_at = created_at
        self.updated_at = updated_at
        self.partner_account_id = trim(partner_account_id)
        self.gs_sender_id = gs_sender_id
        self.gs_receiver_id = gs_receiver_id
        self.transaction_type = transaction_type
        self.content_match_rule = content_match_rule
        self.processing_mode = processing_mode
        self.direction = direction
        if functional_ack_mode is None:
            self.functional_ack_mode = None
        elif isinstance(functional_ack_mode, FunctionalAckMode):
            self.functional_ack_mode = functional_ack_mode
        else:
            cleaned_ack = functional_ack_mode.strip().upper()
            self.functional_ack_mode = FunctionalAckMode(cleaned_ack) if cleaned_ack else None
        if webhook_payload_format is None:
            self.webhook_payload_format = WebhookPayloadFormat.EDI_JSON
        elif isinstance(webhook_payload_format, WebhookPayloadFormat):
            self.webhook_payload_format = webhook_payload_format
        else:
            cleaned_fmt = webhook_payload_format.strip().upper()
            self.webhook_payload_format = (
                WebhookPayloadFormat(cleaned_fmt) if cleaned_fmt else WebhookPayloadFormat.EDI_JSON
            )

        if destination is not None:
            self.destination = destination
        else:
            self.destination = RouteDestination.from_optional(
                webhook_id=webhook_id,
                as2_connection_id=as2_connection_id,
                sftp_connection_id=sftp_connection_id,
                connection_type=connection_type,
                destination_name=destination_name,
            )

    @property
    def webhook_id(self) -> str | None:
        if self.destination and self.destination.target_type == OutboundRouteType.WEBHOOK:
            return self.destination.target_id
        return None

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
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        id: str | None = None,
        name: str | None = None,
        partner_account_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
        content_match_rule: ContentMatchRule | Mapping[str, JsonValue] | None = None,
        processing_mode: ProcessingMode | None = None,
        destination: RouteDestination | None = None,
        webhook_id: str | None = None,
        as2_connection_id: str | None = None,
        sftp_connection_id: str | None = None,
        connection_type: EdiConnectionType | None = None,
        destination_name: str | None = None,
        functional_ack_mode: str | FunctionalAckMode | None = None,
        webhook_payload_format: str | WebhookPayloadFormat | None = None,
        active: bool = False,
        idempotency_key: str | None = None,
    ) -> Result[InboundRoute, EdiRoutingError]:
        """Create a new Inbound Route aggregate enforcing partner ownership, ISA pairing & destination invariants."""
        norm_account = trim(partner_account_id)
        norm_sender = trim(isa_sender_id)
        norm_receiver = trim(isa_receiver_id)

        criteria_res = _validate_matching_criteria(
            trading_partner_id=trading_partner_id,
            isa_sender_id=norm_sender,
            isa_receiver_id=norm_receiver,
        )
        if criteria_res.is_err:
            return Result.fail(criteria_res.unwrap_err())
        norm_tp = criteria_res.unwrap()

        parsed_rule: ContentMatchRule | None = None
        if content_match_rule is not None:
            rule_res = parse_content_match_rule(content_match_rule)
            if rule_res.is_err:
                err = rule_res.unwrap_err()
                return Result.fail(
                    EdiRoutingError(
                        code=err.code,
                        message=err.message,
                        details=dict(err.details),
                    )
                )
            parsed_rule = rule_res.value

        if processing_mode == ProcessingMode.PASSTHROUGH and parsed_rule is not None:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.INVALID_CONTENT_MATCH_RULE,
                    message=(
                        "PASSTHROUGH inbound routes cannot use a content_match_rule because "
                        "passthrough payloads are not parsed into JSON."
                    ),
                )
            )

        resolved_dest = destination
        if resolved_dest is None:
            dest_res = RouteDestination.from_targets(
                webhook_id=webhook_id,
                as2_connection_id=as2_connection_id,
                sftp_connection_id=sftp_connection_id,
                connection_type=connection_type,
                destination_name=destination_name,
            )
            if dest_res.is_err:
                if (
                    dest_res.unwrap_err().code
                    == EdiErrorCode.INVALID_DESTINATION_MUTUAL_EXCLUSIVITY
                ):
                    return Result.fail(dest_res.unwrap_err())
                resolved_dest = None
            else:
                resolved_dest = dest_res.unwrap()

        ack_fmt_res = _parse_optional_ack_and_payload_format(
            functional_ack_mode, webhook_payload_format
        )
        if ack_fmt_res.is_err:
            return Result.fail(ack_fmt_res.unwrap_err())
        resolved_ack_mode, resolved_webhook_payload_format = ack_fmt_res.unwrap()

        route_id = id or cls.new_id()
        now = datetime.now(UTC)

        route = cls(
            id=route_id,
            tenant_id=tenant_id,
            name=name,
            isa_sender_id=norm_sender,
            isa_receiver_id=norm_receiver,
            active=active,
            created_at=now,
            updated_at=now,
            trading_partner_id=norm_tp,
            partner_account_id=norm_account,
            gs_sender_id=trim(gs_sender_id),
            gs_receiver_id=trim(gs_receiver_id),
            transaction_type=trim(transaction_type),
            content_match_rule=parsed_rule,
            processing_mode=processing_mode,
            direction=EdiDirection.INBOUND,
            destination=resolved_dest,
            functional_ack_mode=resolved_ack_mode,
            webhook_payload_format=resolved_webhook_payload_format,
        )

        route.add_domain_event(
            ProvisioningEvent(
                tenant_id=tenant_id,
                event_type=EdiEventType.edi_inbound_route_created,
                resource_id=route_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(route)

    def bind_destination(
        self,
        destination: RouteDestination | None = None,
        *,
        webhook_id: str | None = None,
        as2_connection_id: str | None = None,
        sftp_connection_id: str | None = None,
        connection_type: EdiConnectionType | None = None,
        destination_name: str | None = None,
        idempotency_key: str | None = None,
    ) -> Result[InboundRoute, EdiRoutingError]:
        """Atomically switch destination target ensuring mutual exclusivity via Value Object."""
        if destination is not None:
            self.destination = destination
        else:
            dest_res = RouteDestination.from_targets(
                webhook_id=webhook_id,
                as2_connection_id=as2_connection_id,
                sftp_connection_id=sftp_connection_id,
                connection_type=connection_type,
                destination_name=destination_name,
            )
            if dest_res.is_err:
                return Result.fail(dest_res.unwrap_err())
            self.destination = dest_res.unwrap()

        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_inbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def activate(self, idempotency_key: str | None = None) -> Result[InboundRoute, EdiRoutingError]:
        """Activate the inbound route."""
        if self.active:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.ROUTE_ALREADY_ACTIVE,
                    message=f"Inbound route '{self.id}' is already active.",
                    details={"route_id": self.id},
                )
            )
        self.active = True
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_inbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def deactivate(
        self, idempotency_key: str | None = None
    ) -> Result[InboundRoute, EdiRoutingError]:
        """Deactivate the inbound route."""
        if not self.active:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.ROUTE_ALREADY_INACTIVE,
                    message=f"Inbound route '{self.id}' is already inactive.",
                    details={"route_id": self.id},
                )
            )
        self.active = False
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_inbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def _resolve_updated_destination(
        self,
        *,
        webhook_id: str | UnsetType | None,
        as2_connection_id: str | UnsetType | None,
        sftp_connection_id: str | UnsetType | None,
        connection_type: EdiConnectionType | UnsetType | None,
    ) -> Result[RouteDestination | None, EdiRoutingError]:
        has_dest_update = any(
            not isinstance(v, UnsetType)
            for v in (webhook_id, as2_connection_id, sftp_connection_id, connection_type)
        )
        if not has_dest_update:
            return Result.ok(self.destination)

        dest_res = RouteDestination.from_targets(
            webhook_id=resolve_unset(webhook_id, self.webhook_id),
            as2_connection_id=resolve_unset(as2_connection_id, self.as2_connection_id),
            sftp_connection_id=resolve_unset(sftp_connection_id, self.sftp_connection_id),
            connection_type=resolve_unset(connection_type, None),
            destination_name=self.destination_name,
        )
        if dest_res.is_err:
            return Result.fail(dest_res.unwrap_err())
        return Result.ok(dest_res.unwrap())

    def update(
        self,
        *,
        isa_sender_id: str | UnsetType | None = UNSET,
        isa_receiver_id: str | UnsetType | None = UNSET,
        gs_sender_id: str | UnsetType | None = UNSET,
        gs_receiver_id: str | UnsetType | None = UNSET,
        transaction_type: str | UnsetType | None = UNSET,
        content_match_rule: ContentMatchRule | Mapping[str, JsonValue] | UnsetType | None = UNSET,
        processing_mode: ProcessingMode | UnsetType | None = UNSET,
        name: str | UnsetType | None = UNSET,
        trading_partner_id: str | UnsetType | None = UNSET,
        partner_account_id: str | UnsetType | None = UNSET,
        webhook_id: str | UnsetType | None = UNSET,
        as2_connection_id: str | UnsetType | None = UNSET,
        sftp_connection_id: str | UnsetType | None = UNSET,
        connection_type: EdiConnectionType | UnsetType | None = UNSET,
        functional_ack_mode: str | FunctionalAckMode | UnsetType | None = UNSET,
        webhook_payload_format: str | WebhookPayloadFormat | UnsetType | None = UNSET,
        active: bool | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[InboundRoute, EdiRoutingError]:
        """Atomically validate and apply inbound route updates, emitting a single ProvisioningEvent."""
        next_isa_sender_id = trim(resolve_unset(isa_sender_id, self.isa_sender_id))
        next_isa_receiver_id = trim(resolve_unset(isa_receiver_id, self.isa_receiver_id))
        next_trading_partner_id = trim(resolve_unset(trading_partner_id, self.trading_partner_id))
        updated_partner_account_id = trim(
            resolve_unset(partner_account_id, self.partner_account_id)
        )
        criteria_res = _validate_matching_criteria(
            trading_partner_id=next_trading_partner_id,
            isa_sender_id=next_isa_sender_id,
            isa_receiver_id=next_isa_receiver_id,
        )
        if criteria_res.is_err:
            return Result.fail(criteria_res.unwrap_err())
        validated_trading_partner_id = criteria_res.unwrap()

        dest_res = self._resolve_updated_destination(
            webhook_id=webhook_id,
            as2_connection_id=as2_connection_id,
            sftp_connection_id=sftp_connection_id,
            connection_type=connection_type,
        )
        if dest_res.is_err:
            return Result.fail(dest_res.unwrap_err())

        next_destination = dest_res.unwrap()
        next_gs_sender_id = trim(resolve_unset(gs_sender_id, self.gs_sender_id))
        next_gs_receiver_id = trim(resolve_unset(gs_receiver_id, self.gs_receiver_id))
        next_transaction_type = trim(resolve_unset(transaction_type, self.transaction_type))
        next_processing_mode = resolve_unset(processing_mode, self.processing_mode)
        next_name = resolve_unset(name, self.name)
        next_active = resolve_unset(active, self.active)

        if isinstance(content_match_rule, UnsetType):
            updated_content_rule = self.content_match_rule
        elif content_match_rule is None:
            updated_content_rule = None
        else:
            rule_res = parse_content_match_rule(content_match_rule)
            if rule_res.is_err:
                err = rule_res.unwrap_err()
                return Result.fail(
                    EdiRoutingError(
                        code=err.code,
                        message=err.message,
                        details=dict(err.details),
                    )
                )
            updated_content_rule = rule_res.value

        if next_processing_mode == ProcessingMode.PASSTHROUGH and updated_content_rule is not None:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.INVALID_CONTENT_MATCH_RULE,
                    message=(
                        "PASSTHROUGH inbound routes cannot use a content_match_rule because "
                        "passthrough payloads are not parsed into JSON."
                    ),
                )
            )

        ack_fmt_res = _parse_optional_ack_and_payload_format(
            resolve_unset(functional_ack_mode, self.functional_ack_mode),
            resolve_unset(webhook_payload_format, self.webhook_payload_format),
        )
        if ack_fmt_res.is_err:
            return Result.fail(ack_fmt_res.unwrap_err())
        next_ack_mode, next_webhook_payload_format = ack_fmt_res.unwrap()

        if (
            next_destination,
            next_isa_sender_id,
            next_isa_receiver_id,
            next_gs_sender_id,
            next_gs_receiver_id,
            next_transaction_type,
            updated_content_rule,
            next_processing_mode,
            next_name,
            validated_trading_partner_id,
            updated_partner_account_id,
            next_ack_mode,
            next_webhook_payload_format,
            next_active,
        ) == (
            self.destination,
            self.isa_sender_id,
            self.isa_receiver_id,
            self.gs_sender_id,
            self.gs_receiver_id,
            self.transaction_type,
            self.content_match_rule,
            self.processing_mode,
            self.name,
            self.trading_partner_id,
            self.partner_account_id,
            self.functional_ack_mode,
            self.webhook_payload_format,
            self.active,
        ):
            return Result.ok(self)

        self.destination = next_destination
        self.isa_sender_id = next_isa_sender_id
        self.isa_receiver_id = next_isa_receiver_id
        self.gs_sender_id = next_gs_sender_id
        self.gs_receiver_id = next_gs_receiver_id
        self.transaction_type = next_transaction_type
        self.content_match_rule = updated_content_rule
        self.processing_mode = next_processing_mode
        self.name = next_name
        self.trading_partner_id = validated_trading_partner_id
        self.partner_account_id = updated_partner_account_id
        self.functional_ack_mode = next_ack_mode
        self.webhook_payload_format = next_webhook_payload_format
        self.active = next_active

        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_inbound_route_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(
        self, idempotency_key: str | None = None
    ) -> Result[InboundRoute, EdiRoutingError]:
        """Mark the inbound route as deleted and emit its deletion provisioning event."""
        self.active = False
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_inbound_route_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)
