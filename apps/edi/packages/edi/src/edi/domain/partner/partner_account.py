"""PartnerAccount Behavioral Aggregate Root — Pure Agreed TMS Business Identity."""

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
from edi.domain.partner.enums import PartnerAccountStatus

__all__ = ["PartnerAccount"]


def _parse_status(
    value: str | PartnerAccountStatus,
) -> Result[PartnerAccountStatus, EdiPartnerError]:
    if isinstance(value, PartnerAccountStatus):
        return Result.ok(value)
    normalized = value.strip().upper()
    if normalized == PartnerAccountStatus.ACTIVE.value:
        return Result.ok(PartnerAccountStatus.ACTIVE)
    if normalized == PartnerAccountStatus.INACTIVE.value:
        return Result.ok(PartnerAccountStatus.INACTIVE)
    return Result.fail(
        EdiPartnerError(
            code=EdiErrorCode.VALIDATION_FAILED,
            message=f"Unsupported partner account status '{value}'. Expected 'ACTIVE' or 'INACTIVE'.",
            details={"status": value},
        )
    )


@dataclass(kw_only=True, eq=False)
class PartnerAccount(AggregateRoot):
    """Pure business Account identity under a TradingPartner (e.g., Blue Buffalo / bluebuffalo).

    Owns only the agreed business identity exchanged with the customer's TMS. Inbound header
    matching and optional content rules live on `InboundRoute`; outbound wire envelopes live on
    `EdiEnvelope` / `OutboundRoute`.
    """

    ID_PREFIX = DomainIdPrefix.EDI_PARTNER_ACCOUNT.value

    id: str
    tenant_id: str
    trading_partner_id: str
    account_id: str
    name: str
    status: PartnerAccountStatus = PartnerAccountStatus.ACTIVE
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

    def __init__(
        self,
        *,
        id: str,
        tenant_id: str,
        trading_partner_id: str,
        account_id: str,
        name: str,
        status: PartnerAccountStatus = PartnerAccountStatus.ACTIVE,
        created_at: datetime,
        updated_at: datetime,
        deleted_at: datetime | None = None,
    ) -> None:
        super().__init__()
        self.id = id
        self.tenant_id = tenant_id
        self.trading_partner_id = trading_partner_id
        self.account_id = account_id
        self.name = name
        self.status = status
        self.created_at = created_at
        self.updated_at = updated_at
        self.deleted_at = deleted_at

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trading_partner_id: str,
        account_id: str,
        name: str,
        status: str | PartnerAccountStatus = PartnerAccountStatus.ACTIVE,
        id: str | None = None,
        idempotency_key: str | None = None,
    ) -> Result[PartnerAccount, EdiPartnerError]:
        norm_tenant = trim(tenant_id)
        norm_partner = trim(trading_partner_id)
        norm_account_id = trim(account_id)
        norm_name = trim(name)

        if not norm_tenant:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="tenant_id is required.",
                )
            )
        if not norm_partner:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="trading_partner_id is required.",
                )
            )
        if not norm_account_id:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="account_id is required.",
                )
            )
        if not norm_name:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Account name is required.",
                )
            )

        status_res = _parse_status(status)
        if status_res.is_err:
            return Result.fail(status_res.unwrap_err())

        now = datetime.now(UTC)
        record_id = id or cls.new_id()
        account = cls(
            id=record_id,
            tenant_id=norm_tenant,
            trading_partner_id=norm_partner,
            account_id=norm_account_id,
            name=norm_name,
            status=status_res.unwrap(),
            created_at=now,
            updated_at=now,
        )
        account.add_domain_event(
            ProvisioningEvent(
                tenant_id=norm_tenant,
                event_type=EdiEventType.edi_partner_account_created,
                resource_id=record_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(account)

    def update(
        self,
        *,
        account_id: str | UnsetType = UNSET,
        name: str | UnsetType = UNSET,
        status: str | PartnerAccountStatus | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[PartnerAccount, EdiPartnerError]:
        updated_account_id = trim(resolve_unset(account_id, self.account_id))
        updated_name = trim(resolve_unset(name, self.name))
        if not updated_account_id:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="account_id must be non-empty.",
                )
            )
        if not updated_name:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Account name must be non-empty.",
                )
            )

        raw_status = resolve_unset(status, self.status)
        status_res = _parse_status(raw_status)
        if status_res.is_err:
            return Result.fail(status_res.unwrap_err())
        updated_status = status_res.unwrap()

        if (updated_account_id, updated_name, updated_status) == (
            self.account_id,
            self.name,
            self.status,
        ):
            return Result.ok(self)

        self.account_id = updated_account_id
        self.name = updated_name
        self.status = updated_status
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_partner_account_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(self, idempotency_key: str | None = None) -> None:
        """Record soft-deletion state and emit deletion provisioning event."""
        now = datetime.now(UTC)
        self.deleted_at = now
        self.status = PartnerAccountStatus.INACTIVE
        self.updated_at = now
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_partner_account_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
