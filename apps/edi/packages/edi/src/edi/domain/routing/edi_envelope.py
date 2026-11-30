"""EDI Interchange Envelope Behavioral Aggregate Root (ANSI X12 & EDIFACT)."""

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
from edi.domain.exceptions import EdiErrorCode, EdiRoutingError
from edi.domain.routing.enums import EdiEnvelopeStandard, EdiUsageIndicator

__all__ = [
    "EdiEnvelope",
    "EdiEnvelopeHeaders",
]

DEFAULT_X12_VERSION = "005010"
DEFAULT_EDIFACT_VERSION = "D96A"
DEFAULT_EDIFACT_SYNTAX = "UNOA:3"


def _parse_standard(
    value: str | EdiEnvelopeStandard,
) -> Result[EdiEnvelopeStandard, EdiRoutingError]:
    if isinstance(value, EdiEnvelopeStandard):
        return Result.ok(value)
    normalized = value.strip().upper()
    if normalized == EdiEnvelopeStandard.X12.value:
        return Result.ok(EdiEnvelopeStandard.X12)
    if normalized == EdiEnvelopeStandard.EDIFACT.value:
        return Result.ok(EdiEnvelopeStandard.EDIFACT)
    return Result.fail(
        EdiRoutingError(
            code=EdiErrorCode.VALIDATION_FAILED,
            message=f"Unsupported EDI envelope standard '{value}'. Expected 'X12' or 'EDIFACT'.",
            details={"standard": value},
        )
    )


def _parse_usage_indicator(
    value: str | EdiUsageIndicator | None,
) -> Result[EdiUsageIndicator, EdiRoutingError]:
    if value is None:
        return Result.ok(EdiUsageIndicator.PRODUCTION)
    if isinstance(value, EdiUsageIndicator):
        return Result.ok(value)
    normalized = value.strip().upper()
    if normalized == EdiUsageIndicator.PRODUCTION.value:
        return Result.ok(EdiUsageIndicator.PRODUCTION)
    if normalized == EdiUsageIndicator.TEST.value:
        return Result.ok(EdiUsageIndicator.TEST)
    return Result.fail(
        EdiRoutingError(
            code=EdiErrorCode.VALIDATION_FAILED,
            message=f"Invalid usage_indicator '{value}'. Expected 'P' (Production) or 'T' (Test).",
            details={"usage_indicator": value},
        )
    )


def _resolve_updated_standard_fields(
    *,
    current_standard: EdiEnvelopeStandard,
    next_standard: EdiEnvelopeStandard,
    current_gs_sender: str | None,
    current_gs_receiver: str | None,
    current_syntax: str | None,
    gs_sender_id: str | UnsetType | None,
    gs_receiver_id: str | UnsetType | None,
    syntax_identifier: str | UnsetType | None,
) -> tuple[str | None, str | None, str | None]:
    standard_changed = next_standard != current_standard
    if next_standard == EdiEnvelopeStandard.X12:
        next_gs_sender = trim(resolve_unset(gs_sender_id, current_gs_sender))
        next_gs_receiver = trim(resolve_unset(gs_receiver_id, current_gs_receiver))
        next_syntax = (
            (None if standard_changed else current_syntax)
            if isinstance(syntax_identifier, UnsetType)
            else trim(syntax_identifier)
        )
        return next_gs_sender, next_gs_receiver, next_syntax

    next_gs_sender = (
        (None if standard_changed else current_gs_sender)
        if isinstance(gs_sender_id, UnsetType)
        else trim(gs_sender_id)
    )
    next_gs_receiver = (
        (None if standard_changed else current_gs_receiver)
        if isinstance(gs_receiver_id, UnsetType)
        else trim(gs_receiver_id)
    )
    next_syntax = trim(resolve_unset(syntax_identifier, current_syntax)) or DEFAULT_EDIFACT_SYNTAX
    return next_gs_sender, next_gs_receiver, next_syntax


def _validate_standard_specific_fields(
    *,
    standard: EdiEnvelopeStandard,
    gs_sender_id: str | None,
    gs_receiver_id: str | None,
    syntax_identifier: str | None,
) -> Result[None, EdiRoutingError]:
    if standard == EdiEnvelopeStandard.X12:
        if not gs_sender_id or not gs_receiver_id:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="X12 envelopes require both gs_sender_id and gs_receiver_id.",
                )
            )
        if syntax_identifier is not None:
            return Result.fail(
                EdiRoutingError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="X12 envelopes must not specify an EDIFACT syntax_identifier.",
                )
            )
        return Result.ok(None)

    if not syntax_identifier:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message="EDIFACT envelopes require syntax_identifier (e.g., 'UNOA:3').",
            )
        )
    if gs_sender_id is not None or gs_receiver_id is not None:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message="EDIFACT envelopes must not specify X12 GS sender/receiver IDs.",
            )
        )
    return Result.ok(None)


