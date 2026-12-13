from datetime import UTC, datetime

from seedwork import generate_id
from seedwork.domain.types import JsonValue
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column
from sqlalchemy.sql import text
from sqlalchemy.types import TypeDecorator
from strace.orm import TenantTraceLineageOrmModel, TraceEventMixin

from database.models.common import OutboxMixin, TimestampMixin
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.transaction.enums import MessageStatus

from .mixins import (
    As2ConnectionMixin,
    EdiEnvelopeMixin,
    InboundRouteMixin,
    LocalAs2ProfileMixin,
    OutboundRouteMixin,
    PartnerAccountMixin,
    SftpConnectionMixin,
    TradingPartnerMixin,
    WebhookMixin,
)


class SanitizedText(TypeDecorator[str]):
    """
    Enterprise-grade Text type that enforces PostgreSQL compliance
    by automatically stripping NUL bytes (\\x00) and safely decoding
    bytes with errors='replace'.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: object, dialect: object) -> str | None:
        if value is None:
            return value
        if isinstance(value, bytes):
            return value.replace(b"\x00", b"").decode("utf-8", errors="replace")
        value_str = str(value) if not isinstance(value, str) else value
        return value_str.replace("\x00", "")


class TenantBase(DeclarativeBase):
    __table_args__: dict[str, object] | tuple[object, ...] = {}


class TenantAwareMixin:
    """
    Mixin that adds a `tenant_id` to all tenant-scoped tables.
    Essential for Row-Level Security (RLS) enforcement if needed.
    """

    @declared_attr
    def tenant_id(cls) -> Mapped[str]:
        return mapped_column(
            String(128),
            server_default=text("current_setting('platform.current_tenant_id')::varchar"),
            nullable=False,
            index=True,
        )


# ---------------------------------------------------------------------------
# Replicated Config Models (Read-Only for Workers)
# ---------------------------------------------------------------------------


class LocalAs2Profile(TenantBase, TenantAwareMixin, LocalAs2ProfileMixin, TimestampMixin):
    __tablename__ = "local_as2_profiles"


class TradingPartner(TenantBase, TenantAwareMixin, TradingPartnerMixin, TimestampMixin):
    __tablename__ = "trading_partners"

    __table_args__ = (
        CheckConstraint(
            "functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS')",
            name="chk_trading_partners_ack_mode",
        ),
    )


class As2Connection(TenantBase, TenantAwareMixin, As2ConnectionMixin, TimestampMixin):
    __tablename__ = "as2_connections"

    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    local_profile_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("local_as2_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


class SftpConnection(TenantBase, TenantAwareMixin, SftpConnectionMixin, TimestampMixin):
    __tablename__ = "sftp_connections"

    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


class Webhook(TenantBase, TenantAwareMixin, WebhookMixin, TimestampMixin):
    __tablename__ = "webhooks"


class InboundRoute(TenantBase, TenantAwareMixin, InboundRouteMixin, TimestampMixin):
    __tablename__ = "inbound_routes"

    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    partner_account_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("partner_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    webhook_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("webhooks.id", ondelete="RESTRICT"), nullable=True
    )
    as2_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("as2_connections.id", ondelete="RESTRICT"), nullable=True
    )
    sftp_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("sftp_connections.id", ondelete="RESTRICT"), nullable=True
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
    )


class EdiEnvelope(TenantBase, TenantAwareMixin, EdiEnvelopeMixin, TimestampMixin):
    __tablename__ = "edi_envelopes"

    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("trading_partners.id", ondelete="RESTRICT"),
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
    )


class PartnerAccount(TenantBase, TenantAwareMixin, PartnerAccountMixin, TimestampMixin):
    __tablename__ = "partner_accounts"

    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="chk_partner_accounts_status",
        ),
        Index(
            "ix_partner_accounts_tenant_account_id_lower",
            "tenant_id",
            func.lower(text("account_id")),
        ),
    )


class OutboundRoute(TenantBase, TenantAwareMixin, OutboundRouteMixin, TimestampMixin):
    __tablename__ = "outbound_routes"

    trading_partner_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("trading_partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    partner_account_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("partner_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    edi_envelope_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("edi_envelopes.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    as2_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("as2_connections.id", ondelete="RESTRICT"), nullable=True
    )
    sftp_connection_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("sftp_connections.id", ondelete="RESTRICT"), nullable=True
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
            postgresql_where=text("active = true"),
        ),
    )


# ---------------------------------------------------------------------------
# Domain Models
# ---------------------------------------------------------------------------


class EdiMessage(TenantBase, TenantAwareMixin, TenantTraceLineageOrmModel, TimestampMixin):
    __tablename__ = "edi_messages"

    id: Mapped[str] = mapped_column(
        String(128), primary_key=True, default=lambda: generate_id("edi_msg")
    )
    direction: Mapped[str] = mapped_column(String(50), nullable=False)  # INBOUND, OUTBOUND
    doc_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    connection_type: Mapped[str | None] = mapped_column(String(50), nullable=True)  # AS2, SFTP, FTP

    sender_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    receiver_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gs_sender_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gs_receiver_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mdn_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mdn_mode: Mapped[str | None] = mapped_column(String(50), nullable=True)
    mdn_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    signature_algorithm: Mapped[str | None] = mapped_column(String(50), nullable=True)
    encryption_algorithm: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_details: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    state: Mapped[str | None] = mapped_column(String(255), nullable=True)
    msg_headers: Mapped[str | None] = mapped_column(Text, nullable=True)
    trading_partner_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    as2_connection_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    as2_sender_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    as2_receiver_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    interchange_control_no: Mapped[str | None] = mapped_column(String(255), nullable=True)
    envelope_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    usage_indicator: Mapped[str | None] = mapped_column(String(1), nullable=True)
    transaction_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    format_standard: Mapped[str | None] = mapped_column(String(50), nullable=True)

    edi_data: Mapped[str | None] = mapped_column(SanitizedText, nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default=MessageStatus.RECEIVED)

    __table_args__ = (
        Index("ix_edi_msgs_sender_recv", "sender_id", "receiver_id", "created_at"),
        Index(
            "ix_edi_messages_tenant_dir_ctrl",
            "tenant_id",
            "direction",
            "interchange_control_no",
        ),
        CheckConstraint(
            "(edi_data IS NOT NULL OR storage_uri IS NOT NULL)",
            name="chk_edi_msg_data_or_uri",
        ),
    )


class EdiJson(TenantBase, TenantAwareMixin, TenantTraceLineageOrmModel, TimestampMixin):
    __tablename__ = "edi_json"

    id: Mapped[str] = mapped_column(
        String(128), primary_key=True, default=lambda: generate_id(DomainIdPrefix.EDI_JSON.value)
    )
    direction: Mapped[str] = mapped_column(String(50), nullable=False)  # INBOUND, OUTBOUND
    doc_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    trading_partner_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    partner_account_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    account_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transaction_type: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    standard: Mapped[str | None] = mapped_column(String(50), nullable=True)

    business_metadata: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    payload: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=MessageStatus.TRANSFORMED
    )
    status_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_details: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        Index("ix_edi_json_business_metadata", "business_metadata", postgresql_using="gin"),
        Index("ix_edi_json_trace_doc", "trace_id", "doc_index"),
        Index("ix_edi_json_created_at", "created_at"),
        Index(
            "uq_edi_json_tenant_trace_dir_doc",
            "tenant_id",
            "trace_id",
            "direction",
            "doc_index",
            unique=True,
        ),
        CheckConstraint(
            "(payload IS NOT NULL OR storage_uri IS NOT NULL)",
            name="chk_edi_json_data_or_uri",
        ),
    )


class BusinessJson(TenantBase, TenantAwareMixin, TenantTraceLineageOrmModel, TimestampMixin):
    """Canonical Business JSON Data Plane table (`1 row = 1 business document`)."""

    __tablename__ = "business_json"

    id: Mapped[str] = mapped_column(
        String(128),
        primary_key=True,
        default=lambda: generate_id(DomainIdPrefix.BUSINESS_JSON.value),
    )
    direction: Mapped[str] = mapped_column(String(50), nullable=False)  # INBOUND, OUTBOUND
    doc_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    trading_partner_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    partner_account_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    account_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transaction_type: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    standard: Mapped[str | None] = mapped_column(String(50), nullable=True)
    document_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="1.0", server_default="1.0"
    )

    business_metadata: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    payload: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=MessageStatus.TRANSFORMED
    )
    status_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_details: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        Index("ix_business_json_business_metadata", "business_metadata", postgresql_using="gin"),
        Index("ix_business_json_trace_doc", "trace_id", "doc_index"),
        Index("ix_business_json_created_at", "created_at"),
        Index(
            "uq_business_json_tenant_trace_dir_doc",
            "tenant_id",
            "trace_id",
            "direction",
            "doc_index",
            unique=True,
        ),
        CheckConstraint(
            "(payload IS NOT NULL OR storage_uri IS NOT NULL)",
            name="chk_business_json_data_or_uri",
        ),
    )


class TraceEvent(TenantBase, TenantAwareMixin, TimestampMixin, TraceEventMixin):
    __tablename__ = "trace_events"

    id: Mapped[str] = mapped_column(
        String(128), primary_key=True, default=lambda: generate_id(DomainIdPrefix.EDI_TRACE_EVENT)
    )


class ApiGateway(TenantBase, TenantAwareMixin, TenantTraceLineageOrmModel, TimestampMixin):
    __tablename__ = "api_gateway"

    id: Mapped[str] = mapped_column(
        String(128), primary_key=True, default=lambda: generate_id("edi_api_gw")
    )
    direction: Mapped[str] = mapped_column(String(50), nullable=False)  # INBOUND, OUTBOUND
    doc_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    transaction_type: Mapped[str | None] = mapped_column(String(50), nullable=True)

    webhook_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    http_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_format: Mapped[str | None] = mapped_column(String(50), nullable=True)

    payload: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    response: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_details: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    headers: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default=MessageStatus.RECEIVED)

    __table_args__ = (
        CheckConstraint(
            "(payload IS NOT NULL OR storage_uri IS NOT NULL)",
            name="chk_apigw_data_or_uri",
        ),
    )


class Job(TenantBase, TenantAwareMixin, TimestampMixin):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(
        String(128), primary_key=True, default=lambda: generate_id("edi_job")
    )
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(50), nullable=False)  # TRANSFORM, DELIVER
    status: Mapped[str] = mapped_column(String(50), nullable=False, default=MessageStatus.PENDING)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class DataPlaneOutbox(TenantBase, TenantAwareMixin, OutboxMixin):
    """Data plane outbox for Sync-Dispatch + Sweeper pattern."""

    __tablename__ = "outbox"

    ID_PREFIX = DomainIdPrefix.EDI_DP_OUTBOX.value

    id: Mapped[str] = mapped_column(
        String(128),
        primary_key=True,
        default=lambda: generate_id(DataPlaneOutbox.ID_PREFIX),
    )

    __table_args__ = (
        Index(
            "ix_dp_outbox_pending",
            "status",
            "created_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
    )


class ProcessedEvent(TenantBase, TenantAwareMixin):
    __tablename__ = "events_processed"

    idempotency_key: Mapped[str] = mapped_column(String(255))
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "idempotency_key", name="pk_events_processed"),
    )


class AckReceipt(TenantBase, TenantAwareMixin):
    __tablename__ = "ack_receipts"

    id: Mapped[str] = mapped_column(
        String(128),
        primary_key=True,
        default=lambda: generate_id(DomainIdPrefix.EDI_ACK.value),
    )
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    ack_trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    type: Mapped[str] = mapped_column(String(50), nullable=False)  # MDN, 997, CONTRL
    direction: Mapped[str] = mapped_column(
        String(16), nullable=False, default="OUTBOUND", server_default="OUTBOUND"
    )
    control_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    raw_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    __table_args__ = (
        Index(
            "uq_ack_receipts_outbound_trace_type",
            "tenant_id",
            "trace_id",
            "type",
            unique=True,
            postgresql_where=text("direction = 'OUTBOUND'"),
        ),
        Index(
            "uq_ack_receipts_inbound_trace_ack_ctrl",
            "tenant_id",
            "trace_id",
            "ack_trace_id",
            text("COALESCE(control_number, '')"),
            unique=True,
            postgresql_where=text("direction = 'INBOUND'"),
        ),
    )
