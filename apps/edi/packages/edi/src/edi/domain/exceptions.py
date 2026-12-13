"""Domain Exceptions and First-Class Domain Error Value Objects for EDI.

Adheres strictly to the Enterprise First-Class Error Handling standard:
- Known domain and operational errors are modeled as immutable Value Objects
  (`EdiError` subclasses) returned via `Result[T, EdiError]`.
- Exceptions are reserved for exceptional runtime failures and infrastructural halts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from seedwork.domain.exceptions import DomainError as SeedworkDomainError
from seedwork.domain.exceptions import ErrorCode, Result
from seedwork.domain.types import JsonDict

# --- First-Class Domain Error Codes & Value Objects ---


class EdiErrorCode(StrEnum):
    """Enumeration of domain error codes across EDI bounded subdomains."""

    # Routing & Header Invariants
    INVALID_DESTINATION_MUTUAL_EXCLUSIVITY = "INVALID_DESTINATION_MUTUAL_EXCLUSIVITY"
    ROUTE_ALREADY_ACTIVE = "ROUTE_ALREADY_ACTIVE"
    ROUTE_ALREADY_INACTIVE = "ROUTE_ALREADY_INACTIVE"
    ROUTE_NOT_ACTIVE = "ROUTE_NOT_ACTIVE"
    INVALID_MATCHING_CRITERIA = "INVALID_MATCHING_CRITERIA"
    ROUTE_NOT_FOUND = "ROUTE_NOT_FOUND"
    OUTBOUND_ROUTE_ALREADY_EXISTS = "OUTBOUND_ROUTE_ALREADY_EXISTS"
    ENVELOPE_NOT_FOUND = "ENVELOPE_NOT_FOUND"
    ENVELOPE_ALREADY_EXISTS = "ENVELOPE_ALREADY_EXISTS"
    ENVELOPE_IN_USE = "ENVELOPE_IN_USE"

    # Partner, Profile & Connection Invariants
    LOCAL_AS2_PROFILE_NOT_FOUND = "LOCAL_AS2_PROFILE_NOT_FOUND"
    LOCAL_AS2_PROFILE_ALREADY_EXISTS = "LOCAL_AS2_PROFILE_ALREADY_EXISTS"
    LOCAL_AS2_PROFILE_IN_USE = "LOCAL_AS2_PROFILE_IN_USE"
    TRADING_PARTNER_NOT_FOUND = "TRADING_PARTNER_NOT_FOUND"
    TRADING_PARTNER_ALREADY_EXISTS = "TRADING_PARTNER_ALREADY_EXISTS"
    TRADING_PARTNER_IN_USE = "TRADING_PARTNER_IN_USE"
    ACCOUNT_NOT_FOUND = "ACCOUNT_NOT_FOUND"
    ACCOUNT_ALREADY_EXISTS = "ACCOUNT_ALREADY_EXISTS"
    ACCOUNT_IN_USE = "ACCOUNT_IN_USE"
    INVALID_CONTENT_MATCH_RULE = "INVALID_CONTENT_MATCH_RULE"
    AS2_CONNECTION_NOT_FOUND = "AS2_CONNECTION_NOT_FOUND"
    AS2_CONNECTION_ALREADY_EXISTS = "AS2_CONNECTION_ALREADY_EXISTS"
    AS2_CONNECTION_IN_USE = "AS2_CONNECTION_IN_USE"
    SFTP_CONNECTION_NOT_FOUND = "SFTP_CONNECTION_NOT_FOUND"
    SFTP_CONNECTION_IN_USE = "SFTP_CONNECTION_IN_USE"
    PARTNER_NOT_FOUND = "PARTNER_NOT_FOUND"
    PARTNER_ALREADY_EXISTS = "PARTNER_ALREADY_EXISTS"
    PARTNER_IN_USE = "PARTNER_IN_USE"
    INVALID_CERTIFICATE_ACTION = "INVALID_CERTIFICATE_ACTION"
    INVALID_CERTIFICATE = "INVALID_CERTIFICATE"
    MISSING_CERTIFICATE = "MISSING_CERTIFICATE"
    PARTNER_ALREADY_ACTIVE = "PARTNER_ALREADY_ACTIVE"
    PARTNER_ALREADY_INACTIVE = "PARTNER_ALREADY_INACTIVE"

    # Trace / Processing Invariants
    TRACE_NOT_FOUND = "TRACE_NOT_FOUND"
    INVALID_PAYLOAD = "INVALID_PAYLOAD"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    CANONICAL_SCHEMA_INVALID = "CANONICAL_SCHEMA_INVALID"
    CANONICAL_PAYLOAD_MISSING = "CANONICAL_PAYLOAD_MISSING"
    INTERNAL_ERROR = "INTERNAL_ERROR"

    # Inbound AS2 Protocol & Routing Invariants
    AS2_PARSE_FAILED = "AS2_PARSE_FAILED"
    AS2_INVALID_HOST_HEADER = "AS2_INVALID_HOST_HEADER"
    AS2_DECRYPTION_FAILED = "AS2_DECRYPTION_FAILED"
    AS2_AUTHENTICATION_FAILED = "AS2_AUTHENTICATION_FAILED"
    AS2_INTEGRITY_FAILED = "AS2_INTEGRITY_FAILED"
    AS2_INSUFFICIENT_SECURITY = "AS2_INSUFFICIENT_SECURITY"
    AS2_TENANT_NOT_FOUND = "AS2_TENANT_NOT_FOUND"
    AS2_AMBIGUOUS_ROUTE = "AS2_AMBIGUOUS_ROUTE"


class As2MdnDispositionModifier(StrEnum):
    """RFC 4130 Section 7.5.3 MDN disposition error modifiers."""

    DECRYPTION_FAILED = "error: decryption-failed"
    AUTHENTICATION_FAILED = "error: authentication-failed"
    INTEGRITY_CHECK_FAILED = "error: integrity-check-failed"
    INSUFFICIENT_MESSAGE_SECURITY = "error: insufficient-message-security"
    UNEXPECTED_PROCESSING_ERROR = "error: unexpected-processing-error"


@dataclass(frozen=True, kw_only=True)
class EdiError:
    """Base immutable value object for known EDI domain and operational errors (NOT an Exception)."""

    code: EdiErrorCode
    message: str
    details: JsonDict = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class EdiValidationError(EdiError):
    """Generic EDI validation failure value object."""

    code: EdiErrorCode = EdiErrorCode.VALIDATION_FAILED

    @classmethod
    def with_message(cls, message: str, details: JsonDict | None = None) -> EdiValidationError:
        return cls(message=message, details=details or {})


@dataclass(frozen=True, kw_only=True)
class EdiRoutingError(EdiError):
    """Domain errors specific to EDI Inbound Route, Outbound Route, and Header aggregates."""


@dataclass(frozen=True, kw_only=True)
class RouteNotActiveEdiError(EdiRoutingError):
    """First-class error when an inbound route exists for an ISA pair but is not active."""

    code: EdiErrorCode = EdiErrorCode.ROUTE_NOT_ACTIVE

    @classmethod
    def for_isa_pair(
        cls,
        *,
        isa_sender: str,
        isa_receiver: str,
        inactive_route_ids: tuple[str, ...],
        inactive_route_names: tuple[str, ...] = (),
        as2_from: str | None = None,
        as2_to: str | None = None,
        message_id: str | None = None,
    ) -> RouteNotActiveEdiError:
        route_label = (
            ", ".join(f"'{name}'" for name in inactive_route_names)
            if inactive_route_names
            else ", ".join(inactive_route_ids)
        )
        details: JsonDict = {
            "isa_sender": isa_sender,
            "isa_receiver": isa_receiver,
            "inactive_route_ids": list(inactive_route_ids),
            "inactive_route_names": list(inactive_route_names),
        }
        if as2_from is not None:
            details["as2_from"] = as2_from
        if as2_to is not None:
            details["as2_to"] = as2_to
        if message_id is not None:
            details["message_id"] = message_id
        return cls(
            message=(
                f"Route Not Active: Inbound route {route_label} for ISA pair "
                f"'{isa_sender}' -> '{isa_receiver}' is not active."
            ),
            details=details,
        )


@dataclass(frozen=True, kw_only=True)
class As2InboundError(EdiError):
    """First-class domain error for known inbound AS2 protocol, crypto, and ISA routing rejections."""

    mdn_modifier: As2MdnDispositionModifier
    external_message: str = ""

    @property
    def safe_mdn_text(self) -> str:
        return self.external_message or self.message

    @classmethod
    def parse_failed(cls, *, reason: str) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_PARSE_FAILED,
            message=f"Failed to parse inbound AS2 request: {reason}",
            external_message=f"Bad AS2 request: {reason}",
            mdn_modifier=As2MdnDispositionModifier.UNEXPECTED_PROCESSING_ERROR,
            details={"reason": reason},
        )

    @classmethod
    def invalid_host_header(cls, *, host: str, reason: str) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_INVALID_HOST_HEADER,
            message=f"Invalid AS2 Host header '{host}': {reason}",
            external_message="Unknown or invalid AS2 tenant host.",
            mdn_modifier=As2MdnDispositionModifier.AUTHENTICATION_FAILED,
            details={"host": host, "reason": reason},
        )

    @classmethod
    def tenant_slug_not_found(cls, *, tenant_slug: str) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_TENANT_NOT_FOUND,
            message=f"No active tenant found for AS2 host slug '{tenant_slug}'.",
            external_message="Unknown or inactive AS2 tenant endpoint.",
            mdn_modifier=As2MdnDispositionModifier.AUTHENTICATION_FAILED,
            details={"tenant_slug": tenant_slug},
        )

    @classmethod
    def connection_not_found(
        cls,
        *,
        tenant_id: str,
        as2_from: str,
        as2_to: str,
        message_id: str,
    ) -> As2InboundError:
        msg = f"AS2 connection not configured for AS2-From='{as2_from}' -> AS2-To='{as2_to}'."
        return cls(
            code=EdiErrorCode.AS2_CONNECTION_NOT_FOUND,
            message=msg,
            external_message=msg,
            mdn_modifier=As2MdnDispositionModifier.AUTHENTICATION_FAILED,
            details={
                "tenant_id": tenant_id,
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
            },
        )

    @classmethod
    def insufficient_security(
        cls,
        *,
        reason: str,
        as2_from: str,
        as2_to: str,
        message_id: str,
    ) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_INSUFFICIENT_SECURITY,
            message=(
                f"AS2 inbound security policy violated for AS2-From='{as2_from}' -> "
                f"AS2-To='{as2_to}': {reason}"
            ),
            external_message=f"Insufficient message security: {reason}",
            mdn_modifier=As2MdnDispositionModifier.INSUFFICIENT_MESSAGE_SECURITY,
            details={
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
                "reason": reason,
            },
        )

    @classmethod
    def decryption_failed(
        cls, *, reason: str, as2_from: str, as2_to: str, message_id: str
    ) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_DECRYPTION_FAILED,
            message=f"AS2 decryption failed for AS2-From='{as2_from}' -> AS2-To='{as2_to}': {reason}",
            external_message="Failed to decrypt S/MIME payload.",
            mdn_modifier=As2MdnDispositionModifier.DECRYPTION_FAILED,
            details={
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
                "reason": reason,
            },
        )

    @classmethod
    def authentication_failed(
        cls, *, reason: str, as2_from: str, as2_to: str, message_id: str
    ) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_AUTHENTICATION_FAILED,
            message=(
                f"AS2 signature authentication failed for AS2-From='{as2_from}' -> "
                f"AS2-To='{as2_to}': {reason}"
            ),
            external_message="Signature authentication failed.",
            mdn_modifier=As2MdnDispositionModifier.AUTHENTICATION_FAILED,
            details={
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
                "reason": reason,
            },
        )

    @classmethod
    def integrity_failed(
        cls, *, reason: str, as2_from: str, as2_to: str, message_id: str
    ) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_INTEGRITY_FAILED,
            message=f"AS2 integrity check failed for AS2-From='{as2_from}' -> AS2-To='{as2_to}': {reason}",
            external_message="Message integrity check failed.",
            mdn_modifier=As2MdnDispositionModifier.INTEGRITY_CHECK_FAILED,
            details={
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
                "reason": reason,
            },
        )

    @classmethod
    def invalid_payload(
        cls, *, reason: str, as2_from: str, as2_to: str, message_id: str
    ) -> As2InboundError:
        return cls(
            code=EdiErrorCode.INVALID_PAYLOAD,
            message=(
                f"Invalid EDI payload for AS2-From='{as2_from}' -> AS2-To='{as2_to}': {reason}"
            ),
            external_message=f"Invalid EDI payload: {reason}",
            mdn_modifier=As2MdnDispositionModifier.UNEXPECTED_PROCESSING_ERROR,
            details={
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
                "reason": reason,
            },
        )

    @classmethod
    def ambiguous_route(
        cls,
        *,
        tenant_id: str,
        isa_sender: str,
        isa_receiver: str,
        matched_route_ids: tuple[str, ...],
        as2_from: str,
        as2_to: str,
        message_id: str,
    ) -> As2InboundError:
        return cls(
            code=EdiErrorCode.AS2_AMBIGUOUS_ROUTE,
            message=(
                f"Ambiguous inbound route within tenant '{tenant_id}' for ISA pair "
                f"'{isa_sender}' -> '{isa_receiver}': matched {list(matched_route_ids)}."
            ),
            external_message=(
                f"Ambiguous routing configuration for ISA pair '{isa_sender}' -> '{isa_receiver}'."
            ),
            mdn_modifier=As2MdnDispositionModifier.UNEXPECTED_PROCESSING_ERROR,
            details={
                "tenant_id": tenant_id,
                "isa_sender": isa_sender,
                "isa_receiver": isa_receiver,
                "matched_route_ids": list(matched_route_ids),
                "as2_from": as2_from,
                "as2_to": as2_to,
                "message_id": message_id,
            },
        )


@dataclass(frozen=True, kw_only=True)
class RouteNotFoundEdiError(EdiRoutingError):
    """Returned when an inbound or outbound route does not exist."""

    code: EdiErrorCode = EdiErrorCode.ROUTE_NOT_FOUND

    @classmethod
    def for_id(cls, route_id: str, *, direction: str = "INBOUND") -> RouteNotFoundEdiError:
        label = "Inbound route" if direction.upper() == "INBOUND" else "Outbound route"
        return cls(
            message=f"{label} '{route_id}' not found.",
            details={"route_id": route_id, "direction": direction},
        )

    @classmethod
    def for_isa_pair(
        cls,
        *,
        isa_sender: str,
        isa_receiver: str,
        as2_from: str | None = None,
        as2_to: str | None = None,
        message_id: str | None = None,
    ) -> RouteNotFoundEdiError:
        details: JsonDict = {"isa_sender": isa_sender, "isa_receiver": isa_receiver}
        if as2_from is not None:
            details["as2_from"] = as2_from
        if as2_to is not None:
            details["as2_to"] = as2_to
        if message_id is not None:
            details["message_id"] = message_id
        return cls(
            message=(
                f"No active inbound route found for ISA pair '{isa_sender}' -> '{isa_receiver}'."
            ),
            details=details,
        )


@dataclass(frozen=True, kw_only=True)
class EnvelopeNotFoundEdiError(EdiRoutingError):
    """Returned when an EDI envelope does not exist."""

    code: EdiErrorCode = EdiErrorCode.ENVELOPE_NOT_FOUND

    @classmethod
    def for_id(cls, envelope_id: str, tenant_id: str) -> EnvelopeNotFoundEdiError:
        return cls(
            message=f"EDI envelope '{envelope_id}' not found.",
            details={"envelope_id": envelope_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class EnvelopeAlreadyExistsEdiError(EdiRoutingError):
    """Returned when an active EDI envelope with the same name already exists for a partner."""

    code: EdiErrorCode = EdiErrorCode.ENVELOPE_ALREADY_EXISTS

    @classmethod
    def for_name(
        cls, name: str, trading_partner_id: str, tenant_id: str
    ) -> EnvelopeAlreadyExistsEdiError:
        return cls(
            message=(
                f"An active EDI envelope named '{name}' already exists for trading partner "
                f"'{trading_partner_id}'."
            ),
            details={
                "name": name,
                "trading_partner_id": trading_partner_id,
                "tenant_id": tenant_id,
            },
        )


@dataclass(frozen=True, kw_only=True)
class OutboundRouteAlreadyExistsEdiError(EdiRoutingError):
    """Returned when an active outbound route already exists for (partner, transaction_type)."""

    code: EdiErrorCode = EdiErrorCode.OUTBOUND_ROUTE_ALREADY_EXISTS

    @classmethod
    def for_partner_transaction(
        cls, trading_partner_id: str, transaction_type: str, tenant_id: str
    ) -> OutboundRouteAlreadyExistsEdiError:
        return cls(
            message=(
                f"An active outbound route already exists for trading partner "
                f"'{trading_partner_id}' and document type '{transaction_type}'."
            ),
            details={
                "trading_partner_id": trading_partner_id,
                "transaction_type": transaction_type,
                "tenant_id": tenant_id,
            },
        )


@dataclass(frozen=True, kw_only=True)
class EnvelopeInUseEdiError(EdiRoutingError):
    """Returned when an EDI envelope is referenced by active outbound routes."""

    code: EdiErrorCode = EdiErrorCode.ENVELOPE_IN_USE

    @classmethod
    def for_id(cls, envelope_id: str, tenant_id: str) -> EnvelopeInUseEdiError:
        return cls(
            message=(
                f"EDI envelope '{envelope_id}' for tenant '{tenant_id}' is referenced by "
                "one or more outbound routes and cannot be deleted."
            ),
            details={"envelope_id": envelope_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class EdiPartnerError(EdiError):
    """Domain errors specific to EDI AS2 and SFTP Trading Partner aggregates."""


@dataclass(frozen=True, kw_only=True)
class PartnerNotFoundEdiError(EdiPartnerError):
    """Returned when an AS2 or SFTP Trading Partner does not exist."""

    code: EdiErrorCode = EdiErrorCode.PARTNER_NOT_FOUND

    @classmethod
    def for_id(
        cls,
        partner_id: str,
        tenant_id: str,
        *,
        protocol: str = "AS2",
    ) -> PartnerNotFoundEdiError:
        return cls(
            message=f"{protocol} Partner '{partner_id}' not found for tenant '{tenant_id}'.",
            details={"partner_id": partner_id, "tenant_id": tenant_id, "protocol": protocol},
        )


@dataclass(frozen=True, kw_only=True)
class PartnerAlreadyExistsEdiError(EdiPartnerError):
    """Returned when an AS2 Trading Partner with the same AS2 ID already exists."""

    code: EdiErrorCode = EdiErrorCode.PARTNER_ALREADY_EXISTS

    @classmethod
    def for_as2_id(cls, as2_id: str, tenant_id: str) -> PartnerAlreadyExistsEdiError:
        return cls(
            message=f"AS2 Partner with AS2 ID '{as2_id}' already exists for tenant '{tenant_id}'.",
            details={"as2_id": as2_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class PartnerInUseEdiError(EdiPartnerError):
    """Returned when a Trading Partner cannot be deleted because it is referenced by active routes or partnerships."""

    code: EdiErrorCode = EdiErrorCode.PARTNER_IN_USE

    @classmethod
    def for_id(cls, partner_id: str, tenant_id: str) -> PartnerInUseEdiError:
        return cls(
            message=(
                f"AS2 Partner '{partner_id}' for tenant '{tenant_id}' is in use "
                "and cannot be deleted."
            ),
            details={"partner_id": partner_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class LocalAs2ProfileNotFoundEdiError(EdiPartnerError):
    """Returned when a tenant's Local AS2 Profile does not exist."""

    code: EdiErrorCode = EdiErrorCode.LOCAL_AS2_PROFILE_NOT_FOUND

    @classmethod
    def for_id(cls, profile_id: str, tenant_id: str) -> LocalAs2ProfileNotFoundEdiError:
        return cls(
            message=f"Local AS2 profile '{profile_id}' not found for tenant '{tenant_id}'.",
            details={"profile_id": profile_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class LocalAs2ProfileAlreadyExistsEdiError(EdiPartnerError):
    """Returned when a tenant already has a Local AS2 Profile with the given AS2 ID."""

    code: EdiErrorCode = EdiErrorCode.LOCAL_AS2_PROFILE_ALREADY_EXISTS

    @classmethod
    def for_as2_id(cls, as2_id: str, tenant_id: str) -> LocalAs2ProfileAlreadyExistsEdiError:
        return cls(
            message=f"Local AS2 profile with AS2 ID '{as2_id}' already exists for tenant '{tenant_id}'.",
            details={"as2_id": as2_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class LocalAs2ProfileInUseEdiError(EdiPartnerError):
    """Returned when a Local AS2 Profile cannot be deleted because active AS2 connections reference it."""

    code: EdiErrorCode = EdiErrorCode.LOCAL_AS2_PROFILE_IN_USE

    @classmethod
    def for_id(cls, profile_id: str, tenant_id: str) -> LocalAs2ProfileInUseEdiError:
        return cls(
            message=(
                f"Local AS2 profile '{profile_id}' for tenant '{tenant_id}' is referenced by "
                "one or more AS2 connections and cannot be deleted."
            ),
            details={"profile_id": profile_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class TradingPartnerNotFoundEdiError(EdiPartnerError):
    """Returned when a TradingPartner does not exist."""

    code: EdiErrorCode = EdiErrorCode.TRADING_PARTNER_NOT_FOUND

    @classmethod
    def for_id(cls, partner_id: str, tenant_id: str) -> TradingPartnerNotFoundEdiError:
        return cls(
            message=f"Trading partner '{partner_id}' not found for tenant '{tenant_id}'.",
            details={"trading_partner_id": partner_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class TradingPartnerAlreadyExistsEdiError(EdiPartnerError):
    """Returned when a TradingPartner with the same name already exists for a tenant."""

    code: EdiErrorCode = EdiErrorCode.TRADING_PARTNER_ALREADY_EXISTS

    @classmethod
    def for_name(cls, name: str, tenant_id: str) -> TradingPartnerAlreadyExistsEdiError:
        return cls(
            message=f"Trading partner '{name}' already exists for tenant '{tenant_id}'.",
            details={"name": name, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class TradingPartnerInUseEdiError(EdiPartnerError):
    """Returned when a TradingPartner has active connections or routes and cannot be deleted."""

    code: EdiErrorCode = EdiErrorCode.TRADING_PARTNER_IN_USE

    @classmethod
    def for_id(cls, partner_id: str, tenant_id: str) -> TradingPartnerInUseEdiError:
        return cls(
            message=(
                f"Trading partner '{partner_id}' for tenant '{tenant_id}' has active connections, "
                "accounts, envelopes, or routes and cannot be deleted."
            ),
            details={"trading_partner_id": partner_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class PartnerAccountNotFoundEdiError(EdiPartnerError):
    """Returned when a PartnerAccount does not exist."""

    code: EdiErrorCode = EdiErrorCode.ACCOUNT_NOT_FOUND

    @classmethod
    def for_id(cls, partner_account_id: str, tenant_id: str) -> PartnerAccountNotFoundEdiError:
        return cls(
            message=f"Partner account '{partner_account_id}' not found for tenant '{tenant_id}'.",
            details={"partner_account_id": partner_account_id, "tenant_id": tenant_id},
        )

    @classmethod
    def for_account_id(cls, account_id: str, tenant_id: str) -> PartnerAccountNotFoundEdiError:
        return cls(
            message=f"Account '{account_id}' not found for tenant '{tenant_id}'.",
            details={"account_id": account_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class PartnerAccountAlreadyExistsEdiError(EdiPartnerError):
    """Returned when a PartnerAccount violates uniqueness on account_id or edi_envelope_id."""

    code: EdiErrorCode = EdiErrorCode.ACCOUNT_ALREADY_EXISTS

    @classmethod
    def for_account_id(cls, account_id: str, tenant_id: str) -> PartnerAccountAlreadyExistsEdiError:
        return cls(
            message=f"Account ID '{account_id}' already exists for tenant '{tenant_id}'.",
            details={"account_id": account_id, "tenant_id": tenant_id},
        )

    @classmethod
    def for_envelope(
        cls, edi_envelope_id: str, tenant_id: str
    ) -> PartnerAccountAlreadyExistsEdiError:
        return cls(
            message=(
                f"EDI envelope '{edi_envelope_id}' is already bound to another ENVELOPE-mode "
                f"partner account for tenant '{tenant_id}'."
            ),
            details={"edi_envelope_id": edi_envelope_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class PartnerAccountInUseEdiError(EdiPartnerError):
    """Returned when a PartnerAccount is referenced by active routes and cannot be deleted."""

    code: EdiErrorCode = EdiErrorCode.ACCOUNT_IN_USE

    @classmethod
    def for_id(cls, partner_account_id: str, tenant_id: str) -> PartnerAccountInUseEdiError:
        return cls(
            message=(
                f"Partner account '{partner_account_id}' for tenant '{tenant_id}' is referenced "
                "by one or more active routes and cannot be deleted."
            ),
            details={"partner_account_id": partner_account_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class InvalidContentMatchRuleEdiError(EdiRoutingError):
    """Returned when an InboundRoute ContentMatchRule violates structural or mode invariants."""

    code: EdiErrorCode = EdiErrorCode.INVALID_CONTENT_MATCH_RULE

    @classmethod
    def with_message(
        cls, message: str, details: JsonDict | None = None
    ) -> InvalidContentMatchRuleEdiError:
        return cls(message=message, details=details or {})


@dataclass(frozen=True, kw_only=True)
class As2ConnectionNotFoundEdiError(EdiPartnerError):
    """Returned when an As2Connection does not exist."""

    code: EdiErrorCode = EdiErrorCode.AS2_CONNECTION_NOT_FOUND

    @classmethod
    def for_id(cls, connection_id: str, tenant_id: str) -> As2ConnectionNotFoundEdiError:
        return cls(
            message=f"AS2 connection '{connection_id}' not found for tenant '{tenant_id}'.",
            details={"as2_connection_id": connection_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class As2ConnectionAlreadyExistsEdiError(EdiPartnerError):
    """Returned when an As2Connection already exists for the same (local_profile_id, remote_as2_id)."""

    code: EdiErrorCode = EdiErrorCode.AS2_CONNECTION_ALREADY_EXISTS

    @classmethod
    def for_pair(
        cls, *, local_profile_id: str, remote_as2_id: str, tenant_id: str
    ) -> As2ConnectionAlreadyExistsEdiError:
        return cls(
            message=(
                f"AS2 connection for remote AS2 ID '{remote_as2_id}' on local profile "
                f"'{local_profile_id}' already exists for tenant '{tenant_id}'."
            ),
            details={
                "local_profile_id": local_profile_id,
                "remote_as2_id": remote_as2_id,
                "tenant_id": tenant_id,
            },
        )


@dataclass(frozen=True, kw_only=True)
class As2ConnectionInUseEdiError(EdiPartnerError):
    """Returned when an As2Connection is referenced by active routes."""

    code: EdiErrorCode = EdiErrorCode.AS2_CONNECTION_IN_USE

    @classmethod
    def for_id(cls, connection_id: str, tenant_id: str) -> As2ConnectionInUseEdiError:
        return cls(
            message=(
                f"AS2 connection '{connection_id}' for tenant '{tenant_id}' is referenced by "
                "one or more routes and cannot be deleted."
            ),
            details={"as2_connection_id": connection_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class SftpConnectionNotFoundEdiError(EdiPartnerError):
    """Returned when an SftpConnection does not exist."""

    code: EdiErrorCode = EdiErrorCode.SFTP_CONNECTION_NOT_FOUND

    @classmethod
    def for_id(cls, connection_id: str, tenant_id: str) -> SftpConnectionNotFoundEdiError:
        return cls(
            message=f"SFTP connection '{connection_id}' not found for tenant '{tenant_id}'.",
            details={"sftp_connection_id": connection_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class SftpConnectionInUseEdiError(EdiPartnerError):
    """Returned when an SftpConnection is referenced by active routes."""

    code: EdiErrorCode = EdiErrorCode.SFTP_CONNECTION_IN_USE

    @classmethod
    def for_id(cls, connection_id: str, tenant_id: str) -> SftpConnectionInUseEdiError:
        return cls(
            message=(
                f"SFTP connection '{connection_id}' for tenant '{tenant_id}' is referenced by "
                "one or more routes and cannot be deleted."
            ),
            details={"sftp_connection_id": connection_id, "tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class InvalidCertificateActionEdiError(EdiPartnerError):
    """Returned when an unsupported certificate rotation action is requested."""

    code: EdiErrorCode = EdiErrorCode.INVALID_CERTIFICATE_ACTION

    @classmethod
    def for_action(cls, action: str) -> InvalidCertificateActionEdiError:
        return cls(
            message=f"Invalid action '{action}'. Must be 'generate' or 'upload'.",
            details={"action": action},
        )


@dataclass(frozen=True, kw_only=True)
class MissingCertificateEdiError(EdiPartnerError):
    """Returned when required S/MIME certificate or key material is absent."""

    code: EdiErrorCode = EdiErrorCode.MISSING_CERTIFICATE

    @classmethod
    def with_message(cls, message: str) -> MissingCertificateEdiError:
        return cls(message=message)


@dataclass(frozen=True, kw_only=True)
class TraceNotFoundEdiError(EdiError):
    """Returned when an EDI pipeline execution trace cannot be found."""

    code: EdiErrorCode = EdiErrorCode.TRACE_NOT_FOUND

    @classmethod
    def for_trace_id(cls, trace_id: str) -> TraceNotFoundEdiError:
        return cls(
            message=f"EDI trace '{trace_id}' not found.",
            details={"trace_id": trace_id},
        )


@dataclass(frozen=True, kw_only=True)
class InvalidPayloadEdiError(EdiError):
    """Returned when an EDI payload or replay request is structurally invalid."""

    code: EdiErrorCode = EdiErrorCode.INVALID_PAYLOAD

    @classmethod
    def with_message(cls, message: str, details: JsonDict | None = None) -> InvalidPayloadEdiError:
        return cls(message=message, details=details or {})


# --- Infrastructural & Pipeline Exceptions ---


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a different payload."""


class OrchestrationError(Exception):
    """Raised when orchestrating an external infrastructure action (like vault creation) fails."""


class VaultError(Exception):
    """Raised when vault operations fail."""


class ResourceNotFoundError(Exception):
    """Raised when an external infrastructure resource is not found."""


class DomainError(SeedworkDomainError):
    """Base class for pipeline/worker exceptions that trigger SQS dead-lettering or retry control."""


class InvalidMessageError(DomainError):
    """Raised when an inbound queue message is permanently malformed or unprocessable.

    Unlike transient infrastructure errors (which should be retried via NACK),
    this exception signals a message that is structurally invalid and should be
    dead-lettered immediately without retry.
    """


class InvalidCertificateActionError(DomainError):
    """Raised when an invalid certificate rotation action is provided."""

    def __init__(self, action: str):
        self._action = action
        super().__init__(
            message=f"Invalid action '{action}'. Must be 'generate' or 'upload'.",
            code=ErrorCode.VALIDATION_FAILED,
            details={"action": action},
        )

    @property
    def action(self) -> str:
        return self._action


class MissingCertificateError(DomainError):
    """Raised when required certificates are missing in worker execution."""


class MissingRoutingInformationError(DomainError):
    """Raised when an EDI message is missing sender/receiver IDs for routing."""

    def __init__(self, trace_id: str):
        self._trace_id = trace_id
        super().__init__(
            message=f"EDI Message {trace_id} is missing sender/receiver IDs for routing.",
            code=ErrorCode.MISSING_ROUTING_INFO,
            details={"trace_id": trace_id},
        )

    @property
    def trace_id(self) -> str:
        return self._trace_id


class RouteNotFoundError(DomainError):
    """Raised when an inbound or outbound route cannot be resolved in pipeline execution."""

    def __init__(self, direction: str, sender_id: str, receiver_id: str):
        super().__init__(
            message=f"No route found for {direction} {sender_id}->{receiver_id}",
            code=ErrorCode.NOT_FOUND,
            details={"direction": direction, "sender_id": sender_id, "receiver_id": receiver_id},
        )


class TradingPartnerInactiveError(DomainError):
    """Raised in pipeline workers when the owning TradingPartner is inactive or missing."""

    def __init__(self, trading_partner_id: str, tenant_id: str, *, status: str = "INACTIVE"):
        self._trading_partner_id = trading_partner_id
        self._tenant_id = tenant_id
        self._status = status
        super().__init__(
            message=(
                f"Trading partner '{trading_partner_id}' for tenant '{tenant_id}' is not active "
                f"(status='{status}')."
            ),
            code=ErrorCode.VALIDATION_FAILED,
            details={
                "trading_partner_id": trading_partner_id,
                "tenant_id": tenant_id,
                "status": status,
            },
        )

    @property
    def trading_partner_id(self) -> str:
        return self._trading_partner_id

    @property
    def tenant_id(self) -> str:
        return self._tenant_id

    @property
    def status(self) -> str:
        return self._status


class TraceNotFoundError(DomainError):
    """Raised when an EDI pipeline trace is not found in worker execution."""

    def __init__(self, trace_id: str):
        self._trace_id = trace_id
        super().__init__(
            message=f"EDI trace '{trace_id}' not found.",
            code=ErrorCode.NOT_FOUND,
            details={"trace_id": trace_id},
        )

    @property
    def trace_id(self) -> str:
        return self._trace_id


class InvalidMessageFormatError(DomainError):
    """Raised when an EDI payload or envelope is structurally invalid or missing required metadata."""

    def __init__(self, message: str):
        super().__init__(message=message, code=ErrorCode.INVALID_PAYLOAD)


class UnresolvableConnectionTypeError(DomainError):
    """Raised when the connection type (e.g., AS2, SFTP) cannot be resolved from the route configuration."""

    def __init__(self, message: str = "Unresolvable connection type from route configuration."):
        super().__init__(message=message, code=ErrorCode.VALIDATION_FAILED)


class OutboundRouteNotFoundError(DomainError):
    """Raised when the outbound EDI header or route config cannot be resolved for a trading partner."""

    def __init__(self, trading_partner_id: str, tenant_id: str):
        super().__init__(
            message=f"No outbound route/header found for trading_partner_id='{trading_partner_id}' and tenant_id='{tenant_id}'.",
            code=ErrorCode.NOT_FOUND,
            details={"trading_partner_id": trading_partner_id, "tenant_id": tenant_id},
        )


class UnresolvableTransactionTypeError(DomainError):
    """Raised when the outbound transform pipeline cannot determine the EDI transaction type."""

    def __init__(self, trace_id: str):
        super().__init__(
            message=f"Cannot determine transaction_type for trace_id='{trace_id}'. "
            "Provide it explicitly in the API request body (transaction_type field) "
            "or configure a concrete transaction_type on the outbound route.",
            code=ErrorCode.VALIDATION_FAILED,
            details={"trace_id": trace_id},
        )


class EdiTransformationError(DomainError):
    """Raised when an EDI payload fails syntax or structural AST transformation."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        self.errors: list[str] = list(errors) if errors else []
        super().__init__(
            message=message,
            code=ErrorCode.TRANSFORMATION_FAILED,
            details={"errors": list(self.errors)} if self.errors else {},
        )


__all__ = [
    "As2ConnectionAlreadyExistsEdiError",
    "As2ConnectionInUseEdiError",
    "As2ConnectionNotFoundEdiError",
    "As2InboundError",
    "As2MdnDispositionModifier",
    "DomainError",
    "EdiError",
    "EdiErrorCode",
    "EdiPartnerError",
    "EdiRoutingError",
    "EdiTransformationError",
    "EdiValidationError",
    "EnvelopeAlreadyExistsEdiError",
    "EnvelopeInUseEdiError",
    "EnvelopeNotFoundEdiError",
    "IdempotencyConflictError",
    "InvalidCertificateActionEdiError",
    "InvalidCertificateActionError",
    "InvalidMessageError",
    "InvalidMessageFormatError",
    "InvalidPayloadEdiError",
    "LocalAs2ProfileAlreadyExistsEdiError",
    "LocalAs2ProfileInUseEdiError",
    "LocalAs2ProfileNotFoundEdiError",
    "MissingCertificateEdiError",
    "MissingCertificateError",
    "MissingRoutingInformationError",
    "OrchestrationError",
    "OutboundRouteAlreadyExistsEdiError",
    "OutboundRouteNotFoundError",
    "PartnerAlreadyExistsEdiError",
    "PartnerInUseEdiError",
    "PartnerNotFoundEdiError",
    "ResourceNotFoundError",
    "Result",
    "RouteNotActiveEdiError",
    "RouteNotFoundEdiError",
    "RouteNotFoundError",
    "SftpConnectionInUseEdiError",
    "SftpConnectionNotFoundEdiError",
    "TraceNotFoundEdiError",
    "TraceNotFoundError",
    "TradingPartnerAlreadyExistsEdiError",
    "TradingPartnerInUseEdiError",
    "TradingPartnerInactiveError",
    "TradingPartnerNotFoundEdiError",
    "UnresolvableConnectionTypeError",
    "UnresolvableTransactionTypeError",
    "VaultError",
]
