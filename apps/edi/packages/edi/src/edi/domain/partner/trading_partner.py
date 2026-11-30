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
from edi.domain.enums import EdiEventType
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiPartnerError
from edi.domain.partner.enums import TradingPartnerStatus

__all__ = ["TradingPartner"]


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

        partner_id = id or cls.new_id()
        now = datetime.now(UTC)
        partner = cls(
            id=partner_id,
            tenant_id=tenant_id.strip(),
            name=normalized_name,
            status=status,
            contact_name=trim(contact_name),
            contact_email=trim(contact_email),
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
        name: str | UnsetType = UNSET,
        status: TradingPartnerStatus | UnsetType = UNSET,
        contact_name: str | None | UnsetType = UNSET,
        contact_email: str | None | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[TradingPartner, EdiPartnerError]:
        """Update TradingPartner business metadata and record provisioning event."""
        next_name = resolve_unset(name, self.name)
        if not next_name or not next_name.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Trading partner name must be non-empty.",
                )
            )

        self.name = next_name.strip()
        self.status = resolve_unset(status, self.status)
        if not isinstance(contact_name, UnsetType):
            self.contact_name = trim(contact_name)
        if not isinstance(contact_email, UnsetType):
            self.contact_email = trim(contact_email)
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
