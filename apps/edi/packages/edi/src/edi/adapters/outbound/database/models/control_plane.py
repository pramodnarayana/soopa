"""Global Control Plane SQLAlchemy ORM Models (`edi.*` schema)."""

from __future__ import annotations

from seedwork.utils import generate_id
from sqlalchemy import CheckConstraint, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from database.models.common import OutboxMixin, SoftDeleteMixin, TimestampMixin
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix

from .base import EdiGlobalBase
from .mixins import (
    As2ConnectionMixin,
    EdiEnvelopeMixin,
    InboundRouteMixin,
    LocalAs2ProfileMixin,
    OutboundRouteMixin,
    PartnerAccountMixin,
    SftpConnectionMixin,
    TradingPartnerMixin,
)


class LocalAs2Profile(EdiGlobalBase, LocalAs2ProfileMixin, TimestampMixin, SoftDeleteMixin):
    """Tenant-owned Soopa-hosted AS2 station/mailbox."""

    __tablename__ = "local_as2_profiles"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    __table_args__ = (
        Index(
            "uq_local_as2_profile_tenant_as2_id",
            "tenant_id",
            "as2_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_local_as2_default_per_env",
            "tenant_id",
            "environment",
            unique=True,
            postgresql_where=text("is_default = true AND deleted_at IS NULL"),
        ),
        {"schema": "edi"},
    )


class TradingPartner(EdiGlobalBase, TradingPartnerMixin, TimestampMixin, SoftDeleteMixin):
    """Protocol-agnostic external company identity."""

    __tablename__ = "trading_partners"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    __table_args__ = (
        CheckConstraint(
            "functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS')",
            name="chk_trading_partners_ack_mode",
        ),
        Index(
            "uq_trading_partner_tenant_name_active",
            "tenant_id",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"schema": "edi"},
    )


class As2Connection(EdiGlobalBase, As2ConnectionMixin, TimestampMixin, SoftDeleteMixin):
    """Bilateral AS2 transport channel linking a TradingPartner to a LocalAs2Profile."""

    __tablename__ = "as2_connections"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    local_profile_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.local_as2_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        Index(
            "uq_as2_connection_tenant_local_remote",
            "tenant_id",
            "local_profile_id",
            "remote_as2_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"schema": "edi"},
    )


class SftpConnection(EdiGlobalBase, SftpConnectionMixin, TimestampMixin, SoftDeleteMixin):
    """SFTP transport channel attached to a TradingPartner."""

    __tablename__ = "sftp_connections"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    __table_args__ = ({"schema": "edi"},)


class InboundRoute(EdiGlobalBase, InboundRouteMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "inbound_routes"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    partner_account_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("edi.partner_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    webhook_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    as2_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("edi.as2_connections.id", ondelete="RESTRICT"), nullable=True
    )
    sftp_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("edi.sftp_connections.id", ondelete="RESTRICT"), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "(webhook_id IS NOT NULL)::int + (as2_connection_id IS NOT NULL)::int + (sftp_connection_id IS NOT NULL)::int = 1",
            name="chk_inbound_routes_exactly_one_dest",
        ),
        CheckConstraint(
            "processing_mode != 'PASSTHROUGH' OR content_match_rule IS NULL",
            name="chk_inbound_routes_content_rule_requires_transform",
        ),
        CheckConstraint(
            "functional_ack_mode IS NULL OR functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS')",
            name="chk_inbound_routes_ack_mode",
        ),
        CheckConstraint(
            "webhook_payload_format IN ('EDI_JSON', 'BUSINESS_JSON')",
            name="chk_inbound_routes_webhook_payload_format",
        ),
        {"schema": "edi"},
    )


class EdiEnvelope(EdiGlobalBase, EdiEnvelopeMixin, TimestampMixin, SoftDeleteMixin):
    """Multi-standard EDI interchange envelope profile (ANSI X12 & EDIFACT)."""

    __tablename__ = "edi_envelopes"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        CheckConstraint(
            "standard IN ('X12', 'EDIFACT')",
            name="chk_edi_envelopes_standard",
        ),
        CheckConstraint(
            "usage_indicator IN ('P', 'T')",
            name="chk_edi_envelopes_usage_indicator",
        ),
        CheckConstraint(
            "standard != 'X12' OR (gs_sender_id IS NOT NULL AND gs_receiver_id IS NOT NULL AND syntax_identifier IS NULL)",
            name="chk_edi_envelopes_x12_requires_gs",
        ),
        CheckConstraint(
            "standard != 'EDIFACT' OR (syntax_identifier IS NOT NULL AND gs_sender_id IS NULL AND gs_receiver_id IS NULL)",
            name="chk_edi_envelopes_edifact_requires_syntax",
        ),
        Index(
            "uq_edi_envelopes_partner_name_active",
            "tenant_id",
            "trading_partner_id",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"schema": "edi"},
    )


class PartnerAccount(EdiGlobalBase, PartnerAccountMixin, TimestampMixin, SoftDeleteMixin):
    """Pure agreed TMS business Account identity under a TradingPartner."""

    __tablename__ = "partner_accounts"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="chk_partner_accounts_status",
        ),
        Index(
            "uq_partner_accounts_tenant_account_id_active",
            "tenant_id",
            func.lower(text("account_id")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"schema": "edi"},
    )


class OutboundRoute(EdiGlobalBase, OutboundRouteMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "outbound_routes"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("edi.trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    partner_account_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("edi.partner_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    edi_envelope_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("edi.edi_envelopes.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    as2_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("edi.as2_connections.id", ondelete="RESTRICT"), nullable=True
    )
    sftp_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("edi.sftp_connections.id", ondelete="RESTRICT"), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "(as2_connection_id IS NOT NULL)::int + (sftp_connection_id IS NOT NULL)::int = 1",
            name="chk_outbound_routes_exactly_one_dest",
        ),
        Index(
            "ix_outbound_routes_unique_partner_account_txn",
            "tenant_id",
            "trading_partner_id",
            text("COALESCE(partner_account_id, '')"),
            "transaction_type",
            unique=True,
            postgresql_where=text("active = true AND deleted_at IS NULL"),
        ),
        {"schema": "edi"},
    )


class ControlPlaneOutbox(EdiGlobalBase, OutboxMixin):
    __tablename__ = "outbox"
    ID_PREFIX = DomainIdPrefix.EDI_CP_OUTBOX.value

    id: Mapped[str] = mapped_column(
        String(128),
        primary_key=True,
        default=lambda: generate_id(ControlPlaneOutbox.ID_PREFIX),
    )
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    __table_args__ = (
        Index(
            "ix_global_outbox_pending",
            "status",
            "created_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
        {"schema": "edi"},
    )