def _validate_envelope_invariants(
    *,
    trading_partner_id: str,
    name: str,
    standard: EdiEnvelopeStandard,
    version: str,
    interchange_sender_qualifier: str,
    interchange_sender_id: str,
    interchange_receiver_qualifier: str,
    interchange_receiver_id: str,
    gs_sender_id: str | None,
    gs_receiver_id: str | None,
    syntax_identifier: str | None,
) -> Result[None, EdiRoutingError]:
    if not trading_partner_id.strip():
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.INVALID_MATCHING_CRITERIA,
                message="trading_partner_id is required for an EDI envelope.",
            )
        )
    if not name.strip() or not version.strip():
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message="name and version are required for an EDI envelope.",
            )
        )
    if not interchange_sender_id.strip() or not interchange_receiver_id.strip():
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.INVALID_MATCHING_CRITERIA,
                message="interchange_sender_id and interchange_receiver_id must be non-empty.",
            )
        )
    max_qual_len = 2 if standard == EdiEnvelopeStandard.X12 else 4
    s_qual = interchange_sender_qualifier.strip()
    r_qual = interchange_receiver_qualifier.strip()
    if not s_qual or len(s_qual) > max_qual_len or not r_qual or len(r_qual) > max_qual_len:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=(
                    f"Interchange qualifiers for {standard.value} must be 1-{max_qual_len} characters."
                ),
            )
        )
    return _validate_standard_specific_fields(
        standard=standard,
        gs_sender_id=gs_sender_id,
        gs_receiver_id=gs_receiver_id,
        syntax_identifier=syntax_identifier,
    )


