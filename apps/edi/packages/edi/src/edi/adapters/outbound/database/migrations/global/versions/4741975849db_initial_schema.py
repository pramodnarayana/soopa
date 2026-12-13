"""initial_schema

Revision ID: 4741975849db
Revises:
Create Date: 2026-08-06 16:26:20.679946

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "4741975849db"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema (V1 Self-Service EDI Control Plane)."""
    op.create_table(
        "edi_settings",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
        schema="edi",
    )
    op.create_table(
        "local_as2_profiles",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("as2_id", sa.String(length=128), nullable=False),
        sa.Column("environment", sa.String(length=16), server_default="PROD", nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("public_cert_pem", sa.Text(), nullable=False),
        sa.Column("private_key_vault_ref", sa.String(length=512), nullable=False),
        sa.Column("cert_fingerprint_sha256", sa.String(length=128), nullable=True),
        sa.Column("cert_serial_number", sa.String(length=128), nullable=True),
        sa.Column("cert_subject_cn", sa.String(length=255), nullable=True),
        sa.Column("cert_not_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cert_not_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("prev_public_cert_pem", sa.Text(), nullable=True),
        sa.Column("prev_private_key_vault_ref", sa.String(length=512), nullable=True),
        sa.Column("prev_cert_not_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_local_as2_profiles_tenant_id"),
        "local_as2_profiles",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_local_as2_profiles_deleted_at"),
        "local_as2_profiles",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        "uq_local_as2_profile_tenant_as2_id",
        "local_as2_profiles",
        ["tenant_id", "as2_id"],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_local_as2_default_per_env",
        "local_as2_profiles",
        ["tenant_id", "environment"],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("is_default = true AND deleted_at IS NULL"),
    )
    op.create_table(
        "trading_partners",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="ACTIVE", nullable=False),
        sa.Column("contact_name", sa.String(length=255), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column(
            "functional_ack_mode", sa.String(length=24), server_default="NONE", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS')",
            name="chk_trading_partners_ack_mode",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_trading_partners_tenant_id"),
        "trading_partners",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_trading_partners_deleted_at"),
        "trading_partners",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        "uq_trading_partner_tenant_name_active",
        "trading_partners",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "as2_connections",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("trading_partner_id", sa.String(length=128), nullable=False),
        sa.Column("local_profile_id", sa.String(length=128), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("environment", sa.String(length=16), server_default="PROD", nullable=False),
        sa.Column("remote_as2_id", sa.String(length=128), nullable=False),
        sa.Column("remote_url", sa.String(length=1024), nullable=False),
        sa.Column("remote_signing_cert_pem", sa.Text(), nullable=True),
        sa.Column("prev_remote_signing_cert_pem", sa.Text(), nullable=True),
        sa.Column("signing_cert_fingerprint_sha256", sa.String(length=128), nullable=True),
        sa.Column("signing_cert_not_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remote_encryption_cert_pem", sa.Text(), nullable=True),
        sa.Column("prev_remote_encryption_cert_pem", sa.Text(), nullable=True),
        sa.Column("encryption_cert_fingerprint_sha256", sa.String(length=128), nullable=True),
        sa.Column("encryption_cert_not_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "encryption_algorithm", sa.String(length=32), server_default="AES256", nullable=False
        ),
        sa.Column(
            "signature_algorithm", sa.String(length=32), server_default="SHA256", nullable=False
        ),
        sa.Column("mdn_mode", sa.String(length=32), server_default="SYNC", nullable=False),
        sa.Column(
            "mdn_signing_algorithm", sa.String(length=32), server_default="SHA256", nullable=False
        ),
        sa.Column("async_mdn_url", sa.String(length=1024), nullable=True),
        sa.Column(
            "compression_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "require_signed_inbound", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "require_encrypted_inbound",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("outbound_auth_vault_ref", sa.String(length=512), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(
            ["trading_partner_id"], ["edi.trading_partners.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["local_profile_id"], ["edi.local_as2_profiles.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_as2_connections_tenant_id"),
        "as2_connections",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_as2_connections_deleted_at"),
        "as2_connections",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_as2_connections_trading_partner_id"),
        "as2_connections",
        ["trading_partner_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_as2_connections_local_profile_id"),
        "as2_connections",
        ["local_profile_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        "uq_as2_connection_tenant_local_remote",
        "as2_connections",
        ["tenant_id", "local_profile_id", "remote_as2_id"],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "sftp_connections",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("trading_partner_id", sa.String(length=128), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("environment", sa.String(length=16), server_default="PROD", nullable=False),
        sa.Column("host", sa.String(length=1024), nullable=False),
        sa.Column("port", sa.Integer(), server_default=sa.text("22"), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("host_key", sa.Text(), nullable=True),
        sa.Column("inbound_remote_path", sa.String(length=1024), nullable=True),
        sa.Column("outbound_remote_path", sa.String(length=1024), nullable=True),
        sa.Column("password_encrypted", sa.String(length=1024), nullable=True),
        sa.Column("credentials_vault_ref", sa.String(length=255), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(
            ["trading_partner_id"], ["edi.trading_partners.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_sftp_connections_deleted_at"),
        "sftp_connections",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_sftp_connections_tenant_id"),
        "sftp_connections",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_sftp_connections_trading_partner_id"),
        "sftp_connections",
        ["trading_partner_id"],
        unique=False,
        schema="edi",
    )
    op.create_table(
        "edi_envelopes",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("trading_partner_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("standard", sa.String(length=16), server_default="X12", nullable=False),
        sa.Column("version", sa.String(length=32), server_default="005010", nullable=False),
        sa.Column("usage_indicator", sa.String(length=1), server_default="P", nullable=False),
        sa.Column(
            "interchange_sender_qualifier", sa.String(length=4), server_default="ZZ", nullable=False
        ),
        sa.Column("interchange_sender_id", sa.String(length=64), nullable=False),
        sa.Column(
            "interchange_receiver_qualifier",
            sa.String(length=4),
            server_default="01",
            nullable=False,
        ),
        sa.Column("interchange_receiver_id", sa.String(length=64), nullable=False),
        sa.Column("gs_sender_id", sa.String(length=64), nullable=True),
        sa.Column("gs_receiver_id", sa.String(length=64), nullable=True),
        sa.Column("syntax_identifier", sa.String(length=16), nullable=True),
        sa.Column("segment_terminator", sa.String(length=4), nullable=True),
        sa.Column("element_separator", sa.String(length=4), nullable=True),
        sa.Column("subelement_separator", sa.String(length=4), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.CheckConstraint("standard IN ('X12', 'EDIFACT')", name="chk_edi_envelopes_standard"),
        sa.CheckConstraint(
            "usage_indicator IN ('P', 'T')", name="chk_edi_envelopes_usage_indicator"
        ),
        sa.CheckConstraint(
            "standard != 'X12' OR (gs_sender_id IS NOT NULL AND gs_receiver_id IS NOT NULL AND syntax_identifier IS NULL)",
            name="chk_edi_envelopes_x12_requires_gs",
        ),
        sa.CheckConstraint(
            "standard != 'EDIFACT' OR (syntax_identifier IS NOT NULL AND gs_sender_id IS NULL AND gs_receiver_id IS NULL)",
            name="chk_edi_envelopes_edifact_requires_syntax",
        ),
        sa.ForeignKeyConstraint(
            ["trading_partner_id"], ["edi.trading_partners.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_edi_envelopes_deleted_at"),
        "edi_envelopes",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_edi_envelopes_tenant_id"),
        "edi_envelopes",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_edi_envelopes_trading_partner_id"),
        "edi_envelopes",
        ["trading_partner_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        "uq_edi_envelopes_partner_name_active",
        "edi_envelopes",
        ["tenant_id", "trading_partner_id", sa.text("lower(name)")],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "partner_accounts",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("trading_partner_id", sa.String(length=128), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("account_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="ACTIVE", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="chk_partner_accounts_status"),
        sa.ForeignKeyConstraint(
            ["trading_partner_id"], ["edi.trading_partners.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_partner_accounts_deleted_at"),
        "partner_accounts",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_partner_accounts_tenant_id"),
        "partner_accounts",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_partner_accounts_trading_partner_id"),
        "partner_accounts",
        ["trading_partner_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        "uq_partner_accounts_tenant_account_id_active",
        "partner_accounts",
        ["tenant_id", sa.text("lower(account_id)")],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "outbox",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("trace_id", sa.String(length=128), nullable=True),
        sa.Column("correlation_id", sa.String(length=255), nullable=True),
        sa.Column("lane", sa.String(length=32), server_default="realtime", nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_reason", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("owner_token", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_outbox_tenant_id"), "outbox", ["tenant_id"], unique=False, schema="edi"
    )
    op.create_index(
        op.f("ix_edi_outbox_trace_id"), "outbox", ["trace_id"], unique=False, schema="edi"
    )
    op.create_index(
        "ix_global_outbox_pending",
        "outbox",
        ["status", "created_at"],
        unique=False,
        schema="edi",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_table(
        "inbound_routes",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("trading_partner_id", sa.String(length=128), nullable=False),
        sa.Column("partner_account_id", sa.String(length=128), nullable=True),
        sa.Column("webhook_id", sa.String(length=128), nullable=True),
        sa.Column("as2_connection_id", sa.String(length=128), nullable=True),
        sa.Column("sftp_connection_id", sa.String(length=128), nullable=True),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("isa_sender_id", sa.String(length=255), nullable=True),
        sa.Column("isa_receiver_id", sa.String(length=255), nullable=True),
        sa.Column("gs_sender_id", sa.String(length=255), nullable=True),
        sa.Column("gs_receiver_id", sa.String(length=255), nullable=True),
        sa.Column("transaction_type", sa.String(length=50), nullable=True),
        sa.Column("content_match_rule", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "processing_mode", sa.String(length=50), server_default="TRANSFORM", nullable=False
        ),
        sa.Column(
            "connection_type", sa.String(length=50), server_default="WEBHOOK", nullable=False
        ),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("functional_ack_mode", sa.String(length=24), nullable=True),
        sa.Column(
            "webhook_payload_format",
            sa.String(length=32),
            server_default="EDI_JSON",
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "(webhook_id IS NOT NULL)::int + (as2_connection_id IS NOT NULL)::int + (sftp_connection_id IS NOT NULL)::int = 1",
            name="chk_inbound_routes_exactly_one_dest",
        ),
        sa.CheckConstraint(
            "processing_mode != 'PASSTHROUGH' OR content_match_rule IS NULL",
            name="chk_inbound_routes_content_rule_requires_transform",
        ),
        sa.CheckConstraint(
            "functional_ack_mode IS NULL OR functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS')",
            name="chk_inbound_routes_ack_mode",
        ),
        sa.CheckConstraint(
            "webhook_payload_format IN ('EDI_JSON', 'BUSINESS_JSON')",
            name="chk_inbound_routes_webhook_payload_format",
        ),
        sa.ForeignKeyConstraint(
            ["trading_partner_id"], ["edi.trading_partners.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["partner_account_id"], ["edi.partner_accounts.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["as2_connection_id"], ["edi.as2_connections.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["sftp_connection_id"], ["edi.sftp_connections.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_inbound_routes_deleted_at"),
        "inbound_routes",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_inbound_routes_tenant_id"),
        "inbound_routes",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_inbound_routes_trading_partner_id"),
        "inbound_routes",
        ["trading_partner_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_inbound_routes_partner_account_id"),
        "inbound_routes",
        ["partner_account_id"],
        unique=False,
        schema="edi",
    )
    op.create_table(
        "outbound_routes",
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("trading_partner_id", sa.String(length=128), nullable=False),
        sa.Column("partner_account_id", sa.String(length=128), nullable=True),
        sa.Column("edi_envelope_id", sa.String(length=128), nullable=True),
        sa.Column("as2_connection_id", sa.String(length=128), nullable=True),
        sa.Column("sftp_connection_id", sa.String(length=128), nullable=True),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("transaction_type", sa.String(length=50), server_default="*", nullable=False),
        sa.Column("connection_type", sa.String(length=50), server_default="AS2", nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "(as2_connection_id IS NOT NULL)::int + (sftp_connection_id IS NOT NULL)::int = 1",
            name="chk_outbound_routes_exactly_one_dest",
        ),
        sa.ForeignKeyConstraint(
            ["trading_partner_id"], ["edi.trading_partners.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["partner_account_id"], ["edi.partner_accounts.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["edi_envelope_id"], ["edi.edi_envelopes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["as2_connection_id"], ["edi.as2_connections.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["sftp_connection_id"], ["edi.sftp_connections.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_outbound_routes_deleted_at"),
        "outbound_routes",
        ["deleted_at"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_outbound_routes_tenant_id"),
        "outbound_routes",
        ["tenant_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_outbound_routes_trading_partner_id"),
        "outbound_routes",
        ["trading_partner_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_outbound_routes_partner_account_id"),
        "outbound_routes",
        ["partner_account_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        op.f("ix_edi_outbound_routes_edi_envelope_id"),
        "outbound_routes",
        ["edi_envelope_id"],
        unique=False,
        schema="edi",
    )
    op.create_index(
        "ix_outbound_routes_unique_partner_account_txn",
        "outbound_routes",
        [
            "tenant_id",
            "trading_partner_id",
            sa.text("COALESCE(partner_account_id, '')"),
            "transaction_type",
        ],
        unique=True,
        schema="edi",
        postgresql_where=sa.text("active = true AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("outbound_routes", schema="edi")
    op.drop_table("inbound_routes", schema="edi")
    op.drop_table("outbox", schema="edi")
    op.drop_table("partner_accounts", schema="edi")
    op.drop_table("edi_envelopes", schema="edi")
    op.drop_table("sftp_connections", schema="edi")
    op.drop_table("as2_connections", schema="edi")
    op.drop_table("trading_partners", schema="edi")
    op.drop_table("local_as2_profiles", schema="edi")
    op.drop_table("edi_settings", schema="edi")
