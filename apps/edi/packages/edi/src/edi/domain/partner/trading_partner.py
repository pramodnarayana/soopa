"""Protocol-Agnostic TradingPartner Behavioral Aggregate Root."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType, resolve_unset
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id, trim

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiEventType, FunctionalAckMode, coerce_functional_ack_mode
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiPartnerError
from edi.domain.partner.enums import TradingPartnerStatus

__all__ = ["TradingPartner"]


def _parse_partner_ack_mode(
    value: str | FunctionalAckMode | None,
) -> Result[FunctionalAckMode, EdiPartnerError]:
    if value is None:
        return Result.ok(FunctionalAckMode.NONE)
    if isinstance(value, str) and not value.strip():
        return Result.ok(FunctionalAckMode.NONE)
    parsed = coerce_functional_ack_mode(value)
    if parsed is None:
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=(
                    f"Invalid functional_ack_mode '{value}'. Expected 'NONE', 'ON_ACCEPT', or 'ALWAYS'."
                ),
                details={"functional_ack_mode": value},
            )
        )
    return Result.ok(parsed)


@dataclass(kw_only=True, eq=False)
class TradingPartner(AggregateRoot):
    """Protocol-agnostic external company identity (zero AS2/SFTP or ISA/GS transport fields).

    Transport channels (`As2Connection`, `SftpConnection`), accounts (`PartnerAccount`),
    EDI envelopes (`EdiEnvelope`), and routing rules (`InboundRoute`, `OutboundRoute`)
    attach 1:N to this entity.
    """

    ID_PREFIX = DomainIdPrefix.EDI_TRADING_PARTNER.value

    id: str
    tenant_id: str
    name: str
    status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE
    contact_name: str | None = None
    contact_email: str | None = None
    functional_ack_mode: FunctionalAckMode = FunctionalAckMode.NONE
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        name: str,
        id: str | None = None,
        contact_name: str | None = None,
        contact_email: str | None = None,
        status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE,
        functional_ack_mode: str | FunctionalAckMode | None = None,
        idempotency_key: str | None = None,
    ) -> Result[TradingPartner, EdiPartnerError]:
        """Create a protocol-agnostic TradingPartner aggregate."""
        if not tenant_id or not tenant_id.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="tenant_id must be a non-empty string.",
                )
            )
        normalized_name = name.strip() if name else ""
        if not normalized_name:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Trading partner name must be non-empty.",
                )
            )

        ack_res = _parse_partner_ack_mode(functional_ack_mode)
        if ack_res.is_err:
            return Result.fail(ack_res.unwrap_err())

        partner_id = id or cls.new_id()
        now = datetime.now(UTC)
        partner = cls(
            id=partner_id,
            tenant_id=tenant_id.strip(),
            name=normalized_name,
            status=status,
            contact_name=trim(contact_name),
            contact_email=trim(contact_email),
            functional_ack_mode=ack_res.unwrap(),
            created_at=now,
            updated_at=now,
        )
        partner.add_domain_event(
            ProvisioningEvent(
                tenant_id=partner.tenant_id,
                event_type=EdiEventType.edi_trading_partner_created,
                resource_id=partner_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(partner)

    def update(
        self,
        *,
        name: str | None | UnsetType = UNSET,
        status: TradingPartnerStatus | UnsetType = UNSET,
        contact_name: str | None | UnsetType = UNSET,
        contact_email: str | None | UnsetType = UNSET,
        functional_ack_mode: str | FunctionalAckMode | UnsetType | None = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[TradingPartner, EdiPartnerError]:
        """Update TradingPartner business metadata and record provisioning event."""
        raw_name = resolve_unset(name, self.name)
        if not raw_name or not raw_name.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Trading partner name must be non-empty.",
                )
            )
        next_name = raw_name.strip()
        next_status = resolve_unset(status, self.status)
        next_contact_name = (
            self.contact_name if isinstance(contact_name, UnsetType) else trim(contact_name)
        )
        next_contact_email = (
            self.contact_email if isinstance(contact_email, UnsetType) else trim(contact_email)
        )

        next_ack_mode = self.functional_ack_mode
        if not isinstance(functional_ack_mode, UnsetType):
            ack_res = _parse_partner_ack_mode(functional_ack_mode)
            if ack_res.is_err:
                return Result.fail(ack_res.unwrap_err())
            next_ack_mode = ack_res.unwrap()

        if (
            next_name,
            next_status,
            next_contact_name,
            next_contact_email,
            next_ack_mode,
        ) == (
            self.name,
            self.status,
            self.contact_name,
            self.contact_email,
            self.functional_ack_mode,
        ):
            return Result.ok(self)

        self.name = next_name
        self.status = next_status
        self.contact_name = next_contact_name
        self.contact_email = next_contact_email
        self.functional_ack_mode = next_ack_mode
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_trading_partner_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(self, idempotency_key: str | None = None) -> None:
        """Record deletion provisioning event prior to persistence delete."""
        self.deleted_at = datetime.now(UTC)
        self.updated_at = self.deleted_at
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_trading_partner_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
