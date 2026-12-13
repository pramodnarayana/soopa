"""Shared SQLAlchemy ORM Mixins for EDI Control Plane and Tenant Data Plane."""

from __future__ import annotations

from datetime import datetime

from seedwork import generate_id
from seedwork.domain.types import JsonDict
from sqlalchemy import (
    Boolean,
    DateTime,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, declared_attr, mapped_column
from sqlalchemy.sql import text

from database.models.common import TimestampMixin
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix


class LocalAs2ProfileMixin(TimestampMixin):
    """Shared columns for LocalAs2Profile across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_LOCAL_AS2_PROFILE.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def as2_id(cls) -> Mapped[str]:
        return mapped_column(String(128), nullable=False)

    @declared_attr
    def environment(cls) -> Mapped[str]:
        return mapped_column(String(16), nullable=False, default="PROD", server_default="PROD")

    @declared_attr
    def is_default(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    @declared_attr
    def public_cert_pem(cls) -> Mapped[str]:
        return mapped_column(Text, nullable=False)

    @declared_attr
    def private_key_vault_ref(cls) -> Mapped[str]:
        return mapped_column(String(512), nullable=False)

    @declared_attr
    def cert_fingerprint_sha256(cls) -> Mapped[str | None]:
        return mapped_column(String(128), nullable=True)

    @declared_attr
    def cert_serial_number(cls) -> Mapped[str | None]:
        return mapped_column(String(128), nullable=True)

    @declared_attr
    def cert_subject_cn(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def cert_not_before(cls) -> Mapped[datetime | None]:
        return mapped_column(DateTime(timezone=True), nullable=True)

    @declared_attr
    def cert_not_after(cls) -> Mapped[datetime | None]:
        return mapped_column(DateTime(timezone=True), nullable=True)

    @declared_attr
    def prev_public_cert_pem(cls) -> Mapped[str | None]:
        return mapped_column(Text, nullable=True)

    @declared_attr
    def prev_private_key_vault_ref(cls) -> Mapped[str | None]:
        return mapped_column(String(512), nullable=True)

    @declared_attr
    def prev_cert_not_after(cls) -> Mapped[datetime | None]:
        return mapped_column(DateTime(timezone=True), nullable=True)

    @declared_attr
    def active(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


class TradingPartnerMixin(TimestampMixin):
    """Shared columns for protocol-agnostic TradingPartner across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_TRADING_PARTNER.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def status(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="ACTIVE", server_default="ACTIVE")

    @declared_attr
    def contact_name(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def contact_email(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def functional_ack_mode(cls) -> Mapped[str]:
        return mapped_column(String(24), nullable=False, default="NONE", server_default="NONE")


class As2ConnectionMixin(TimestampMixin):
    """Shared columns for As2Connection across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_AS2_CONNECTION.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def environment(cls) -> Mapped[str]:
        return mapped_column(String(16), nullable=False, default="PROD", server_default="PROD")

    @declared_attr
    def remote_as2_id(cls) -> Mapped[str]:
        return mapped_column(String(128), nullable=False)

    @declared_attr
    def remote_url(cls) -> Mapped[str]:
        return mapped_column(String(1024), nullable=False)

    @declared_attr
    def remote_signing_cert_pem(cls) -> Mapped[str | None]:
        return mapped_column(Text, nullable=True)

    @declared_attr
    def prev_remote_signing_cert_pem(cls) -> Mapped[str | None]:
        return mapped_column(Text, nullable=True)

    @declared_attr
    def signing_cert_fingerprint_sha256(cls) -> Mapped[str | None]:
        return mapped_column(String(128), nullable=True)

    @declared_attr
    def signing_cert_not_after(cls) -> Mapped[datetime | None]:
        return mapped_column(DateTime(timezone=True), nullable=True)

    @declared_attr
    def remote_encryption_cert_pem(cls) -> Mapped[str | None]:
        return mapped_column(Text, nullable=True)

    @declared_attr
    def prev_remote_encryption_cert_pem(cls) -> Mapped[str | None]:
        return mapped_column(Text, nullable=True)

    @declared_attr
    def encryption_cert_fingerprint_sha256(cls) -> Mapped[str | None]:
        return mapped_column(String(128), nullable=True)

    @declared_attr
    def encryption_cert_not_after(cls) -> Mapped[datetime | None]:
        return mapped_column(DateTime(timezone=True), nullable=True)

    @declared_attr
    def encryption_algorithm(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="AES256", server_default="AES256")

    @declared_attr
    def signature_algorithm(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="SHA256", server_default="SHA256")

    @declared_attr
    def mdn_mode(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="SYNC", server_default="SYNC")

    @declared_attr
    def mdn_signing_algorithm(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="SHA256", server_default="SHA256")

    @declared_attr
    def async_mdn_url(cls) -> Mapped[str | None]:
        return mapped_column(String(1024), nullable=True)

    @declared_attr
    def compression_enabled(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    @declared_attr
    def require_signed_inbound(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    @declared_attr
    def require_encrypted_inbound(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    @declared_attr
    def outbound_auth_vault_ref(cls) -> Mapped[str | None]:
        return mapped_column(String(512), nullable=True)

    @declared_attr
    def active(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


class SftpConnectionMixin(TimestampMixin):
    """Shared columns for SftpConnection across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_SFTP_CONNECTION.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def environment(cls) -> Mapped[str]:
        return mapped_column(String(16), nullable=False, default="PROD", server_default="PROD")

    @declared_attr
    def host(cls) -> Mapped[str]:
        return mapped_column(String(1024), nullable=False)

    @declared_attr
    def port(cls) -> Mapped[int]:
        return mapped_column(Integer, default=22, server_default=text("22"))

    @declared_attr
    def username(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def host_key(cls) -> Mapped[str | None]:
        return mapped_column(Text, nullable=True)

    @declared_attr
    def inbound_remote_path(cls) -> Mapped[str | None]:
        return mapped_column(String(1024), nullable=True)

    @declared_attr
    def outbound_remote_path(cls) -> Mapped[str | None]:
        return mapped_column(String(1024), nullable=True)

    @declared_attr
    def password_encrypted(cls) -> Mapped[str | None]:
        return mapped_column(String(1024), nullable=True)

    @declared_attr
    def credentials_vault_ref(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def active(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


class WebhookMixin(TimestampMixin):
    """Shared columns for Webhook across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_WEBHOOK.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def url(cls) -> Mapped[str]:
        return mapped_column(String(1024), nullable=False)

    @declared_attr
    def auth_header_vault_ref(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def active(cls) -> Mapped[bool]:
        return mapped_column(Boolean, default=False, server_default=text("false"))


class InboundRouteMixin(TimestampMixin):
    """Shared columns for InboundRoute across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_INBOUND_ROUTE.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def isa_sender_id(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def isa_receiver_id(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def gs_sender_id(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def gs_receiver_id(cls) -> Mapped[str | None]:
        return mapped_column(String(255), nullable=True)

    @declared_attr
    def transaction_type(cls) -> Mapped[str | None]:
        return mapped_column(String(50), nullable=True)

    @declared_attr
    def content_match_rule(cls) -> Mapped[JsonDict | None]:
        return mapped_column(JSONB(none_as_null=True), nullable=True)

    @declared_attr
    def processing_mode(cls) -> Mapped[str]:
        return mapped_column(String(50), nullable=False, server_default="TRANSFORM")

    @declared_attr
    def connection_type(cls) -> Mapped[str]:
        return mapped_column(String(50), nullable=False, server_default="WEBHOOK")

    @declared_attr
    def active(cls) -> Mapped[bool]:
        return mapped_column(Boolean, default=True, server_default=text("true"))

    @declared_attr
    def functional_ack_mode(cls) -> Mapped[str | None]:
        return mapped_column(String(24), nullable=True, default=None)

    @declared_attr
    def webhook_payload_format(cls) -> Mapped[str]:
        return mapped_column(
            String(32), nullable=False, default="EDI_JSON", server_default="EDI_JSON"
        )


class EdiEnvelopeMixin(TimestampMixin):
    """Shared columns for multi-standard EDI Envelopes (ANSI X12 & EDIFACT)."""

    ID_PREFIX = DomainIdPrefix.EDI_ENVELOPE.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def standard(cls) -> Mapped[str]:
        return mapped_column(String(16), nullable=False, default="X12", server_default="X12")

    @declared_attr
    def version(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="005010", server_default="005010")

    @declared_attr
    def usage_indicator(cls) -> Mapped[str]:
        return mapped_column(String(1), nullable=False, default="P", server_default="P")

    @declared_attr
    def interchange_sender_qualifier(cls) -> Mapped[str]:
        return mapped_column(String(4), nullable=False, default="ZZ", server_default="ZZ")

    @declared_attr
    def interchange_sender_id(cls) -> Mapped[str]:
        return mapped_column(String(64), nullable=False)

    @declared_attr
    def interchange_receiver_qualifier(cls) -> Mapped[str]:
        return mapped_column(String(4), nullable=False, default="01", server_default="01")

    @declared_attr
    def interchange_receiver_id(cls) -> Mapped[str]:
        return mapped_column(String(64), nullable=False)

    @declared_attr
    def gs_sender_id(cls) -> Mapped[str | None]:
        return mapped_column(String(64), nullable=True)

    @declared_attr
    def gs_receiver_id(cls) -> Mapped[str | None]:
        return mapped_column(String(64), nullable=True)

    @declared_attr
    def syntax_identifier(cls) -> Mapped[str | None]:
        return mapped_column(String(16), nullable=True)

    @declared_attr
    def segment_terminator(cls) -> Mapped[str | None]:
        return mapped_column(String(4), nullable=True)

    @declared_attr
    def element_separator(cls) -> Mapped[str | None]:
        return mapped_column(String(4), nullable=True)

    @declared_attr
    def subelement_separator(cls) -> Mapped[str | None]:
        return mapped_column(String(4), nullable=True)


class OutboundRouteMixin(TimestampMixin):
    """Shared columns for OutboundRoute (Delivery Config) across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_OUTBOUND_ROUTE.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def transaction_type(cls) -> Mapped[str]:
        return mapped_column(String(50), nullable=False, default="*", server_default="*")

    @declared_attr
    def connection_type(cls) -> Mapped[str]:
        return mapped_column(String(50), nullable=False, server_default="AS2")

    @declared_attr
    def active(cls) -> Mapped[bool]:
        return mapped_column(Boolean, default=True, server_default=text("true"))


class PartnerAccountMixin(TimestampMixin):
    """Shared columns for PartnerAccount across Global and Tenant schemas."""

    ID_PREFIX = DomainIdPrefix.EDI_PARTNER_ACCOUNT.value

    @declared_attr
    def id(cls) -> Mapped[str]:
        return mapped_column(
            String(128), primary_key=True, default=lambda: generate_id(cls.ID_PREFIX)
        )

    @declared_attr
    def account_id(cls) -> Mapped[str]:
        return mapped_column(String(128), nullable=False)

    @declared_attr
    def name(cls) -> Mapped[str]:
        return mapped_column(String(255), nullable=False)

    @declared_attr
    def status(cls) -> Mapped[str]:
        return mapped_column(String(32), nullable=False, default="ACTIVE", server_default="ACTIVE")