@dataclass(kw_only=True, eq=False)
class EdiEnvelope(AggregateRoot):
    """Behavioral Aggregate Root governing an X12 or EDIFACT interchange envelope profile."""

    ID_PREFIX = DomainIdPrefix.EDI_ENVELOPE.value

    id: str
    tenant_id: str
    trading_partner_id: str
    name: str
    standard: EdiEnvelopeStandard
    version: str
    usage_indicator: EdiUsageIndicator
    interchange_sender_qualifier: str
    interchange_sender_id: str
    interchange_receiver_qualifier: str
    interchange_receiver_id: str
    created_at: datetime
    updated_at: datetime
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    syntax_identifier: str | None = None
    segment_terminator: str | None = None
    element_separator: str | None = None
    subelement_separator: str | None = None

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trading_partner_id: str,
        name: str,
        standard: str | EdiEnvelopeStandard,
        interchange_sender_id: str,
        interchange_receiver_id: str,
        id: str | None = None,
        version: str | None = None,
        usage_indicator: str | EdiUsageIndicator | None = None,
        interchange_sender_qualifier: str | None = None,
        interchange_receiver_qualifier: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        syntax_identifier: str | None = None,
        segment_terminator: str | None = None,
        element_separator: str | None = None,
        subelement_separator: str | None = None,
        idempotency_key: str | None = None,
    ) -> Result[EdiEnvelope, EdiRoutingError]:
        """Create an EdiEnvelope aggregate enforcing strict X12 & EDIFACT invariants."""
        std_res = _parse_standard(standard)
        if std_res.is_err:
            return Result.fail(std_res.unwrap_err())
        resolved_std = std_res.unwrap()

        usage_res = _parse_usage_indicator(usage_indicator)
        if usage_res.is_err:
            return Result.fail(usage_res.unwrap_err())
        resolved_usage = usage_res.unwrap()

        norm_tp = trading_partner_id.strip()
        norm_name = name.strip()
        norm_sender_id = interchange_sender_id.strip()
        norm_receiver_id = interchange_receiver_id.strip()

        if resolved_std == EdiEnvelopeStandard.X12:
            norm_version = (version or DEFAULT_X12_VERSION).strip()
            norm_sender_qual = (interchange_sender_qualifier or "ZZ").strip().upper()
            norm_receiver_qual = (interchange_receiver_qualifier or "01").strip().upper()
            norm_gs_sender = trim(gs_sender_id)
            norm_gs_receiver = trim(gs_receiver_id)
            norm_syntax = trim(syntax_identifier)
        else:
            norm_version = (version or DEFAULT_EDIFACT_VERSION).strip()
            norm_sender_qual = (interchange_sender_qualifier or "14").strip().upper()
            norm_receiver_qual = (interchange_receiver_qualifier or "14").strip().upper()
            norm_gs_sender = trim(gs_sender_id)
            norm_gs_receiver = trim(gs_receiver_id)
            norm_syntax = trim(syntax_identifier) or DEFAULT_EDIFACT_SYNTAX

        inv_res = _validate_envelope_invariants(
            trading_partner_id=norm_tp,
            name=norm_name,
            standard=resolved_std,
            version=norm_version,
            interchange_sender_qualifier=norm_sender_qual,
            interchange_sender_id=norm_sender_id,
            interchange_receiver_qualifier=norm_receiver_qual,
            interchange_receiver_id=norm_receiver_id,
            gs_sender_id=norm_gs_sender,
            gs_receiver_id=norm_gs_receiver,
            syntax_identifier=norm_syntax,
        )
        if inv_res.is_err:
            return Result.fail(inv_res.unwrap_err())

        envelope_id = id or cls.new_id()
        now = datetime.now(UTC)
        envelope = cls(
            id=envelope_id,
            tenant_id=tenant_id,
            trading_partner_id=norm_tp,
            name=norm_name,
            standard=resolved_std,
            version=norm_version,
            usage_indicator=resolved_usage,
            interchange_sender_qualifier=norm_sender_qual,
            interchange_sender_id=norm_sender_id,
            interchange_receiver_qualifier=norm_receiver_qual,
            interchange_receiver_id=norm_receiver_id,
            gs_sender_id=norm_gs_sender,
            gs_receiver_id=norm_gs_receiver,
            syntax_identifier=norm_syntax,
            segment_terminator=trim(segment_terminator),
            element_separator=trim(element_separator),
            subelement_separator=trim(subelement_separator),
            created_at=now,
            updated_at=now,
        )
        envelope.add_domain_event(
            ProvisioningEvent(
                tenant_id=tenant_id,
                event_type=EdiEventType.edi_envelope_created,
                resource_id=envelope_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(envelope)

    def update(
        self,
        *,
        name: str | UnsetType = UNSET,
        standard: str | EdiEnvelopeStandard | UnsetType = UNSET,
        version: str | UnsetType = UNSET,
        usage_indicator: str | EdiUsageIndicator | UnsetType = UNSET,
        interchange_sender_qualifier: str | UnsetType = UNSET,
        interchange_sender_id: str | UnsetType = UNSET,
        interchange_receiver_qualifier: str | UnsetType = UNSET,
        interchange_receiver_id: str | UnsetType = UNSET,
        gs_sender_id: str | UnsetType | None = UNSET,
        gs_receiver_id: str | UnsetType | None = UNSET,
        syntax_identifier: str | UnsetType | None = UNSET,
        segment_terminator: str | UnsetType | None = UNSET,
        element_separator: str | UnsetType | None = UNSET,
        subelement_separator: str | UnsetType | None = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[EdiEnvelope, EdiRoutingError]:
        """Atomically validate and apply updates to this EDI envelope."""
        if not isinstance(standard, UnsetType):
            std_res = _parse_standard(standard)
            if std_res.is_err:
                return Result.fail(std_res.unwrap_err())
            next_standard = std_res.unwrap()
        else:
            next_standard = self.standard

        if not isinstance(usage_indicator, UnsetType):
            usage_res = _parse_usage_indicator(usage_indicator)
            if usage_res.is_err:
                return Result.fail(usage_res.unwrap_err())
            next_usage = usage_res.unwrap()
        else:
            next_usage = self.usage_indicator

        next_name = resolve_unset(name, self.name).strip()
        next_version = resolve_unset(version, self.version).strip()
        next_sender_qual = (
            resolve_unset(interchange_sender_qualifier, self.interchange_sender_qualifier)
            .strip()
            .upper()
        )
        next_sender_id = resolve_unset(interchange_sender_id, self.interchange_sender_id).strip()
        next_receiver_qual = (
            resolve_unset(interchange_receiver_qualifier, self.interchange_receiver_qualifier)
            .strip()
            .upper()
        )
        next_receiver_id = resolve_unset(
            interchange_receiver_id, self.interchange_receiver_id
        ).strip()

        next_gs_sender, next_gs_receiver, next_syntax = _resolve_updated_standard_fields(
            current_standard=self.standard,
            next_standard=next_standard,
            current_gs_sender=self.gs_sender_id,
            current_gs_receiver=self.gs_receiver_id,
            current_syntax=self.syntax_identifier,
            gs_sender_id=gs_sender_id,
            gs_receiver_id=gs_receiver_id,
            syntax_identifier=syntax_identifier,
        )

        next_seg_term = trim(resolve_unset(segment_terminator, self.segment_terminator))
        next_elem_sep = trim(resolve_unset(element_separator, self.element_separator))
        next_sub_sep = trim(resolve_unset(subelement_separator, self.subelement_separator))

        inv_res = _validate_envelope_invariants(
            trading_partner_id=self.trading_partner_id,
            name=next_name,
            standard=next_standard,
            version=next_version,
            interchange_sender_qualifier=next_sender_qual,
            interchange_sender_id=next_sender_id,
            interchange_receiver_qualifier=next_receiver_qual,
            interchange_receiver_id=next_receiver_id,
            gs_sender_id=next_gs_sender,
            gs_receiver_id=next_gs_receiver,
            syntax_identifier=next_syntax,
        )
        if inv_res.is_err:
            return Result.fail(inv_res.unwrap_err())

        if (
            next_name,
            next_standard,
            next_version,
            next_usage,
            next_sender_qual,
            next_sender_id,
            next_receiver_qual,
            next_receiver_id,
            next_gs_sender,
            next_gs_receiver,
            next_syntax,
            next_seg_term,
            next_elem_sep,
            next_sub_sep,
        ) == (
            self.name,
            self.standard,
            self.version,
            self.usage_indicator,
            self.interchange_sender_qualifier,
            self.interchange_sender_id,
            self.interchange_receiver_qualifier,
            self.interchange_receiver_id,
            self.gs_sender_id,
            self.gs_receiver_id,
            self.syntax_identifier,
            self.segment_terminator,
            self.element_separator,
            self.subelement_separator,
        ):
            return Result.ok(self)

        self.name = next_name
        self.standard = next_standard
        self.version = next_version
        self.usage_indicator = next_usage
        self.interchange_sender_qualifier = next_sender_qual
        self.interchange_sender_id = next_sender_id
        self.interchange_receiver_qualifier = next_receiver_qual
        self.interchange_receiver_id = next_receiver_id
        self.gs_sender_id = next_gs_sender
        self.gs_receiver_id = next_gs_receiver
        self.syntax_identifier = next_syntax
        self.segment_terminator = next_seg_term
        self.element_separator = next_elem_sep
        self.subelement_separator = next_sub_sep

        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_envelope_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(
        self, idempotency_key: str | None = None
    ) -> Result[EdiEnvelope, EdiRoutingError]:
        """Emit deletion provisioning event for EdiEnvelope."""
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_envelope_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def to_envelope_headers(self, transaction_type: str) -> EdiEnvelopeHeaders:
        """Project this aggregate into an immutable EdiEnvelopeHeaders VO for transformation."""
        return EdiEnvelopeHeaders(
            standard=self.standard.value,
            version=self.version,
            transaction_type=transaction_type,
            usage_indicator=self.usage_indicator.value,
            interchange_sender_qualifier=self.interchange_sender_qualifier,
            interchange_sender_id=self.interchange_sender_id,
            interchange_receiver_qualifier=self.interchange_receiver_qualifier,
            interchange_receiver_id=self.interchange_receiver_id,
            gs_sender_id=self.gs_sender_id,
            gs_receiver_id=self.gs_receiver_id,
            syntax_identifier=self.syntax_identifier,
            segment_terminator=self.segment_terminator,
            element_separator=self.element_separator,
            subelement_separator=self.subelement_separator,
        )


@dataclass(frozen=True, kw_only=True)
class EdiEnvelopeHeaders:
    """Immutable Domain Value Object carrying resolved X12 or EDIFACT envelope parameters."""

    interchange_sender_id: str
    interchange_receiver_id: str
    transaction_type: str
    standard: str = EdiEnvelopeStandard.X12.value
    version: str = DEFAULT_X12_VERSION
    usage_indicator: str = EdiUsageIndicator.PRODUCTION.value
    interchange_sender_qualifier: str = "ZZ"
    interchange_receiver_qualifier: str = "01"
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    syntax_identifier: str | None = None
    segment_terminator: str | None = None
    element_separator: str | None = None
    subelement_separator: str | None = None
