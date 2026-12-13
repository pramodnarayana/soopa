#!/usr/bin/env python3
"""
Enterprise Schema Drift Reconciliation Utility.

Safely reconciles amended single-migration file definitions (such as renamed tables
or added capabilities) directly into the local PostgreSQL database without wiping
developer data or cascading schema destruction.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from collections.abc import Mapping, Sequence

import structlog
from database.provider import DatabaseProvider
from database.shard_discovery import (
    collect_prefixed_shard_overrides,
    fetch_prefixed_shard_urls,
)
from identity.domain.identity_context import PLATFORM_TENANT_ID
from seedwork.infra.config import load_settings_safely
from seedwork.infra.config_models import PlatformDatabaseSettings
from sqlalchemy import Column, Index, MetaData, String, Table, column, literal, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.schema import CreateIndex

logger = structlog.get_logger(__name__)

SUPPORTED_RECONCILE_DOMAINS: tuple[str, ...] = ("all", "platform", "identity", "ip", "edi")
RECONCILABLE_APP_DOMAINS: frozenset[str] = frozenset({"ip", "edi"})
IP_SHARD_PREFIX = "ip_"
IP_DEFAULT_SHARD_ID = "ip_shard_1"
IP_DEFAULT_DSN_ENV_VAR = "IP_DATABASE_URL"
EDI_SHARD_PREFIX = "edi_"
EDI_DEFAULT_SHARD_ID = "edi_shard_1"
EDI_DEFAULT_DSN_ENV_VAR = "EDI_DATABASE_URL"
RECONCILE_BATCH_SIZE = 500
RECONCILE_BATCH_YIELD_SECONDS = 0.1


def validate_reconcile_domain(domain: str) -> str:
    """Normalize and validate ``domain`` against supported reconciliation targets."""
    normalized = domain.strip().lower()
    if normalized not in SUPPORTED_RECONCILE_DOMAINS:
        supported_csv = ", ".join(SUPPORTED_RECONCILE_DOMAINS)
        raise ValueError(
            f"Unsupported reconciliation domain {domain!r}. Supported domains: {supported_csv}"
        )
    return normalized


def _load_database_settings(*, skip_dotenv: bool) -> PlatformDatabaseSettings:
    """Load database settings from process environment, optionally skipping ``.env`` hydration."""
    if skip_dotenv:
        return PlatformDatabaseSettings()
    return load_settings_safely(PlatformDatabaseSettings)


async def _execute_chunked_mutation(
    session: AsyncSession,
    statement_sql: str,
    *,
    batch_size: int = RECONCILE_BATCH_SIZE,
    params: Mapping[str, object] | None = None,
) -> int:
    """Executes a bounded CTE UPDATE/DELETE loop, committing and yielding after every batch."""
    total_affected = 0
    stmt = text(statement_sql)
    bind_params: dict[str, object] = {"batch_size": batch_size}
    if params is not None:
        bind_params.update(params)
    while True:
        res = await session.execute(stmt, bind_params)
        affected = len(res.all())
        await session.commit()
        if affected == 0:
            break
        total_affected += affected
        await asyncio.sleep(RECONCILE_BATCH_YIELD_SECONDS)
    return total_affected


async def resolve_domain_shard_urls(
    global_url: str,
    settings: PlatformDatabaseSettings,
    environ: Mapping[str, str],
    *,
    shard_prefix: str,
    default_shard_id: str,
    default_dsn_env_var: str,
) -> list[str]:
    """Discover and deduplicate all shard URLs for a bounded context."""
    overrides = collect_prefixed_shard_overrides(
        environ,
        settings.shard_overrides,
        shard_prefix=shard_prefix,
        default_shard_id=default_shard_id,
        default_dsn_env_var=default_dsn_env_var,
    )
    return await fetch_prefixed_shard_urls(
        global_url,
        overrides,
        shard_prefix=shard_prefix,
    )


async def resolve_ip_shard_urls(
    global_url: str,
    settings: PlatformDatabaseSettings,
    environ: Mapping[str, str],
) -> list[str]:
    """Discover and deduplicate all IP shard URLs using the migration runner's override logic."""
    return await resolve_domain_shard_urls(
        global_url,
        settings,
        environ,
        shard_prefix=IP_SHARD_PREFIX,
        default_shard_id=IP_DEFAULT_SHARD_ID,
        default_dsn_env_var=IP_DEFAULT_DSN_ENV_VAR,
    )


async def resolve_edi_shard_urls(
    global_url: str,
    settings: PlatformDatabaseSettings,
    environ: Mapping[str, str],
) -> list[str]:
    """Discover and deduplicate all EDI shard URLs using the migration runner's override logic."""
    return await resolve_domain_shard_urls(
        global_url,
        settings,
        environ,
        shard_prefix=EDI_SHARD_PREFIX,
        default_shard_id=EDI_DEFAULT_SHARD_ID,
        default_dsn_env_var=EDI_DEFAULT_DSN_ENV_VAR,
    )


async def _reconcile_identity_gold_standard_schema(session: AsyncSession) -> None:
    """Idempotently reconciles IdP-agnostic Identity & Multi-Tier Authorization schema upgrades."""
    await session.execute(text("CREATE EXTENSION IF NOT EXISTS ltree;"))
    await session.execute(
        text(
            """
            ALTER TABLE identity.tenants
                ADD COLUMN IF NOT EXISTS parent_tenant_id VARCHAR(128) REFERENCES identity.tenants(id) ON DELETE RESTRICT,
                ADD COLUMN IF NOT EXISTS hierarchy_path ltree,
                ADD COLUMN IF NOT EXISTS tier_type VARCHAR(32) NOT NULL DEFAULT 'ORGANIZATION',
                ADD COLUMN IF NOT EXISTS isolation_mode VARCHAR(32) NOT NULL DEFAULT 'POOLED_REALM',
                ADD COLUMN IF NOT EXISTS idp_realm_name VARCHAR(128),
                ADD COLUMN IF NOT EXISTS block_parent_inheritance BOOLEAN NOT NULL DEFAULT false,
                ADD COLUMN IF NOT EXISTS tokens_valid_after TIMESTAMPTZ NOT NULL DEFAULT '1970-01-01T00:00:00Z'::timestamptz,
                DROP COLUMN IF EXISTS idp_tenant_id;
            """
        )
    )
    await session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_tenants_parent_status ON identity.tenants (parent_tenant_id, status);"
        )
    )
    await session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_tenants_hierarchy_path_gist ON identity.tenants USING gist (hierarchy_path);"
        )
    )
    await session.execute(text("DROP INDEX IF EXISTS identity.uq_tenants_dedicated_idp_realm;"))
    await session.execute(
        text(
            """
            CREATE UNIQUE INDEX uq_tenants_dedicated_idp_realm
            ON identity.tenants (idp_realm_name)
            WHERE isolation_mode = 'DEDICATED_IDP_ORG'
              AND idp_realm_name IS NOT NULL
              AND deleted_at IS NULL;
            """
        )
    )
    await session.execute(
        text(
            """
            ALTER TABLE identity.users
                ADD COLUMN IF NOT EXISTS tokens_valid_after TIMESTAMPTZ NOT NULL DEFAULT '1970-01-01T00:00:00Z'::timestamptz,
                ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;
            """
        )
    )
    await session.execute(
        text(
            """
            ALTER TABLE identity.tenant_users
                ADD COLUMN IF NOT EXISTS scope VARCHAR(16) NOT NULL DEFAULT 'DIRECT',
                ADD COLUMN IF NOT EXISTS status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
                ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ,
                ALTER COLUMN updated_at SET DEFAULT now(),
                DROP COLUMN IF EXISTS role;
            """
        )
    )
    await session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_tenant_users_tenant_status ON identity.tenant_users (tenant_id, status);"
        )
    )
    await session.execute(
        text(
            """
            ALTER TABLE identity.roles
                ADD COLUMN IF NOT EXISTS deny_capabilities VARCHAR[] NOT NULL DEFAULT '{}'::varchar[],
                ADD COLUMN IF NOT EXISTS is_system BOOLEAN NOT NULL DEFAULT false;
            """
        )
    )
    await session.execute(
        text("ALTER TABLE identity.user_roles ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;")
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_user_roles_user_tenant_covering
            ON identity.user_roles (user_id, tenant_id) INCLUDE (role_id, expires_at);
            """
        )
    )
    await session.execute(
        text(
            """
            ALTER TABLE identity.api_tokens
                ADD COLUMN IF NOT EXISTS scopes VARCHAR[] NOT NULL DEFAULT '{}'::varchar[];
            """
        )
    )
    await session.execute(text("DROP TABLE IF EXISTS identity.api_keys;"))
    await session.execute(
        text(
            """
            ALTER TABLE identity.capabilities
                ADD COLUMN IF NOT EXISTS requires_mfa BOOLEAN NOT NULL DEFAULT false,
                ADD COLUMN IF NOT EXISTS machine_allowed BOOLEAN NOT NULL DEFAULT true,
                ADD COLUMN IF NOT EXISTS tier_scope VARCHAR(32) NOT NULL DEFAULT 'TENANT';
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity.external_identities (
                id VARCHAR(128) NOT NULL PRIMARY KEY,
                user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
                idp_issuer VARCHAR(255) NOT NULL,
                idp_subject VARCHAR(255) NOT NULL,
                idp_realm_name VARCHAR(128),
                linked_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_identity_external_identities_user_id ON identity.external_identities (user_id);"
        )
    )
    await session.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_external_identities_issuer_subject
            ON identity.external_identities (idp_issuer, idp_subject) INCLUDE (user_id);
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity.trusted_issuers (
                issuer VARCHAR(255) NOT NULL PRIMARY KEY,
                jwks_uri VARCHAR(512) NOT NULL,
                jwks_host_header VARCHAR(255),
                allowed_audiences VARCHAR[] NOT NULL DEFAULT '{}'::varchar[],
                is_active BOOLEAN NOT NULL DEFAULT true,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity.email_domain_routes (
                domain VARCHAR(255) NOT NULL PRIMARY KEY,
                tenant_id VARCHAR(128) NOT NULL REFERENCES identity.tenants(id) ON DELETE CASCADE,
                idp_issuer VARCHAR(255) NOT NULL,
                idp_realm_name VARCHAR(128) NOT NULL,
                sso_enforced BOOLEAN NOT NULL DEFAULT false,
                verified_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_identity_email_domain_routes_tenant_id ON identity.email_domain_routes (tenant_id);"
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity.resource_grants (
                id VARCHAR(128) NOT NULL PRIMARY KEY,
                tenant_id VARCHAR(128) NOT NULL REFERENCES identity.tenants(id) ON DELETE CASCADE,
                resource_type VARCHAR(128) NOT NULL,
                resource_id VARCHAR(255) NOT NULL,
                relation VARCHAR(64) NOT NULL,
                subject_type VARCHAR(32) NOT NULL,
                subject_id VARCHAR(255) NOT NULL,
                effect VARCHAR(16) NOT NULL DEFAULT 'ALLOW',
                expires_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_resource_grants_lookup_covering
            ON identity.resource_grants (tenant_id, resource_type, resource_id, subject_type, subject_id)
            INCLUDE (relation, effect, expires_at);
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity.policy_rules (
                id VARCHAR(128) NOT NULL PRIMARY KEY,
                tenant_id VARCHAR(128) NOT NULL REFERENCES identity.tenants(id) ON DELETE CASCADE,
                engine_type VARCHAR(16) NOT NULL DEFAULT 'ABAC',
                effect VARCHAR(16) NOT NULL DEFAULT 'ALLOW',
                subject_expr VARCHAR(255) NOT NULL,
                resource_type VARCHAR(128) NOT NULL,
                action_pattern VARCHAR(128) NOT NULL,
                condition_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                priority INTEGER NOT NULL DEFAULT 100,
                is_active BOOLEAN NOT NULL DEFAULT true,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_policy_rules_tenant_active_priority
            ON identity.policy_rules (tenant_id, is_active, priority);
            """
        )
    )
    await session.commit()

    # Chunked backfill of ltree hierarchy_path for existing tenants
    await _execute_chunked_mutation(
        session,
        """
        WITH batch AS (
            SELECT id
            FROM identity.tenants
            WHERE hierarchy_path IS NULL
            LIMIT :batch_size
            FOR UPDATE SKIP LOCKED
        )
        UPDATE identity.tenants AS target
        SET hierarchy_path = CASE
            WHEN target.id = :platform_tenant_id THEN target.id::ltree
            ELSE (:platform_tenant_id || '.' || regexp_replace(target.id, '[^A-Za-z0-9_]', '_', 'g'))::ltree
        END,
        tier_type = CASE
            WHEN target.id = :platform_tenant_id THEN 'PLATFORM'
            ELSE target.tier_type
        END
        FROM batch
        WHERE target.id = batch.id
        RETURNING target.id;
        """,
        params={"platform_tenant_id": PLATFORM_TENANT_ID},
    )


async def _reconcile_ucp_cellular_sharding(session: AsyncSession) -> None:
    """Idempotently reconciles Cellular CQRS columns and virtual bucket assignments in `ucp`."""
    await session.execute(
        text("ALTER TABLE ucp.database_shards ADD COLUMN IF NOT EXISTS reader_dsn VARCHAR(1024);")
    )
    await session.execute(
        text(
            "ALTER TABLE ucp.database_shards ADD COLUMN IF NOT EXISTS routing_strategy VARCHAR(50) NOT NULL DEFAULT 'tenant_registry';"
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS ucp.virtual_bucket_assignments (
                id VARCHAR(128) NOT NULL PRIMARY KEY,
                app_id VARCHAR(128) NOT NULL REFERENCES ucp.apps(id) ON DELETE CASCADE,
                bucket_start INTEGER NOT NULL,
                bucket_end INTEGER NOT NULL,
                shard_id VARCHAR(128) NOT NULL REFERENCES ucp.database_shards(id) ON DELETE CASCADE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                CONSTRAINT uq_virtual_bucket_app_start UNIQUE (app_id, bucket_start),
                CONSTRAINT ck_virtual_bucket_bounds CHECK (
                    bucket_start >= 0 AND bucket_end >= bucket_start AND bucket_end < 4096
                )
            );
            """
        )
    )


async def _reconcile_pubsub_schema(session: AsyncSession) -> None:
    """Idempotently reconciles the `pubsub` schema (durable queues & topic subscriptions)."""
    await session.execute(text("CREATE SCHEMA IF NOT EXISTS pubsub;"))
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS pubsub.platform_queue_messages (
                queue_name VARCHAR(255) NOT NULL,
                id VARCHAR(128) NOT NULL,
                tenant_id VARCHAR(128),
                source VARCHAR(128) NOT NULL,
                event_type VARCHAR(128) NOT NULL,
                idempotency_key VARCHAR(255),
                trace_id VARCHAR(64),
                correlation_id VARCHAR(255),
                lane VARCHAR(32) NOT NULL DEFAULT 'realtime',
                payload JSONB NOT NULL,
                status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 5,
                next_retry_at TIMESTAMP WITH TIME ZONE,
                owner_token VARCHAR(128),
                lease_expires_at TIMESTAMP WITH TIME ZONE,
                error_reason TEXT,
                published_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                PRIMARY KEY (queue_name, id)
            );
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_platform_queue_pending
            ON pubsub.platform_queue_messages (queue_name, lane DESC, created_at ASC)
            WHERE status = 'PENDING';
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_platform_queue_processing_lease
            ON pubsub.platform_queue_messages (queue_name, lease_expires_at)
            WHERE status = 'PROCESSING';
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_platform_queue_processed_cleanup
            ON pubsub.platform_queue_messages (created_at)
            WHERE status IN ('PROCESSED', 'COMPLETED');
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_queue_name_idempotency
            ON pubsub.platform_queue_messages (queue_name, idempotency_key)
            WHERE idempotency_key IS NOT NULL;
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS pubsub.platform_topic_subscriptions (
                id VARCHAR(128) NOT NULL PRIMARY KEY,
                topic_name VARCHAR(255) NOT NULL,
                target_queue VARCHAR(255) NOT NULL,
                event_types JSONB,
                is_active BOOLEAN NOT NULL DEFAULT true,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_platform_topic_sub_active_topic
            ON pubsub.platform_topic_subscriptions (topic_name)
            WHERE is_active IS TRUE;
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_topic_sub_topic_queue
            ON pubsub.platform_topic_subscriptions (topic_name, target_queue);
            """
        )
    )


async def _reconcile_config_sync_schema(session: AsyncSession) -> None:
    """Idempotently reconciles the `config_sync` schema (Dynamic Watch versioned changelog)."""
    await session.execute(text("CREATE SCHEMA IF NOT EXISTS config_sync;"))
    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS config_sync.config_changelog (
                version BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                txid xid8 NOT NULL DEFAULT pg_current_xact_id(),
                event_id VARCHAR(128) NOT NULL UNIQUE,
                app_id VARCHAR(64) NOT NULL,
                tenant_id VARCHAR(128) NOT NULL,
                entity_type VARCHAR(128) NOT NULL,
                entity_id VARCHAR(255) NOT NULL,
                action VARCHAR(32) NOT NULL,
                checksum VARCHAR(128) NOT NULL,
                payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
            );
            """
        )
    )
    await session.execute(
        text(
            """
            ALTER TABLE config_sync.config_changelog
            ADD COLUMN IF NOT EXISTS txid xid8 NOT NULL DEFAULT pg_current_xact_id();
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_config_changelog_app_tenant_version
            ON config_sync.config_changelog (app_id, tenant_id, version);
            """
        )
    )
    await session.execute(
        text("DROP INDEX IF EXISTS config_sync.ix_config_changelog_version_txid;")
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_config_changelog_txid_version
            ON config_sync.config_changelog (txid, version);
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_config_changelog_created_at
            ON config_sync.config_changelog (created_at);
            """
        )
    )
    # Retire dead `edi_outbox_channel` pg_notify trigger if present on legacy global_db instances
    await session.execute(
        text(
            """
            DO $$
            BEGIN
                IF to_regclass('edi.outbox') IS NOT NULL THEN
                    EXECUTE 'DROP TRIGGER IF EXISTS trg_edi_outbox_notify ON edi.outbox';
                END IF;
            END $$;
            """
        )
    )
    await session.execute(text("DROP FUNCTION IF EXISTS edi_outbox_notify();"))
    await session.commit()
    migrated_changelog = await _execute_chunked_mutation(
        session,
        """
        WITH batch AS (
            SELECT version
            FROM config_sync.config_changelog
            WHERE tenant_id = '*'
            LIMIT :batch_size
            FOR UPDATE SKIP LOCKED
        )
        UPDATE config_sync.config_changelog AS target
        SET tenant_id = :platform_tenant_id
        FROM batch
        WHERE target.version = batch.version
        RETURNING target.version;
        """,
        params={"platform_tenant_id": PLATFORM_TENANT_ID},
    )
    if migrated_changelog > 0:
        logger.info(
            "reconciled_config_changelog_platform_tenant_id",
            migrated_count=migrated_changelog,
            platform_tenant_id=PLATFORM_TENANT_ID,
        )


async def _reconcile_ip_shard(shard_url: str) -> None:
    """Applies idempotent Gear-1 Data Plane DDL and RLS policies on the IP tenant shard."""
    shard_provider = DatabaseProvider.from_url(shard_url)
    try:
        async with shard_provider.session() as shard_session:
            await shard_session.execute(
                text(
                    "ALTER TABLE public.inbound_records ADD COLUMN IF NOT EXISTS batch_id VARCHAR(64);"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.inbound_records ADD COLUMN IF NOT EXISTS batch_seq INTEGER;"
                )
            )
            await shard_session.commit()

            await _execute_chunked_mutation(
                shard_session,
                """
                WITH batch AS (
                    SELECT id
                    FROM public.inbound_records
                    WHERE batch_id IS NULL
                    LIMIT :batch_size
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE public.inbound_records AS target
                SET batch_id = target.id
                FROM batch
                WHERE target.id = batch.id
                RETURNING target.id;
                """,
            )
            await _execute_chunked_mutation(
                shard_session,
                """
                WITH batch AS (
                    SELECT id
                    FROM public.inbound_records
                    WHERE batch_seq IS NULL
                    LIMIT :batch_size
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE public.inbound_records AS target
                SET batch_seq = 0
                FROM batch
                WHERE target.id = batch.id
                RETURNING target.id;
                """,
            )

            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.inbound_records
                        ALTER COLUMN batch_id SET DEFAULT '',
                        ALTER COLUMN batch_id SET NOT NULL,
                        ALTER COLUMN batch_seq SET DEFAULT 0,
                        ALTER COLUMN batch_seq SET NOT NULL,
                        ADD COLUMN IF NOT EXISTS causation_depth INTEGER NOT NULL DEFAULT 0;
                    """
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.outbound_records ADD COLUMN IF NOT EXISTS in_flight_started_at TIMESTAMPTZ;"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_inbound_batch_range ON public.inbound_records (tenant_id, batch_id, batch_seq, id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_inbound_tenant_received_at ON public.inbound_records (tenant_id, received_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_replica_tenant_updated_at ON public.replica_records (tenant_id, updated_at DESC);"
                )
            )
            await shard_session.execute(
                text("DROP TABLE IF EXISTS public.normalized_records CASCADE;")
            )
            await shard_session.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS public.sync_runs (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        tenant_id VARCHAR(128) NOT NULL,
                        connection_id VARCHAR(64) NOT NULL,
                        stream VARCHAR(128) NOT NULL,
                        kind VARCHAR(32) NOT NULL DEFAULT 'INCREMENTAL',
                        generation_id INTEGER NOT NULL DEFAULT 1,
                        status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
                        start_checkpoint TEXT,
                        end_checkpoint TEXT,
                        pages_synced INTEGER NOT NULL DEFAULT 0,
                        records_synced BIGINT NOT NULL DEFAULT 0,
                        bytes_synced BIGINT NOT NULL DEFAULT 0,
                        retries_count INTEGER NOT NULL DEFAULT 0,
                        error_code VARCHAR(64),
                        error_message TEXT,
                        trace_id VARCHAR(128) NOT NULL,
                        correlation_id VARCHAR(255),
                        started_at TIMESTAMPTZ,
                        finished_at TIMESTAMPTZ,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
            )
            await shard_session.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_schema = 'public'
                              AND table_name = 'sync_runs'
                              AND column_name = 'completed_at'
                        ) AND NOT EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_schema = 'public'
                              AND table_name = 'sync_runs'
                              AND column_name = 'finished_at'
                        ) THEN
                            ALTER TABLE public.sync_runs RENAME COLUMN completed_at TO finished_at;
                        END IF;
                    END $$;
                    """
                )
            )
            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.sync_runs
                        ADD COLUMN IF NOT EXISTS retries_count INTEGER NOT NULL DEFAULT 0,
                        ADD COLUMN IF NOT EXISTS finished_at TIMESTAMPTZ,
                        ALTER COLUMN records_synced TYPE BIGINT,
                        DROP COLUMN IF EXISTS completed_at,
                        DROP COLUMN IF EXISTS parent_trace_id,
                        DROP COLUMN IF EXISTS original_trace_id,
                        DROP COLUMN IF EXISTS replay_count;
                    """
                )
            )
            await shard_session.execute(
                text("DROP INDEX IF EXISTS public.idx_sync_runs_tenant_conn_created;")
            )
            await shard_session.execute(text("DROP INDEX IF EXISTS public.idx_sync_runs_trace;"))
            await shard_session.execute(
                text("DROP INDEX IF EXISTS public.uq_sync_runs_active_stream;")
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_tenant_conn_created ON public.sync_runs (tenant_id, connection_id, created_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_trace ON public.sync_runs (tenant_id, trace_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_status_updated ON public.sync_runs (tenant_id, status, updated_at);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_stream_generation ON public.sync_runs (tenant_id, connection_id, stream, generation_id DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_active_watchdog ON public.sync_runs (tenant_id, status, updated_at, created_at) WHERE status IN ('PENDING', 'RUNNING');"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_tenant_created_at ON public.sync_runs (tenant_id, created_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_sync_runs_corr ON public.sync_runs (tenant_id, correlation_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_inbound_orig_trace ON public.inbound_records (tenant_id, original_trace_id) WHERE original_trace_id IS NOT NULL;"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_outbound_orig_trace ON public.outbound_records (tenant_id, original_trace_id) WHERE original_trace_id IS NOT NULL;"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_replica_orig_trace ON public.replica_records (tenant_id, original_trace_id) WHERE original_trace_id IS NOT NULL;"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_replica_tenant_conn_stream_updated ON public.replica_records (tenant_id, connection_id, stream, updated_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_ip_sync_runs_active_stream ON public.sync_runs (tenant_id, connection_id, stream) WHERE status IN ('PENDING', 'RUNNING');"
                )
            )
            await shard_session.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS public.stream_sync_state (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        tenant_id VARCHAR(128) NOT NULL,
                        connection_id VARCHAR(64) NOT NULL,
                        stream_name VARCHAR(128) NOT NULL,
                        cursor_value TEXT,
                        records_synced_count BIGINT NOT NULL DEFAULT 0,
                        latest_generation_id INTEGER NOT NULL DEFAULT 0,
                        last_synced_at TIMESTAMPTZ,
                        consecutive_failures INTEGER NOT NULL DEFAULT 0,
                        last_error_code VARCHAR(64),
                        last_error_message TEXT,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        CONSTRAINT uq_ip_stream_sync_state_stream
                            UNIQUE (tenant_id, connection_id, stream_name)
                    );
                    """
                )
            )
            await shard_session.execute(
                text("DROP INDEX IF EXISTS public.idx_stream_sync_state_tenant_conn;")
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_stream_sync_state_tenant_conn ON public.stream_sync_state (tenant_id, connection_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_norm_ledger_tenant_created_at ON public.normalization_ledger (tenant_id, created_at DESC);"
                )
            )
            await shard_session.execute(
                text("ALTER TABLE public.stream_sync_state ENABLE ROW LEVEL SECURITY;")
            )
            await shard_session.execute(
                text("ALTER TABLE public.stream_sync_state FORCE ROW LEVEL SECURITY;")
            )
            await shard_session.execute(
                text(
                    "DROP POLICY IF EXISTS tenant_isolation_stream_sync_state ON public.stream_sync_state;"
                )
            )
            await shard_session.execute(
                text(
                    """
                    CREATE POLICY tenant_isolation_stream_sync_state ON public.stream_sync_state
                        USING (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''))
                        WITH CHECK (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''));
                    """
                )
            )
            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.global_entity_map
                        ALTER COLUMN entity_domain TYPE VARCHAR(128),
                        ADD COLUMN IF NOT EXISTS natural_key VARCHAR(255),
                        ADD COLUMN IF NOT EXISTS match_status VARCHAR(24) NOT NULL DEFAULT 'AUTO_MATCHED',
                        ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
                    """
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_entity_map_natural_key ON public.global_entity_map (tenant_id, entity_domain, natural_key);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_ip_entity_map_source_dest ON public.global_entity_map (tenant_id, entity_domain, source_connection_id, source_entity_id, COALESCE(dest_connection_id, ''));"
                )
            )
            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.pending_references
                        ALTER COLUMN target_canonical_type TYPE VARCHAR(128),
                        ALTER COLUMN referencing_canonical_type TYPE VARCHAR(128);
                    """
                )
            )
            await shard_session.execute(
                text("DROP TABLE IF EXISTS public.normalization_shadow_diffs CASCADE;")
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_outbound_tenant_sent_at ON public.outbound_records (tenant_id, sent_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_rejection_tenant_created_at ON public.replica_rejections (tenant_id, created_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_norm_rej_tenant_created_at ON public.normalization_rejections (tenant_id, created_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF to_regclass('public.normalization_ledger') IS NOT NULL THEN
                            ALTER TABLE public.normalization_ledger
                                ADD COLUMN IF NOT EXISTS normalizer_id VARCHAR(128),
                                ADD COLUMN IF NOT EXISTS produced_canonical_refs JSONB NOT NULL DEFAULT '[]'::jsonb;
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = 'public'
                                  AND table_name = 'normalization_ledger'
                                  AND column_name = 'transformation_id'
                            ) THEN
                                UPDATE public.normalization_ledger
                                SET normalizer_id = COALESCE(normalizer_id, transformation_id, 'default')
                                WHERE normalizer_id IS NULL;
                            ELSE
                                UPDATE public.normalization_ledger
                                SET normalizer_id = 'default'
                                WHERE normalizer_id IS NULL;
                            END IF;
                            ALTER TABLE public.normalization_ledger
                                ALTER COLUMN normalizer_id SET NOT NULL,
                                DROP CONSTRAINT IF EXISTS uq_ip_norm_ledger_replica_transformation,
                                DROP CONSTRAINT IF EXISTS uq_ip_norm_ledger_replica_normalizer,
                                DROP COLUMN IF EXISTS transformation_id,
                                DROP COLUMN IF EXISTS transformation_version,
                                DROP COLUMN IF EXISTS produced_canonical_ids;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_class rel ON rel.oid = c.conrelid
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'public'
                                  AND rel.relname = 'normalization_ledger'
                                  AND c.conname = 'uq_ip_norm_ledger_execution'
                            ) THEN
                                ALTER TABLE public.normalization_ledger
                                ADD CONSTRAINT uq_ip_norm_ledger_execution
                                UNIQUE (tenant_id, replica_record_id, replica_version, normalizer_id, trace_id);
                            END IF;
                        END IF;

                        IF to_regclass('public.normalization_rejections') IS NOT NULL THEN
                            ALTER TABLE public.normalization_rejections
                                ADD COLUMN IF NOT EXISTS normalizer_id VARCHAR(128);
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = 'public'
                                  AND table_name = 'normalization_rejections'
                                  AND column_name = 'transformation_id'
                            ) THEN
                                UPDATE public.normalization_rejections
                                SET normalizer_id = COALESCE(normalizer_id, transformation_id, 'default')
                                WHERE normalizer_id IS NULL;
                            ELSE
                                UPDATE public.normalization_rejections
                                SET normalizer_id = 'default'
                                WHERE normalizer_id IS NULL;
                            END IF;
                            ALTER TABLE public.normalization_rejections
                                ALTER COLUMN normalizer_id SET NOT NULL,
                                DROP COLUMN IF EXISTS transformation_id,
                                DROP COLUMN IF EXISTS transformation_version;
                        END IF;

                        IF to_regclass('public.mdm_meter_readings') IS NOT NULL THEN
                            ALTER TABLE public.mdm_meter_readings
                                ADD COLUMN IF NOT EXISTS source_id VARCHAR(255);
                            UPDATE public.mdm_meter_readings
                            SET source_id = meter_serial_number
                            WHERE source_id IS NULL OR source_id = '';
                            ALTER TABLE public.mdm_meter_readings
                                ALTER COLUMN source_id SET DEFAULT '',
                                ALTER COLUMN source_id SET NOT NULL;
                            CREATE INDEX IF NOT EXISTS idx_mdm_readings_source
                                ON public.mdm_meter_readings (tenant_id, source_connection_id, source_id);
                        END IF;
                    END $$;
                    """
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.outbound_records ADD COLUMN IF NOT EXISTS conflict_strategy VARCHAR(32) NOT NULL DEFAULT 'FAIL';"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.outbound_records ADD COLUMN IF NOT EXISTS causation_depth INTEGER NOT NULL DEFAULT 0;"
                )
            )
            await shard_session.execute(
                text("""
                CREATE TABLE IF NOT EXISTS public.quarantine_records (
                    id VARCHAR(64) NOT NULL PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    connection_id VARCHAR(64) NOT NULL,
                    outbound_record_id VARCHAR(64) NOT NULL,
                    stream_name VARCHAR(128) NOT NULL,
                    idempotency_key VARCHAR(255),
                    trace_id VARCHAR(64) NOT NULL,
                    correlation_id VARCHAR(255),
                    failure_category VARCHAR(64) NOT NULL,
                    error_code VARCHAR(64),
                    error_message TEXT NOT NULL,
                    response_status_code INTEGER,
                    attempt_count INTEGER NOT NULL DEFAULT 1,
                    request_body JSONB,
                    request_s3_key VARCHAR(512),
                    response_body JSONB,
                    response_s3_key VARCHAR(512),
                    quarantined_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """)
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(255);"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ADD COLUMN IF NOT EXISTS error_code VARCHAR(64);"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 1;"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ADD COLUMN IF NOT EXISTS request_s3_key VARCHAR(512);"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ADD COLUMN IF NOT EXISTS response_body JSONB;"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ADD COLUMN IF NOT EXISTS response_s3_key VARCHAR(512);"
                )
            )
            await shard_session.execute(
                text("ALTER TABLE public.quarantine_records DROP COLUMN IF EXISTS operation;")
            )
            await shard_session.commit()

            has_legacy_attempts = await shard_session.execute(
                text("""
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'quarantine_records'
                  AND column_name = 'attempts'
                LIMIT 1;
                """)
            )
            if has_legacy_attempts.scalar() is not None:
                await _execute_chunked_mutation(
                    shard_session,
                    """
                    WITH batch AS (
                        SELECT id
                        FROM public.quarantine_records
                        WHERE attempts IS NOT NULL
                          AND (attempt_count IS NULL OR attempt_count = 1)
                          AND attempt_count IS DISTINCT FROM attempts
                        LIMIT :batch_size
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE public.quarantine_records AS target
                    SET attempt_count = target.attempts
                    FROM batch
                    WHERE target.id = batch.id
                    RETURNING target.id;
                    """,
                )
                await shard_session.execute(
                    text("ALTER TABLE public.quarantine_records DROP COLUMN IF EXISTS attempts;")
                )
                await shard_session.commit()

            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_quarantine_tenant_time ON public.quarantine_records (tenant_id, quarantined_at);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_quarantine_outbound ON public.quarantine_records (tenant_id, outbound_record_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_quarantine_trace ON public.quarantine_records (tenant_id, trace_id);"
                )
            )
            await shard_session.execute(
                text(
                    "ALTER TABLE public.quarantine_records ALTER COLUMN trace_id TYPE VARCHAR(128);"
                )
            )
            await shard_session.execute(
                text("""
                CREATE TABLE IF NOT EXISTS public.ip_batch_manifests (
                    id VARCHAR(64) NOT NULL PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    connection_id VARCHAR(64) NOT NULL,
                    app_id VARCHAR(64) NOT NULL DEFAULT '',
                    stream_name VARCHAR(128) NOT NULL,
                    priority_lane VARCHAR(32) NOT NULL DEFAULT 'P1_LIVE',
                    payload_format VARCHAR(32) NOT NULL DEFAULT 'JSON_ARRAY',
                    status VARCHAR(32) NOT NULL DEFAULT 'INGESTED',
                    l1_raw_uri TEXT NOT NULL,
                    l2_replica_uri TEXT,
                    l3_canonical_uri TEXT,
                    inline_payload JSONB,
                    payload_sha256 VARCHAR(64) NOT NULL,
                    payload_size_bytes BIGINT NOT NULL DEFAULT 0,
                    window_start_utc TIMESTAMPTZ NOT NULL,
                    window_end_utc TIMESTAMPTZ NOT NULL,
                    raw_ingested_count BIGINT NOT NULL,
                    duplicates_dropped_count BIGINT NOT NULL DEFAULT 0,
                    valid_canonical_count BIGINT NOT NULL DEFAULT 0,
                    quarantined_held_count BIGINT NOT NULL DEFAULT 0,
                    promoted_outage_clusters_count INTEGER NOT NULL DEFAULT 0,
                    delivery_receipt_id VARCHAR(128),
                    error_message TEXT,
                    trace_id VARCHAR(128) NOT NULL,
                    correlation_id VARCHAR(255),
                    parent_trace_id VARCHAR(128),
                    original_trace_id VARCHAR(128),
                    replay_count INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    completed_at TIMESTAMPTZ,
                    CONSTRAINT uq_ip_batch_manifests_sha256 UNIQUE (tenant_id, connection_id, payload_sha256),
                    CONSTRAINT chk_ip_batch_zero_loss_reconciliation CHECK (
                        status <> 'COMPLETED'
                        OR raw_ingested_count = (duplicates_dropped_count + valid_canonical_count + quarantined_held_count)
                    )
                );
                """)
            )
            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.ip_batch_manifests
                        ALTER COLUMN trace_id TYPE VARCHAR(128),
                        ALTER COLUMN parent_trace_id TYPE VARCHAR(128),
                        ALTER COLUMN original_trace_id TYPE VARCHAR(128);
                    """
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_batch_manifests_tenant_conn ON public.ip_batch_manifests (tenant_id, connection_id, created_at);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_batch_manifests_tenant_created_at ON public.ip_batch_manifests (tenant_id, created_at DESC);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_batch_manifests_trace ON public.ip_batch_manifests (tenant_id, trace_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_batch_manifests_orig_trace ON public.ip_batch_manifests (tenant_id, original_trace_id) WHERE original_trace_id IS NOT NULL;"
                )
            )

            await shard_session.execute(
                text("""
                CREATE TABLE IF NOT EXISTS public.ip_replay_ledger (
                    id VARCHAR(64) NOT NULL PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    actor VARCHAR(255) NOT NULL,
                    target_type VARCHAR(32) NOT NULL,
                    target_id VARCHAR(64) NOT NULL,
                    target_stage VARCHAR(32) NOT NULL,
                    trace_id VARCHAR(128) NOT NULL,
                    parent_trace_id VARCHAR(128) NOT NULL,
                    original_trace_id VARCHAR(128),
                    correlation_id VARCHAR(255),
                    idempotency_key VARCHAR(128) NOT NULL,
                    reason TEXT NOT NULL,
                    payload_override JSONB,
                    affected_records INTEGER NOT NULL DEFAULT 0,
                    status VARCHAR(32) NOT NULL DEFAULT 'IN_FLIGHT',
                    error_message TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    completed_at TIMESTAMPTZ,
                    CONSTRAINT uq_ip_replay_idempotency UNIQUE (tenant_id, idempotency_key)
                );
                """)
            )
            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.ip_replay_ledger
                        ADD COLUMN IF NOT EXISTS parent_trace_id VARCHAR(128),
                        ADD COLUMN IF NOT EXISTS original_trace_id VARCHAR(128),
                        ADD COLUMN IF NOT EXISTS correlation_id VARCHAR(255),
                        ADD COLUMN IF NOT EXISTS affected_records INTEGER NOT NULL DEFAULT 0,
                        ADD COLUMN IF NOT EXISTS error_message TEXT,
                        ALTER COLUMN actor TYPE VARCHAR(255),
                        ALTER COLUMN trace_id TYPE VARCHAR(128),
                        ALTER COLUMN parent_trace_id TYPE VARCHAR(128),
                        ALTER COLUMN original_trace_id TYPE VARCHAR(128),
                        ALTER COLUMN status SET DEFAULT 'IN_FLIGHT';
                    """
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_replay_target ON public.ip_replay_ledger (tenant_id, target_type, target_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_replay_actor ON public.ip_replay_ledger (tenant_id, actor, created_at);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_replay_trace ON public.ip_replay_ledger (tenant_id, trace_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_ip_replay_status ON public.ip_replay_ledger (tenant_id, status, created_at);"
                )
            )

            await shard_session.execute(
                text("""
                CREATE TABLE IF NOT EXISTS public.mdm_billing_readings (
                    id VARCHAR(64) NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    trace_id VARCHAR(128) NOT NULL,
                    correlation_id VARCHAR(255),
                    parent_trace_id VARCHAR(128),
                    original_trace_id VARCHAR(128),
                    replay_count INTEGER NOT NULL DEFAULT 0,
                    source_connection_id VARCHAR(64) NOT NULL,
                    source_replica_id VARCHAR(64) NOT NULL,
                    normalizer_id VARCHAR(128) NOT NULL DEFAULT 'energy.sap_billing_reading',
                    reading_id VARCHAR(128) NOT NULL,
                    meter_serial_number VARCHAR(128) NOT NULL,
                    service_point_id VARCHAR(128),
                    reading_timestamp TIMESTAMPTZ NOT NULL,
                    kwh_delivered FLOAT NOT NULL,
                    quality_flag VARCHAR(32) NOT NULL DEFAULT 'VALIDATED',
                    recorded_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (id, reading_timestamp)
                );
                """)
            )
            await shard_session.execute(
                text(
                    """
                    ALTER TABLE public.mdm_billing_readings
                        ADD COLUMN IF NOT EXISTS normalizer_id VARCHAR(128) NOT NULL DEFAULT 'energy.sap_billing_reading',
                        ALTER COLUMN trace_id TYPE VARCHAR(128),
                        ALTER COLUMN parent_trace_id TYPE VARCHAR(128),
                        ALTER COLUMN original_trace_id TYPE VARCHAR(128),
                        DROP COLUMN IF EXISTS transformation_id,
                        DROP COLUMN IF EXISTS transformation_version;
                    """
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_mdm_billing_meter_ts ON public.mdm_billing_readings (tenant_id, meter_serial_number, reading_timestamp);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_mdm_billing_sp ON public.mdm_billing_readings (tenant_id, service_point_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_mdm_billing_trace ON public.mdm_billing_readings (tenant_id, trace_id);"
                )
            )
            await shard_session.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_mdm_billing_reading_id ON public.mdm_billing_readings (tenant_id, reading_id);"
                )
            )
            await shard_session.execute(
                text("ALTER TABLE public.mdm_billing_readings ENABLE ROW LEVEL SECURITY;")
            )
            await shard_session.execute(
                text("ALTER TABLE public.mdm_billing_readings FORCE ROW LEVEL SECURITY;")
            )
            await shard_session.execute(
                text(
                    "DROP POLICY IF EXISTS tenant_isolation_mdm_billing_readings ON public.mdm_billing_readings;"
                )
            )
            await shard_session.execute(
                text("""
                CREATE POLICY tenant_isolation_mdm_billing_readings ON public.mdm_billing_readings
                    USING (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''))
                    WITH CHECK (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''));
                """)
            )

            # Durable Workflow Orchestration Engine (13 tables) + Support-First Routing Decisions
            for stmt in (
                """
                CREATE TABLE IF NOT EXISTS public.workflow_runs (
                    id VARCHAR(64) NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    workflow_id VARCHAR(128) NOT NULL,
                    workflow_version INTEGER NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    priority SMALLINT NOT NULL DEFAULT 2,
                    trigger_id VARCHAR(64),
                    resource_scope_id VARCHAR(64),
                    concurrency_key VARCHAR(255),
                    idempotency_key VARCHAR(255) NOT NULL,
                    parent_run_id VARCHAR(64),
                    parent_step_run_id VARCHAR(64),
                    trace_id VARCHAR(128) NOT NULL,
                    correlation_id VARCHAR(255),
                    parent_trace_id VARCHAR(128),
                    original_trace_id VARCHAR(128),
                    replay_count INTEGER NOT NULL DEFAULT 0,
                    failure_code VARCHAR(64),
                    failure_detail TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    started_at TIMESTAMPTZ,
                    finished_at TIMESTAMPTZ,
                    PRIMARY KEY (id, created_at)
                );
                """,
                "ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS trigger_id VARCHAR(64);",
                "ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS resource_scope_id VARCHAR(64);",
                "ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS context_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;",
                "ALTER TABLE public.workflow_runs ALTER COLUMN trace_id TYPE VARCHAR(128), ALTER COLUMN parent_trace_id TYPE VARCHAR(128), ALTER COLUMN original_trace_id TYPE VARCHAR(128);",
                "ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS parent_step_run_id VARCHAR(64);",
                "CREATE INDEX IF NOT EXISTS idx_wf_runs_active_conc ON public.workflow_runs (tenant_id, workflow_id, concurrency_key) WHERE status IN ('QUEUED', 'RUNNING', 'WAITING');",
                "CREATE INDEX IF NOT EXISTS idx_wf_runs_trace ON public.workflow_runs (tenant_id, trace_id);",
                "CREATE INDEX IF NOT EXISTS idx_wf_runs_corr ON public.workflow_runs (tenant_id, correlation_id);",
                "CREATE INDEX IF NOT EXISTS idx_wf_runs_parent ON public.workflow_runs (tenant_id, parent_run_id);",
                "CREATE INDEX IF NOT EXISTS idx_wf_runs_orig_trace ON public.workflow_runs (tenant_id, original_trace_id);",
                "CREATE INDEX IF NOT EXISTS idx_wf_runs_tenant_created_at ON public.workflow_runs (tenant_id, created_at DESC);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_step_runs (
                    id VARCHAR(64) NOT NULL,
                    run_id VARCHAR(64) NOT NULL,
                    run_created_at TIMESTAMPTZ NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    node_key VARCHAR(128) NOT NULL,
                    stage VARCHAR(32) NOT NULL DEFAULT 'EXECUTE',
                    status VARCHAR(32) NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    app_retry_count INTEGER NOT NULL DEFAULT 0,
                    internal_retry_count INTEGER NOT NULL DEFAULT 0,
                    iteration_count INTEGER NOT NULL DEFAULT 0,
                    expected_children INTEGER,
                    completed_children INTEGER NOT NULL DEFAULT 0,
                    failed_children INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER,
                    failure_code VARCHAR(64),
                    failure_detail TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    finished_at TIMESTAMPTZ,
                    PRIMARY KEY (id, created_at),
                    CONSTRAINT uq_wf_step_run_node UNIQUE (run_id, node_key, created_at)
                );
                """,
                "ALTER TABLE public.workflow_step_runs ADD COLUMN IF NOT EXISTS stage VARCHAR(32) NOT NULL DEFAULT 'EXECUTE';",
                "ALTER TABLE public.workflow_step_runs ADD COLUMN IF NOT EXISTS expected_children INTEGER;",
                "ALTER TABLE public.workflow_step_runs ADD COLUMN IF NOT EXISTS completed_children INTEGER NOT NULL DEFAULT 0;",
                "ALTER TABLE public.workflow_step_runs ADD COLUMN IF NOT EXISTS failed_children INTEGER NOT NULL DEFAULT 0;",
                "ALTER TABLE public.workflow_step_runs ADD COLUMN IF NOT EXISTS duration_ms INTEGER;",
                "CREATE INDEX IF NOT EXISTS idx_wf_step_runs_run ON public.workflow_step_runs (tenant_id, run_id);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_active_leases (
                    step_run_id VARCHAR(64) NOT NULL,
                    step_created_at TIMESTAMPTZ NOT NULL,
                    retry_count INTEGER NOT NULL,
                    run_id VARCHAR(64) NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    worker_id VARCHAR(128) NOT NULL,
                    lease_expires_at TIMESTAMPTZ NOT NULL,
                    timeout_at TIMESTAMPTZ NOT NULL,
                    evicted_at TIMESTAMPTZ,
                    PRIMARY KEY (step_run_id, step_created_at, retry_count)
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_active_leases_expiry ON public.workflow_active_leases (lease_expires_at);",
                "CREATE INDEX IF NOT EXISTS idx_wf_active_leases_timeout ON public.workflow_active_leases (timeout_at);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_step_attempts (
                    id VARCHAR(64) NOT NULL,
                    step_run_id VARCHAR(64) NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    retry_count INTEGER NOT NULL,
                    app_retry_count INTEGER NOT NULL,
                    internal_retry_count INTEGER NOT NULL,
                    worker_id VARCHAR(128) NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    is_app_error BOOLEAN,
                    outcome_code VARCHAR(64),
                    outcome_detail TEXT,
                    started_at TIMESTAMPTZ NOT NULL,
                    finished_at TIMESTAMPTZ,
                    PRIMARY KEY (id, started_at)
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_step_attempts_step ON public.workflow_step_attempts (tenant_id, step_run_id);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_payloads (
                    tenant_id VARCHAR(128) NOT NULL,
                    owner_id VARCHAR(64) NOT NULL,
                    owner_created_at TIMESTAMPTZ NOT NULL,
                    payload_type VARCHAR(32) NOT NULL,
                    location VARCHAR(16) NOT NULL,
                    inline_content JSONB,
                    external_ref VARCHAR(512),
                    sha256 VARCHAR(64),
                    payload_reference_id VARCHAR(64),
                    payload_reference_created_at TIMESTAMPTZ,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    updated_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (tenant_id, owner_id, owner_created_at, payload_type)
                );
                """,
                "ALTER TABLE public.workflow_payloads ADD COLUMN IF NOT EXISTS sha256 VARCHAR(64);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_idempotency_keys (
                    tenant_id VARCHAR(128) NOT NULL,
                    workflow_id VARCHAR(128) NOT NULL,
                    key VARCHAR(255) NOT NULL,
                    claimed_by_run_id VARCHAR(64) NOT NULL,
                    eviction_policy VARCHAR(32) NOT NULL DEFAULT 'TTL',
                    expires_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (tenant_id, workflow_id, key)
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_idempotency_expires ON public.workflow_idempotency_keys (expires_at);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_matches (
                    id VARCHAR(64) PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    run_id VARCHAR(64) NOT NULL,
                    step_run_id VARCHAR(64) NOT NULL,
                    step_created_at TIMESTAMPTZ NOT NULL,
                    node_key VARCHAR(128) NOT NULL,
                    kind VARCHAR(32) NOT NULL,
                    existing_data JSONB NOT NULL DEFAULT '{}'::jsonb,
                    is_satisfied BOOLEAN NOT NULL DEFAULT FALSE,
                    resolved_action VARCHAR(32),
                    created_at TIMESTAMPTZ NOT NULL
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_matches_run ON public.workflow_matches (tenant_id, run_id);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_match_conditions (
                    match_id VARCHAR(64) NOT NULL,
                    id VARCHAR(64) NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    or_group_id VARCHAR(64) NOT NULL,
                    condition_kind VARCHAR(32) NOT NULL,
                    event_key VARCHAR(512) NOT NULL,
                    event_resource_hint VARCHAR(255),
                    predicate_id VARCHAR(128),
                    readable_data_key VARCHAR(128) NOT NULL,
                    action VARCHAR(32) NOT NULL,
                    is_satisfied BOOLEAN NOT NULL DEFAULT FALSE,
                    matched_data JSONB,
                    timeout_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (match_id, id)
                );
                """,
                "ALTER TABLE public.workflow_match_conditions ALTER COLUMN event_key TYPE VARCHAR(512);",
                "CREATE INDEX IF NOT EXISTS idx_wf_match_cond_event ON public.workflow_match_conditions (tenant_id, condition_kind, event_key, event_resource_hint) WHERE NOT is_satisfied;",
                "CREATE INDEX IF NOT EXISTS idx_wf_match_cond_timeout ON public.workflow_match_conditions (timeout_at) WHERE NOT is_satisfied AND timeout_at IS NOT NULL;",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_queue_items (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    run_id VARCHAR(64) NOT NULL,
                    step_run_id VARCHAR(64) NOT NULL,
                    step_created_at TIMESTAMPTZ NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    item_kind VARCHAR(32) NOT NULL,
                    queue_name VARCHAR(64) NOT NULL,
                    priority SMALLINT NOT NULL DEFAULT 2,
                    available_at TIMESTAMPTZ NOT NULL,
                    enqueued_at TIMESTAMPTZ NOT NULL,
                    concurrency_key VARCHAR(255),
                    rate_limit_key VARCHAR(255),
                    rate_limit_units INTEGER NOT NULL DEFAULT 1
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_queue_poll ON public.workflow_queue_items (queue_name, available_at, tenant_id, priority, id);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_paused_queue_items (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    tenant_id VARCHAR(128) NOT NULL,
                    rate_limit_key VARCHAR(255) NOT NULL,
                    run_id VARCHAR(64) NOT NULL,
                    step_run_id VARCHAR(64) NOT NULL,
                    step_created_at TIMESTAMPTZ NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    queue_name VARCHAR(64) NOT NULL,
                    priority SMALLINT NOT NULL DEFAULT 2,
                    requeue_after TIMESTAMPTZ NOT NULL,
                    concurrency_key VARCHAR(255),
                    rate_limit_units INTEGER NOT NULL DEFAULT 1,
                    created_at TIMESTAMPTZ NOT NULL
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_paused_queue_unpause ON public.workflow_paused_queue_items (requeue_after, tenant_id, rate_limit_key);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_queue_cursors (
                    queue_name VARCHAR(64) PRIMARY KEY,
                    last_serviced_tenant_id VARCHAR(128) NOT NULL DEFAULT '',
                    min_unprocessed_id BIGINT NOT NULL DEFAULT 0,
                    updated_at TIMESTAMPTZ NOT NULL
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS public.workflow_concurrency_slots (
                    sort_id BIGINT GENERATED BY DEFAULT AS IDENTITY NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    strategy_id VARCHAR(64) NOT NULL,
                    concurrency_key VARCHAR(255) NOT NULL,
                    run_id VARCHAR(64) NOT NULL,
                    step_run_id VARCHAR(64) NOT NULL,
                    step_created_at TIMESTAMPTZ NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    priority SMALLINT NOT NULL DEFAULT 2,
                    is_filled BOOLEAN NOT NULL DEFAULT FALSE,
                    next_strategy_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
                    queue_name VARCHAR(64) NOT NULL DEFAULT 'default',
                    rate_limit_key VARCHAR(255),
                    rate_limit_units INTEGER NOT NULL DEFAULT 1,
                    acquired_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (sort_id, tenant_id, strategy_id, step_run_id, step_created_at, retry_count)
                );
                """,
                "CREATE INDEX IF NOT EXISTS idx_wf_conc_slots_eval ON public.workflow_concurrency_slots (tenant_id, strategy_id, concurrency_key, is_filled, sort_id);",
                """
                CREATE TABLE IF NOT EXISTS public.workflow_rate_limit_buckets (
                    tenant_id VARCHAR(128) NOT NULL,
                    rate_limit_key VARCHAR(255) NOT NULL,
                    capacity INTEGER NOT NULL,
                    refill_per_second FLOAT NOT NULL,
                    tokens FLOAT NOT NULL,
                    refilled_at TIMESTAMPTZ NOT NULL,
                    paused_at TIMESTAMPTZ,
                    paused_until TIMESTAMPTZ,
                    PRIMARY KEY (tenant_id, rate_limit_key)
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS public.ip_stitch_routing_decisions (
                    id VARCHAR(64) NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL,
                    tenant_id VARCHAR(128) NOT NULL,
                    trace_id VARCHAR(128) NOT NULL,
                    correlation_id VARCHAR(255),
                    stitch_id VARCHAR(64) NOT NULL,
                    canonical_event_type VARCHAR(128) NOT NULL,
                    outcome VARCHAR(32) NOT NULL,
                    reason TEXT,
                    workflow_run_id VARCHAR(64),
                    PRIMARY KEY (id, created_at)
                );
                """,
                "ALTER TABLE public.ip_stitch_routing_decisions ALTER COLUMN trace_id TYPE VARCHAR(128);",
                "CREATE INDEX IF NOT EXISTS idx_ip_srd_tenant_trace ON public.ip_stitch_routing_decisions (tenant_id, trace_id, created_at);",
                "CREATE INDEX IF NOT EXISTS idx_ip_srd_tenant_corr ON public.ip_stitch_routing_decisions (tenant_id, correlation_id, created_at);",
                "CREATE INDEX IF NOT EXISTS idx_ip_srd_tenant_created ON public.ip_stitch_routing_decisions (tenant_id, created_at DESC);",
            ):
                await shard_session.execute(text(stmt))

            shard_polled_rls_tables = (
                "ip_outbox",
                "ip_processed_events",
                "ip_trace_events",
                "workflow_runs",
                "workflow_step_runs",
                "workflow_active_leases",
                "workflow_step_attempts",
                "workflow_payloads",
                "workflow_idempotency_keys",
                "workflow_matches",
                "workflow_match_conditions",
                "workflow_queue_items",
                "workflow_paused_queue_items",
                "workflow_concurrency_slots",
                "workflow_rate_limit_buckets",
            )
            for tbl in shard_polled_rls_tables:
                await shard_session.execute(
                    text(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;")
                )
                await shard_session.execute(
                    text(f"ALTER TABLE public.{tbl} NO FORCE ROW LEVEL SECURITY;")
                )
                await shard_session.execute(
                    text(f"DROP POLICY IF EXISTS tenant_isolation_{tbl} ON public.{tbl};")
                )
                await shard_session.execute(
                    text(f"""
                    CREATE POLICY tenant_isolation_{tbl} ON public.{tbl}
                        USING (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''))
                        WITH CHECK (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''));
                    """)
                )

            for widen_table, widen_col, widen_len in (
                ("inbound_records", "trace_id", 128),
                ("inbound_records", "parent_trace_id", 128),
                ("inbound_records", "original_trace_id", 128),
                ("outbound_records", "trace_id", 128),
                ("outbound_records", "parent_trace_id", 128),
                ("outbound_records", "original_trace_id", 128),
                ("replica_records", "trace_id", 128),
                ("replica_records", "parent_trace_id", 128),
                ("replica_records", "original_trace_id", 128),
                ("replica_rejections", "trace_id", 128),
                ("global_entity_map", "trace_id", 128),
                ("global_entity_map", "parent_trace_id", 128),
                ("global_entity_map", "original_trace_id", 128),
                ("normalization_ledger", "trace_id", 128),
                ("normalization_rejections", "trace_id", 128),
                ("pending_references", "trace_id", 128),
                ("ip_trace_events", "trace_id", 128),
                ("ip_trace_events", "actor", 255),
                ("ip_batch_manifests", "trace_id", 128),
                ("ip_batch_manifests", "parent_trace_id", 128),
                ("ip_batch_manifests", "original_trace_id", 128),
                ("ip_replay_ledger", "trace_id", 128),
                ("ip_replay_ledger", "parent_trace_id", 128),
                ("ip_replay_ledger", "original_trace_id", 128),
                ("ip_replay_ledger", "actor", 255),
                ("workflow_runs", "trace_id", 128),
                ("workflow_runs", "parent_trace_id", 128),
                ("workflow_runs", "original_trace_id", 128),
                ("ip_stitch_routing_decisions", "trace_id", 128),
                ("quarantine_records", "trace_id", 128),
                ("sync_runs", "trace_id", 128),
                ("mdm_meter_readings", "trace_id", 128),
                ("mdm_meter_readings", "parent_trace_id", 128),
                ("mdm_meter_readings", "original_trace_id", 128),
                ("mdm_service_points", "trace_id", 128),
                ("mdm_service_points", "parent_trace_id", 128),
                ("mdm_service_points", "original_trace_id", 128),
                ("mdm_billing_readings", "trace_id", 128),
                ("mdm_billing_readings", "parent_trace_id", 128),
                ("mdm_billing_readings", "original_trace_id", 128),
                ("tms_loads", "trace_id", 128),
                ("tms_loads", "parent_trace_id", 128),
                ("tms_loads", "original_trace_id", 128),
                ("tms_carriers", "trace_id", 128),
                ("tms_carriers", "parent_trace_id", 128),
                ("tms_carriers", "original_trace_id", 128),
            ):
                col_len_res = await shard_session.execute(
                    text(
                        """
                        SELECT character_maximum_length
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = :table_name
                          AND column_name = :column_name
                        """
                    ),
                    {"table_name": widen_table, "column_name": widen_col},
                )
                current_len = col_len_res.scalar_one_or_none()
                if current_len is not None and int(current_len) < widen_len:
                    await shard_session.execute(
                        text(
                            f"ALTER TABLE public.{widen_table} ALTER COLUMN {widen_col} TYPE VARCHAR({widen_len});"
                        )
                    )

            for idx_table, idx_sql in (
                (
                    "mdm_meter_readings",
                    "CREATE INDEX IF NOT EXISTS idx_mdm_readings_tenant_recorded ON public.mdm_meter_readings (tenant_id, recorded_at DESC, id);",
                ),
                (
                    "mdm_meter_readings",
                    "CREATE INDEX IF NOT EXISTS idx_mdm_readings_conn_recorded ON public.mdm_meter_readings (tenant_id, source_connection_id, recorded_at DESC, id);",
                ),
                (
                    "mdm_service_points",
                    "CREATE INDEX IF NOT EXISTS idx_mdm_sp_tenant_updated ON public.mdm_service_points (tenant_id, updated_at DESC, id);",
                ),
                (
                    "mdm_service_points",
                    "CREATE INDEX IF NOT EXISTS idx_mdm_sp_conn_updated ON public.mdm_service_points (tenant_id, source_connection_id, updated_at DESC, id);",
                ),
                (
                    "mdm_billing_readings",
                    "CREATE INDEX IF NOT EXISTS idx_mdm_billing_tenant_recorded ON public.mdm_billing_readings (tenant_id, recorded_at DESC, id);",
                ),
                (
                    "mdm_billing_readings",
                    "CREATE INDEX IF NOT EXISTS idx_mdm_billing_conn_recorded ON public.mdm_billing_readings (tenant_id, source_connection_id, recorded_at DESC, id);",
                ),
                (
                    "tms_loads",
                    "CREATE INDEX IF NOT EXISTS idx_tms_loads_tenant_updated ON public.tms_loads (tenant_id, updated_at DESC, id);",
                ),
                (
                    "tms_loads",
                    "CREATE INDEX IF NOT EXISTS idx_tms_loads_conn_updated ON public.tms_loads (tenant_id, source_connection_id, updated_at DESC, id);",
                ),
                (
                    "tms_carriers",
                    "CREATE INDEX IF NOT EXISTS idx_tms_carriers_tenant_updated ON public.tms_carriers (tenant_id, updated_at DESC, id);",
                ),
                (
                    "tms_carriers",
                    "CREATE INDEX IF NOT EXISTS idx_tms_carriers_conn_updated ON public.tms_carriers (tenant_id, source_connection_id, updated_at DESC, id);",
                ),
            ):
                await shard_session.execute(
                    text(
                        f"""
                        DO $$
                        BEGIN
                            IF to_regclass('public.{idx_table}') IS NOT NULL THEN
                                EXECUTE '{idx_sql}';
                            END IF;
                        END $$;
                        """
                    )
                )

            for rls_table in (
                "inbound_records",
                "outbound_records",
                "quarantine_records",
                "replica_records",
                "replica_rejections",
                "global_entity_map",
                "normalization_ledger",
                "normalization_rejections",
                "pending_references",
                "ip_batch_manifests",
                "ip_replay_ledger",
                "ip_stitch_routing_decisions",
                "sync_runs",
                "stream_sync_state",
                "mdm_meter_readings",
                "mdm_service_points",
                "mdm_billing_readings",
                "tms_loads",
                "tms_carriers",
            ):
                await shard_session.execute(
                    text(
                        f"""
                        DO $$
                        BEGIN
                            IF to_regclass('public.{rls_table}') IS NOT NULL THEN
                                ALTER TABLE public.{rls_table} ENABLE ROW LEVEL SECURITY;
                                ALTER TABLE public.{rls_table} FORCE ROW LEVEL SECURITY;
                                DROP POLICY IF EXISTS tenant_isolation_{rls_table} ON public.{rls_table};
                                CREATE POLICY tenant_isolation_{rls_table} ON public.{rls_table}
                                    USING (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''))
                                    WITH CHECK (tenant_id = NULLIF(current_setting('platform.current_tenant_id', true), ''));
                            END IF;
                        END $$;
                        """
                    )
                )
            await shard_session.commit()
    finally:
        await shard_provider.close()


_EDI_ACK_MODE_DDL: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "edi": (
        (
            "edi.trading_partners",
            (
                "ALTER TABLE edi.trading_partners ADD COLUMN IF NOT EXISTS functional_ack_mode VARCHAR(24) NOT NULL DEFAULT 'NONE';",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint c
                        JOIN pg_class rel ON rel.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'edi'
                          AND rel.relname = 'trading_partners'
                          AND c.conname = 'chk_trading_partners_ack_mode'
                    ) THEN
                        ALTER TABLE edi.trading_partners
                        ADD CONSTRAINT chk_trading_partners_ack_mode
                        CHECK (functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS'));
                    END IF;
                END $$;
                """,
            ),
        ),
        (
            "edi.inbound_routes",
            (
                "ALTER TABLE edi.inbound_routes ADD COLUMN IF NOT EXISTS functional_ack_mode VARCHAR(24);",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint c
                        JOIN pg_class rel ON rel.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'edi'
                          AND rel.relname = 'inbound_routes'
                          AND c.conname = 'chk_inbound_routes_ack_mode'
                    ) THEN
                        ALTER TABLE edi.inbound_routes
                        ADD CONSTRAINT chk_inbound_routes_ack_mode
                        CHECK (functional_ack_mode IS NULL OR functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS'));
                    END IF;
                END $$;
                """,
                "ALTER TABLE edi.inbound_routes ADD COLUMN IF NOT EXISTS webhook_payload_format VARCHAR(32) NOT NULL DEFAULT 'EDI_JSON';",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint c
                        JOIN pg_class rel ON rel.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'edi'
                          AND rel.relname = 'inbound_routes'
                          AND c.conname = 'chk_inbound_routes_webhook_payload_format'
                    ) THEN
                        ALTER TABLE edi.inbound_routes
                        ADD CONSTRAINT chk_inbound_routes_webhook_payload_format
                        CHECK (webhook_payload_format IN ('EDI_JSON', 'BUSINESS_JSON'));
                    END IF;
                END $$;
                """,
            ),
        ),
    ),
    "public": (
        (
            "public.trading_partners",
            (
                "ALTER TABLE public.trading_partners ADD COLUMN IF NOT EXISTS functional_ack_mode VARCHAR(24) NOT NULL DEFAULT 'NONE';",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint c
                        JOIN pg_class rel ON rel.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'public'
                          AND rel.relname = 'trading_partners'
                          AND c.conname = 'chk_trading_partners_ack_mode'
                    ) THEN
                        ALTER TABLE public.trading_partners
                        ADD CONSTRAINT chk_trading_partners_ack_mode
                        CHECK (functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS'));
                    END IF;
                END $$;
                """,
            ),
        ),
        (
            "public.inbound_routes",
            (
                "ALTER TABLE public.inbound_routes ADD COLUMN IF NOT EXISTS functional_ack_mode VARCHAR(24);",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint c
                        JOIN pg_class rel ON rel.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'public'
                          AND rel.relname = 'inbound_routes'
                          AND c.conname = 'chk_inbound_routes_ack_mode'
                    ) THEN
                        ALTER TABLE public.inbound_routes
                        ADD CONSTRAINT chk_inbound_routes_ack_mode
                        CHECK (functional_ack_mode IS NULL OR functional_ack_mode IN ('NONE', 'ON_ACCEPT', 'ALWAYS'));
                    END IF;
                END $$;
                """,
                "ALTER TABLE public.inbound_routes ADD COLUMN IF NOT EXISTS webhook_payload_format VARCHAR(32) NOT NULL DEFAULT 'EDI_JSON';",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint c
                        JOIN pg_class rel ON rel.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'public'
                          AND rel.relname = 'inbound_routes'
                          AND c.conname = 'chk_inbound_routes_webhook_payload_format'
                    ) THEN
                        ALTER TABLE public.inbound_routes
                        ADD CONSTRAINT chk_inbound_routes_webhook_payload_format
                        CHECK (webhook_payload_format IN ('EDI_JSON', 'BUSINESS_JSON'));
                    END IF;
                END $$;
                """,
            ),
        ),
    ),
}


async def _table_exists(session: AsyncSession, qualified_table: str) -> bool:
    result = await session.execute(
        text("SELECT to_regclass(:qualified_table) IS NOT NULL;"),
        {"qualified_table": qualified_table},
    )
    return bool(result.scalar_one())


async def _reconcile_edi_ack_mode_columns(
    session: AsyncSession,
    *,
    schema_name: str,
) -> None:
    """Idempotently add functional_ack_mode columns and check constraints for EDI tables."""
    table_ddl_pairs = _EDI_ACK_MODE_DDL[schema_name]
    for qualified_table, statements in table_ddl_pairs:
        if not await _table_exists(session, qualified_table):
            continue
        for stmt in statements:
            await session.execute(text(stmt))


async def _reconcile_edi_global_schema(session: AsyncSession) -> None:
    """Reconciles amended single-migration EDI columns on the Control Plane (global_db)."""
    await _reconcile_edi_ack_mode_columns(session, schema_name="edi")


async def _reconcile_edi_ack_receipts_table(shard_session: AsyncSession) -> None:
    """Idempotently reconciles public.ack_receipts columns, indexes, and RLS policy."""
    if not await _table_exists(shard_session, "public.ack_receipts"):
        return

    for stmt in (
        "ALTER TABLE public.ack_receipts ADD COLUMN IF NOT EXISTS ack_trace_id VARCHAR(128);",
        "ALTER TABLE public.ack_receipts ADD COLUMN IF NOT EXISTS direction VARCHAR(16) NOT NULL DEFAULT 'OUTBOUND';",
        "ALTER TABLE public.ack_receipts ADD COLUMN IF NOT EXISTS control_number VARCHAR(64);",
        "ALTER TABLE public.ack_receipts ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();",
        "CREATE INDEX IF NOT EXISTS ix_ack_receipts_ack_trace_id ON public.ack_receipts (ack_trace_id);",
        "CREATE INDEX IF NOT EXISTS ix_ack_receipts_tenant_id ON public.ack_receipts (tenant_id);",
        "CREATE INDEX IF NOT EXISTS ix_ack_receipts_trace_id ON public.ack_receipts (trace_id);",
    ):
        await shard_session.execute(text(stmt))

    idx_def_result = await shard_session.execute(
        text(
            """
            SELECT pg_get_indexdef(c.oid)
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = :schema_name
              AND c.relname = :index_name;
            """
        ),
        {
            "schema_name": "public",
            "index_name": "uq_ack_receipts_outbound_trace_type",
        },
    )
    existing_idx_def = idx_def_result.scalar_one_or_none()
    if isinstance(existing_idx_def, str) and "WHERE (direction" not in existing_idx_def:
        await shard_session.execute(
            text("DROP INDEX IF EXISTS public.uq_ack_receipts_outbound_trace_type;")
        )

    edi_reconcile_metadata = MetaData()
    ack_receipts_table = Table(
        "ack_receipts",
        edi_reconcile_metadata,
        Column("tenant_id", String(128)),
        Column("trace_id", String(128)),
        Column("ack_trace_id", String(128)),
        Column("type", String(50)),
        Column("direction", String(16)),
        Column("control_number", String(64)),
        schema="public",
    )
    outbound_ack_idx = Index(
        "uq_ack_receipts_outbound_trace_type",
        ack_receipts_table.c.tenant_id,
        ack_receipts_table.c.trace_id,
        ack_receipts_table.c.type,
        unique=True,
        postgresql_where=column("direction") == literal("OUTBOUND"),
    )
    await shard_session.execute(CreateIndex(outbound_ack_idx, if_not_exists=True))

    inbound_ack_idx = Index(
        "uq_ack_receipts_inbound_trace_ack_ctrl",
        ack_receipts_table.c.tenant_id,
        ack_receipts_table.c.trace_id,
        ack_receipts_table.c.ack_trace_id,
        text("COALESCE(control_number, '')"),
        unique=True,
        postgresql_where=column("direction") == literal("INBOUND"),
    )
    await shard_session.execute(CreateIndex(inbound_ack_idx, if_not_exists=True))

    await shard_session.execute(text("ALTER TABLE public.ack_receipts ENABLE ROW LEVEL SECURITY;"))
    await shard_session.execute(
        text("DROP POLICY IF EXISTS tenant_isolation_ack_receipts ON public.ack_receipts;")
    )
    await shard_session.execute(
        text(
            """
            CREATE POLICY tenant_isolation_ack_receipts ON public.ack_receipts
                USING (tenant_id = current_setting('platform.current_tenant_id', true))
                WITH CHECK (tenant_id = current_setting('platform.current_tenant_id', true));
            """
        )
    )


async def _reconcile_edi_messages_table(shard_session: AsyncSession) -> None:
    """Idempotently reconciles public.edi_messages columns and lookup indexes on edi_shard."""
    if not await _table_exists(shard_session, "public.edi_messages"):
        return
    await shard_session.execute(
        text(
            "ALTER TABLE public.edi_messages ADD COLUMN IF NOT EXISTS doc_index INTEGER NOT NULL DEFAULT 0;"
        )
    )
    await shard_session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_edi_messages_tenant_dir_ctrl "
            "ON public.edi_messages (tenant_id, direction, interchange_control_no);"
        )
    )


async def _reconcile_edi_json_and_business_json_tables(shard_session: AsyncSession) -> None:
    """Idempotently reconciles public.api_gateway, public.edi_json (doc_index), and public.business_json."""
    if await _table_exists(shard_session, "public.api_gateway"):
        await shard_session.execute(
            text(
                "ALTER TABLE public.api_gateway ADD COLUMN IF NOT EXISTS doc_index INTEGER NOT NULL DEFAULT 0;"
            )
        )
    if await _table_exists(shard_session, "public.edi_json"):
        for stmt in (
            "ALTER TABLE public.edi_json ADD COLUMN IF NOT EXISTS doc_index INTEGER NOT NULL DEFAULT 0;",
            "CREATE INDEX IF NOT EXISTS ix_edi_json_trace_doc ON public.edi_json (trace_id, doc_index);",
            "CREATE INDEX IF NOT EXISTS ix_edi_json_created_at ON public.edi_json (created_at);",
            """
            DELETE FROM public.edi_json
            WHERE id IN (
                SELECT id FROM (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY tenant_id, trace_id, direction, doc_index
                               ORDER BY created_at DESC, id DESC
                           ) AS rn
                    FROM public.edi_json
                ) ranked
                WHERE ranked.rn > 1
            );
            """,
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_edi_json_tenant_trace_dir_doc ON public.edi_json (tenant_id, trace_id, direction, doc_index);",
        ):
            await shard_session.execute(text(stmt))

    await shard_session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS public.business_json (
                id VARCHAR(128) NOT NULL PRIMARY KEY,
                trace_id VARCHAR(128) NOT NULL,
                direction VARCHAR(50) NOT NULL,
                doc_index INTEGER NOT NULL DEFAULT 0,
                trading_partner_id VARCHAR(255),
                partner_account_id VARCHAR(128),
                account_id VARCHAR(128),
                account_name VARCHAR(255),
                transaction_type VARCHAR(50),
                standard VARCHAR(50),
                document_type VARCHAR(128) NOT NULL,
                schema_version VARCHAR(32) NOT NULL DEFAULT '1.0',
                business_metadata JSONB,
                payload JSONB,
                storage_uri VARCHAR(1024),
                status VARCHAR(50) NOT NULL,
                status_message TEXT,
                error_code VARCHAR(50),
                error_details JSONB,
                replay_count INTEGER NOT NULL DEFAULT 0,
                parent_trace_id VARCHAR(128),
                original_trace_id VARCHAR(128),
                tenant_id VARCHAR(128) NOT NULL DEFAULT current_setting('platform.current_tenant_id')::varchar,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT chk_business_json_data_or_uri CHECK (payload IS NOT NULL OR storage_uri IS NOT NULL)
            );
            """
        )
    )
    for stmt in (
        "CREATE INDEX IF NOT EXISTS ix_business_json_business_metadata ON public.business_json USING gin (business_metadata);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_trace_doc ON public.business_json (trace_id, doc_index);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_created_at ON public.business_json (created_at);",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_business_json_tenant_trace_dir_doc ON public.business_json (tenant_id, trace_id, direction, doc_index);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_tenant_id ON public.business_json (tenant_id);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_trace_id ON public.business_json (trace_id);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_trading_partner_id ON public.business_json (trading_partner_id);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_partner_account_id ON public.business_json (partner_account_id);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_account_id ON public.business_json (account_id);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_transaction_type ON public.business_json (transaction_type);",
        "CREATE INDEX IF NOT EXISTS ix_business_json_document_type ON public.business_json (document_type);",
    ):
        await shard_session.execute(text(stmt))

    await shard_session.execute(text("ALTER TABLE public.business_json ENABLE ROW LEVEL SECURITY;"))
    await shard_session.execute(
        text("DROP POLICY IF EXISTS tenant_isolation_business_json ON public.business_json;")
    )
    await shard_session.execute(
        text(
            """
            CREATE POLICY tenant_isolation_business_json ON public.business_json
                USING (tenant_id = current_setting('platform.current_tenant_id', true))
                WITH CHECK (tenant_id = current_setting('platform.current_tenant_id', true));
            """
        )
    )


async def _reconcile_edi_shard(shard_url: str) -> None:
    """Reconciles amended single-migration EDI columns, indexes, and RLS on an edi_shard DB."""
    shard_provider = DatabaseProvider.from_url(shard_url)
    try:
        async with shard_provider.session() as shard_session:
            await _reconcile_edi_ack_mode_columns(shard_session, schema_name="public")
            await _reconcile_edi_ack_receipts_table(shard_session)
            await _reconcile_edi_messages_table(shard_session)
            await _reconcile_edi_json_and_business_json_tables(shard_session)
            await shard_session.commit()
    finally:
        await shard_provider.close()


async def _reconcile_target_shards(target: str, settings: PlatformDatabaseSettings) -> None:
    if target in ("all", "ip"):
        shard_urls = await resolve_ip_shard_urls(settings.global_url, settings, os.environ)
        for shard_url in shard_urls:
            await _reconcile_ip_shard(shard_url)
        logger.info("ip_schema_reconciled", shards_reconciled=len(shard_urls))
    if target in ("all", "edi"):
        edi_shard_urls = await resolve_edi_shard_urls(settings.global_url, settings, os.environ)
        for shard_url in edi_shard_urls:
            await _reconcile_edi_shard(shard_url)
        logger.info("edi_schema_reconciled", shards_reconciled=len(edi_shard_urls))


async def reconcile(domain: str = "all", *, skip_dotenv: bool = False) -> None:
    """Applies missing DDL and initial reference data to eliminate schema drift."""
    target = validate_reconcile_domain(domain)
    settings = _load_database_settings(skip_dotenv=skip_dotenv)
    provider = DatabaseProvider.from_url(settings.global_url)

    try:
        async with provider.session() as session:
            # 1. IP Domain: connection_entities (Control Plane configuration only; runtime watermarks live in Data Plane)
            if target in ("all", "ip"):
                await session.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS ip.connection_entities (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        tenant_id VARCHAR(128) NOT NULL,
                        connection_id VARCHAR(64) NOT NULL REFERENCES ip.connections(id) ON DELETE CASCADE,
                        stream_name VARCHAR(128) NOT NULL,
                        sync_mode VARCHAR(32) NOT NULL DEFAULT 'INCREMENTAL',
                        schedule VARCHAR(32) NOT NULL DEFAULT 'manual',
                        sync_from VARCHAR(32) NOT NULL DEFAULT 'all',
                        sync_from_at TIMESTAMPTZ,
                        is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                        canonical_entity_type VARCHAR(128),
                        primary_key JSONB NOT NULL DEFAULT '[]'::jsonb,
                        fields_schema JSONB NOT NULL DEFAULT '[]'::jsonb,
                        cursor_field VARCHAR(128),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        CONSTRAINT uq_ip_connection_entities_tenant_conn_stream
                            UNIQUE (tenant_id, connection_id, stream_name)
                    );
                    """)
                )
                await session.execute(
                    text(
                        """
                        ALTER TABLE ip.connection_entities
                            DROP COLUMN IF EXISTS cursor_value,
                            DROP COLUMN IF EXISTS records_synced_count,
                            DROP COLUMN IF EXISTS last_synced_at;
                        """
                    )
                )
                await session.execute(text("DROP TABLE IF EXISTS ip.sync_runs CASCADE;"))
                await session.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS idx_ip_connection_entities_conn ON ip.connection_entities (tenant_id, connection_id);"
                    )
                )
                await session.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS idx_ip_connection_entities_due_schedule ON ip.connection_entities (schedule) WHERE is_enabled = true AND schedule != 'manual';"
                    )
                )

                # Drop obsolete legacy tables if present
                await session.execute(
                    text("""
                    DO $$
                    BEGIN
                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = 'ip' AND table_name = 'connection_stream_state'
                        ) THEN
                            DROP TABLE ip.connection_stream_state CASCADE;
                        END IF;
                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = 'ip' AND table_name = 'connection_stream_states'
                        ) THEN
                            DROP TABLE ip.connection_stream_states CASCADE;
                        END IF;
                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = 'ip' AND table_name = 'connection_catalogs'
                        ) THEN
                            DROP TABLE ip.connection_catalogs CASCADE;
                        END IF;
                    END $$;
                    """)
                )
                await session.commit()

                # Reconcile NO_AUTH connections to ACTIVE status in chunks and enforce DB CheckConstraint
                activated_count = await _execute_chunked_mutation(
                    session,
                    """
                    WITH batch AS (
                        SELECT id
                        FROM ip.connections
                        WHERE auth_type = 'NO_AUTH' AND status = 'PENDING_AUTH'
                        LIMIT :batch_size
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE ip.connections AS target
                    SET status = 'ACTIVE', updated_at = NOW()
                    FROM batch
                    WHERE target.id = batch.id
                    RETURNING target.id;
                    """,
                )
                if activated_count > 0:
                    logger.info("reconciled_no_auth_connections", activated_count=activated_count)

                await session.execute(
                    text("""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1
                            FROM pg_constraint c
                            JOIN pg_namespace n ON n.oid = c.connamespace
                            WHERE n.nspname = 'ip'
                              AND c.conname = 'ck_ip_connections_no_auth_not_pending'
                        ) THEN
                            ALTER TABLE ip.connections
                            ADD CONSTRAINT ck_ip_connections_no_auth_not_pending
                            CHECK (NOT (auth_type = 'NO_AUTH' AND status = 'PENDING_AUTH'));
                        END IF;
                    END
                    $$;
                    """)
                )

                await session.execute(
                    text(
                        "ALTER TABLE ip.connection_entities ADD COLUMN IF NOT EXISTS canonical_entity_type VARCHAR(128);"
                    )
                )
                await session.execute(text("DROP TABLE IF EXISTS ip.transformations CASCADE;"))
                await session.execute(
                    text(
                        """
                        CREATE TABLE IF NOT EXISTS ip.mapping_specs (
                            id VARCHAR(64) NOT NULL PRIMARY KEY,
                            tenant_id VARCHAR(128) NOT NULL,
                            name VARCHAR(255) NOT NULL,
                            description TEXT NOT NULL DEFAULT '',
                            source_type VARCHAR(128) NOT NULL,
                            target_connection_id VARCHAR(64) NOT NULL REFERENCES ip.connections(id) ON DELETE RESTRICT,
                            target_entity_name VARCHAR(128) NOT NULL,
                            rules JSONB NOT NULL DEFAULT '[]'::jsonb,
                            is_active BOOLEAN NOT NULL DEFAULT TRUE,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            CONSTRAINT uq_ip_mapping_specs_tenant_target
                                UNIQUE (tenant_id, source_type, target_connection_id, target_entity_name)
                        );
                        """
                    )
                )
                await session.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS idx_ip_mapping_specs_lookup ON ip.mapping_specs (tenant_id, source_type, target_connection_id);"
                    )
                )
                await session.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            ALTER TABLE ip.mapping_specs
                                DROP CONSTRAINT IF EXISTS uq_ip_mapping_specs_tenant_target_version,
                                DROP COLUMN IF EXISTS version;
                            IF NOT EXISTS (
                                SELECT 1
                                FROM pg_constraint c
                                JOIN pg_class rel ON rel.oid = c.conrelid
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip'
                                  AND rel.relname = 'mapping_specs'
                                  AND c.conname = 'uq_ip_mapping_specs_tenant_target'
                            ) THEN
                                ALTER TABLE ip.mapping_specs
                                ADD CONSTRAINT uq_ip_mapping_specs_tenant_target
                                UNIQUE (tenant_id, source_type, target_connection_id, target_entity_name);
                            END IF;
                        END $$;
                        """
                    )
                )
                # Clean V1 Blueprint & Multi-Slot Stitch Schema Reconciliation
                await _execute_chunked_mutation(
                    session,
                    """
                    WITH batch AS (
                        SELECT id, tenant_id
                        FROM ip.stitches
                        WHERE tenant_id IN ('*', :platform_tenant_id)
                        LIMIT :batch_size
                        FOR UPDATE SKIP LOCKED
                    )
                    DELETE FROM ip.stitches AS target
                    USING batch
                    WHERE target.id = batch.id
                      AND target.tenant_id = batch.tenant_id
                    RETURNING target.id;
                    """,
                    params={"platform_tenant_id": PLATFORM_TENANT_ID},
                )
                await session.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'uq_ip_connections_id_tenant'
                            ) THEN
                                ALTER TABLE ip.connections
                                    ADD CONSTRAINT uq_ip_connections_id_tenant UNIQUE (id, tenant_id);
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'uq_ip_connection_entities_id_tenant'
                            ) THEN
                                ALTER TABLE ip.connection_entities
                                    ADD CONSTRAINT uq_ip_connection_entities_id_tenant UNIQUE (id, tenant_id);
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'uq_ip_mapping_specs_id_tenant'
                            ) THEN
                                ALTER TABLE ip.mapping_specs
                                    ADD CONSTRAINT uq_ip_mapping_specs_id_tenant UNIQUE (id, tenant_id);
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'uq_ip_stitches_id_tenant'
                            ) THEN
                                ALTER TABLE ip.stitches
                                    ADD CONSTRAINT uq_ip_stitches_id_tenant UNIQUE (id, tenant_id);
                            END IF;
                        END $$;
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = 'ip'
                                  AND table_name = 'stitches'
                                  AND column_name = 'target_workflow_id'
                            ) AND NOT EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = 'ip'
                                  AND table_name = 'stitches'
                                  AND column_name = 'blueprint_id'
                            ) THEN
                                ALTER TABLE ip.stitches RENAME COLUMN target_workflow_id TO blueprint_id;
                            END IF;
                        END $$;
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        ALTER TABLE ip.stitches
                            DROP COLUMN IF EXISTS filter_conditions,
                            DROP COLUMN IF EXISTS linked_stitch_id,
                            ADD COLUMN IF NOT EXISTS blueprint_id VARCHAR(128) NOT NULL DEFAULT '',
                            ADD COLUMN IF NOT EXISTS blueprint_version INTEGER NOT NULL DEFAULT 1,
                            ADD COLUMN IF NOT EXISTS status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
                            ADD COLUMN IF NOT EXISTS source_connection_entity_id VARCHAR(64) NULL,
                            ADD COLUMN IF NOT EXISTS source_canonical_type VARCHAR(128) NULL,
                            ADD COLUMN IF NOT EXISTS mapping_spec_id VARCHAR(64) REFERENCES ip.mapping_specs(id) ON DELETE SET NULL,
                            ADD COLUMN IF NOT EXISTS condition JSONB NULL,
                            ADD COLUMN IF NOT EXISTS config JSONB NOT NULL DEFAULT '{}'::jsonb,
                            ADD COLUMN IF NOT EXISTS event_routes JSONB NOT NULL DEFAULT '[]'::jsonb,
                            ADD COLUMN IF NOT EXISTS idempotency_key_field VARCHAR(128) NOT NULL DEFAULT '',
                            ADD COLUMN IF NOT EXISTS concurrency_key_field VARCHAR(128) NOT NULL DEFAULT '';
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        CREATE TABLE IF NOT EXISTS ip.stitch_connection_bindings (
                            stitch_id VARCHAR(64) NOT NULL,
                            tenant_id VARCHAR(128) NOT NULL,
                            slot_key VARCHAR(64) NOT NULL,
                            connection_id VARCHAR(64) NOT NULL,
                            position INTEGER NOT NULL DEFAULT 0 CHECK (position >= 0),
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            PRIMARY KEY (stitch_id, tenant_id, slot_key, connection_id),
                            CONSTRAINT uq_ip_stitch_bindings_slot_position
                                UNIQUE (stitch_id, tenant_id, slot_key, position),
                            CONSTRAINT fk_ip_stitch_bindings_stitch
                                FOREIGN KEY (stitch_id, tenant_id)
                                REFERENCES ip.stitches (id, tenant_id) ON DELETE CASCADE,
                            CONSTRAINT fk_ip_stitch_bindings_connection
                                FOREIGN KEY (connection_id, tenant_id)
                                REFERENCES ip.connections (id, tenant_id) ON DELETE RESTRICT
                        );
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        CREATE INDEX IF NOT EXISTS ix_ip_stitch_bindings_tenant_conn
                            ON ip.stitch_connection_bindings (tenant_id, connection_id);
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = 'ip'
                                  AND table_name = 'stitches'
                                  AND column_name = 'is_active'
                            ) THEN
                                UPDATE ip.stitches
                                SET status = CASE WHEN is_active THEN 'ACTIVE' ELSE 'PAUSED' END
                                WHERE status = 'DRAFT';
                                ALTER TABLE ip.stitches DROP COLUMN is_active;
                            END IF;
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = 'ip'
                                  AND table_name = 'stitches'
                                  AND column_name = 'target_connection_id'
                            ) THEN
                                INSERT INTO ip.stitch_connection_bindings (
                                    stitch_id, tenant_id, slot_key, connection_id, position
                                )
                                SELECT s.id, s.tenant_id, 'destination', s.target_connection_id, 0
                                FROM ip.stitches s
                                JOIN ip.connections c
                                  ON c.id = s.target_connection_id
                                 AND c.tenant_id = s.tenant_id
                                WHERE s.target_connection_id IS NOT NULL
                                ON CONFLICT DO NOTHING;
                                DROP INDEX IF EXISTS ip.ix_ip_stitches_target_connection_id;
                                ALTER TABLE ip.stitches DROP COLUMN target_connection_id;
                            END IF;
                            DROP INDEX IF EXISTS ip.uq_ip_stitches_concrete_id;
                            DROP INDEX IF EXISTS ip.ix_ip_stitches_target_workflow;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'ck_ip_stitches_status'
                            ) THEN
                                ALTER TABLE ip.stitches
                                    ADD CONSTRAINT ck_ip_stitches_status
                                    CHECK (status IN ('DRAFT', 'ACTIVE', 'PAUSED'));
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'ck_ip_stitches_single_source_mode'
                            ) THEN
                                ALTER TABLE ip.stitches
                                    ADD CONSTRAINT ck_ip_stitches_single_source_mode
                                    CHECK (NOT (source_connection_entity_id IS NOT NULL AND source_canonical_type IS NOT NULL));
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'fk_ip_stitches_source_connection_entity'
                            ) THEN
                                ALTER TABLE ip.stitches
                                    ADD CONSTRAINT fk_ip_stitches_source_connection_entity
                                    FOREIGN KEY (source_connection_entity_id, tenant_id)
                                    REFERENCES ip.connection_entities (id, tenant_id)
                                    ON DELETE RESTRICT;
                            END IF;
                        END $$;
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        CREATE INDEX IF NOT EXISTS ix_ip_stitches_tenant_blueprint
                            ON ip.stitches (tenant_id, blueprint_id);
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        CREATE INDEX IF NOT EXISTS ix_ip_stitches_tenant_status
                            ON ip.stitches (tenant_id, status);
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        DROP TABLE IF EXISTS ip.stitch_task_configs CASCADE;
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        CREATE TABLE IF NOT EXISTS ip.connection_policies (
                            id VARCHAR(64) NOT NULL PRIMARY KEY,
                            tenant_id VARCHAR(128) NOT NULL,
                            connection_id VARCHAR(64) NOT NULL REFERENCES ip.connections(id) ON DELETE CASCADE,
                            max_query_window_days INTEGER NOT NULL DEFAULT 1,
                            max_query_window_hours INTEGER,
                            min_query_window_minutes INTEGER NOT NULL DEFAULT 15,
                            max_entities_per_call INTEGER NOT NULL DEFAULT 100,
                            max_records_per_batch INTEGER NOT NULL DEFAULT 10000,
                            supports_wildcard_queries BOOLEAN NOT NULL DEFAULT FALSE,
                            max_concurrency INTEGER NOT NULL DEFAULT 2,
                            rate_limit_rpm INTEGER NOT NULL DEFAULT 60,
                            cooldown_seconds_between_calls DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                            blackout_cron_schedule VARCHAR(64),
                            blackout_duration_minutes INTEGER NOT NULL DEFAULT 0,
                            vendor_quirks JSONB NOT NULL DEFAULT '{}'::jsonb,
                            is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            CONSTRAINT uq_ip_conn_policies_conn_id UNIQUE (connection_id),
                            CONSTRAINT chk_ip_cpol_window_days CHECK (max_query_window_days > 0),
                            CONSTRAINT chk_ip_cpol_min_window_minutes CHECK (min_query_window_minutes > 0),
                            CONSTRAINT chk_ip_cpol_max_entities CHECK (max_entities_per_call > 0),
                            CONSTRAINT chk_ip_cpol_max_records CHECK (max_records_per_batch > 0),
                            CONSTRAINT chk_ip_cpol_concurrency CHECK (max_concurrency > 0),
                            CONSTRAINT chk_ip_cpol_rpm CHECK (rate_limit_rpm > 0)
                        );
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        CREATE INDEX IF NOT EXISTS idx_ip_conn_policies_lookup
                            ON ip.connection_policies (tenant_id, connection_id);
                        """
                    )
                )
                await session.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'chk_ip_cpol_min_window_minutes'
                            ) THEN
                                ALTER TABLE ip.connection_policies
                                ADD CONSTRAINT chk_ip_cpol_min_window_minutes CHECK (min_query_window_minutes > 0);
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'chk_ip_cpol_max_entities'
                            ) THEN
                                ALTER TABLE ip.connection_policies
                                ADD CONSTRAINT chk_ip_cpol_max_entities CHECK (max_entities_per_call > 0);
                            END IF;
                            IF NOT EXISTS (
                                SELECT 1 FROM pg_constraint c
                                JOIN pg_namespace n ON n.oid = c.connamespace
                                WHERE n.nspname = 'ip' AND c.conname = 'chk_ip_cpol_max_records'
                            ) THEN
                                ALTER TABLE ip.connection_policies
                                ADD CONSTRAINT chk_ip_cpol_max_records CHECK (max_records_per_batch > 0);
                            END IF;
                        END $$;
                        """
                    )
                )
                await session.commit()

                await session.execute(text("DROP TABLE IF EXISTS ip.simulator_sandboxes CASCADE;"))
                await session.execute(
                    text("""
                    DO $$
                    BEGIN
                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = 'ip' AND table_name = 'simulator_entities'
                        ) AND NOT EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_schema = 'ip'
                              AND table_name = 'simulator_entities'
                              AND column_name = 'connection_id'
                        ) THEN
                            DROP TABLE ip.simulator_entities CASCADE;
                        END IF;
                    END $$;
                    """)
                )
                await session.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS ip.simulator_entities (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        tenant_id VARCHAR(128) NOT NULL,
                        connection_id VARCHAR(64) NOT NULL REFERENCES ip.connections(id) ON DELETE CASCADE,
                        entity_name VARCHAR(128) NOT NULL,
                        primary_key_field VARCHAR(128) NOT NULL,
                        cursor_field VARCHAR(128) NOT NULL,
                        push_mode VARCHAR(32) NOT NULL DEFAULT 'RANDOM_BURST',
                        push_config JSONB NOT NULL DEFAULT '{}'::jsonb,
                        records_per_pull INTEGER NOT NULL DEFAULT 25,
                        cursor_step_seconds INTEGER NOT NULL DEFAULT 60,
                        velocity_mode VARCHAR(32) NOT NULL DEFAULT 'ENTITY_TRANSACTIONAL',
                        sample_blueprint JSONB NOT NULL,
                        inferred_json_schema JSONB NOT NULL,
                        chaos_policy JSONB NOT NULL DEFAULT '{}'::jsonb,
                        version INTEGER NOT NULL DEFAULT 1,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        CONSTRAINT uq_ip_simulator_entity_conn_name UNIQUE (tenant_id, connection_id, entity_name)
                    );
                    """)
                )
                for cp_table in (
                    "connections",
                    "connection_entities",
                    "mapping_specs",
                    "connection_policies",
                    "stitches",
                    "webhook_endpoints",
                    "simulator_entities",
                    "outbox",
                ):
                    await session.execute(
                        text(
                            f"""
                            DO $$
                            BEGIN
                                IF to_regclass('ip.{cp_table}') IS NOT NULL THEN
                                    ALTER TABLE ip.{cp_table} ALTER COLUMN tenant_id TYPE VARCHAR(128);
                                END IF;
                            END $$;
                            """
                        )
                    )
                await session.execute(
                    text("""
                    ALTER TABLE ip.simulator_entities
                    ADD COLUMN IF NOT EXISTS push_mode VARCHAR(32) NOT NULL DEFAULT 'RANDOM_BURST',
                    ADD COLUMN IF NOT EXISTS push_config JSONB NOT NULL DEFAULT '{}'::jsonb;
                    """)
                )
                await session.commit()

                await _execute_chunked_mutation(
                    session,
                    """
                    WITH batch AS (
                        SELECT se.id
                        FROM ip.simulator_entities AS se
                        WHERE NOT EXISTS (
                            SELECT 1 FROM ip.connections AS c WHERE c.id = se.connection_id
                        )
                        LIMIT :batch_size
                        FOR UPDATE SKIP LOCKED
                    )
                    DELETE FROM ip.simulator_entities AS target
                    USING batch
                    WHERE target.id = batch.id
                    RETURNING target.id;
                    """,
                )

                await session.execute(
                    text("""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1
                            FROM pg_constraint c
                            JOIN pg_class rel ON rel.oid = c.conrelid
                            JOIN pg_namespace n ON n.oid = rel.relnamespace
                            WHERE n.nspname = 'ip'
                              AND rel.relname = 'simulator_entities'
                              AND c.contype = 'f'
                        ) THEN
                            ALTER TABLE ip.simulator_entities
                                ADD CONSTRAINT fk_ip_simulator_entities_connection_id
                                FOREIGN KEY (connection_id)
                                REFERENCES ip.connections(id)
                                ON DELETE CASCADE;
                        END IF;
                    END $$;
                    """)
                )
                await session.execute(
                    text(
                        "ALTER TABLE ip.simulator_entities ALTER COLUMN cursor_field DROP DEFAULT;"
                    )
                )
                await session.execute(
                    text("DROP INDEX IF EXISTS ip.idx_ip_simulator_entities_tenant_sandbox;")
                )
                await session.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS idx_ip_simulator_entities_tenant_conn ON ip.simulator_entities (tenant_id, connection_id);"
                    )
                )
                await session.commit()

                await _execute_chunked_mutation(
                    session,
                    """
                    WITH batch AS (
                        SELECT id
                        FROM ip.connections
                        WHERE public_config ? 'streams'
                        LIMIT :batch_size
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE ip.connections AS target
                    SET public_config = target.public_config - 'streams'
                    FROM batch
                    WHERE target.id = batch.id
                    RETURNING target.id;
                    """,
                )

                await session.execute(
                    text("""
                    DO $$
                    BEGIN
                        IF to_regclass('ip.alembic_version') IS NOT NULL
                           AND to_regclass('ip.connections') IS NOT NULL THEN
                            INSERT INTO ip.alembic_version (version_num)
                            SELECT '0001_initial_global_schema'
                            WHERE EXISTS (
                                SELECT 1 FROM ip.alembic_version
                                WHERE version_num = '0001_universal_simulator_schema'
                            )
                            ON CONFLICT (version_num) DO NOTHING;
                        END IF;
                    END $$;
                    """)
                )
                await session.commit()

            # 2. Platform Domain: Identity capabilities & RBAC
            if target in ("all", "platform", "identity"):
                logger.info("ensuring_identity_capabilities_table")
                await session.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS identity.capabilities (
                        code VARCHAR(128) NOT NULL PRIMARY KEY,
                        domain VARCHAR(64) NOT NULL,
                        resource VARCHAR(64) NOT NULL,
                        action VARCHAR(32) NOT NULL,
                        display_name VARCHAR(255) NOT NULL,
                        description VARCHAR(1024) NOT NULL,
                        is_sensitive BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """)
                )
                await session.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_identity_capabilities_domain ON identity.capabilities (domain)"
                    )
                )
                await session.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_capabilities_domain_resource ON identity.capabilities (domain, resource)"
                    )
                )

                await session.execute(
                    text(
                        """
                        ALTER TABLE identity.capabilities
                            ADD COLUMN IF NOT EXISTS requires_mfa BOOLEAN NOT NULL DEFAULT false,
                            ADD COLUMN IF NOT EXISTS machine_allowed BOOLEAN NOT NULL DEFAULT true,
                            ADD COLUMN IF NOT EXISTS tier_scope VARCHAR(32) NOT NULL DEFAULT 'TENANT';
                        """
                    )
                )

                # Seed capabilities (authoritative machine_allowed flags synchronized with initial migration)
                logger.info("seeding_identity_capabilities")
                await session.execute(
                    text("""
                    INSERT INTO identity.capabilities (code, domain, resource, action, display_name, description, is_sensitive, machine_allowed, created_at, updated_at)
                    VALUES
                        ('platform:admin', 'platform', 'platform', 'admin', 'Platform Administration', 'Full administrative control over the entire platform.', TRUE, FALSE, NOW(), NOW()),
                        ('platform:impersonate', 'platform', 'platform', 'impersonate', 'Break-Glass Support Impersonation', 'Audited time-boxed customer support impersonation with mandatory MFA and ticket reference.', TRUE, FALSE, NOW(), NOW()),
                        ('tenant:admin', 'tenant', 'tenant', 'admin', 'Tenant Administration', 'Full administrative control over a specific tenant.', TRUE, FALSE, NOW(), NOW()),
                        ('tenant_settings:read', 'tenant', 'settings', 'read', 'View Tenant Settings', 'View configuration and general settings for the tenant.', FALSE, FALSE, NOW(), NOW()),
                        ('tenant_settings:write', 'tenant', 'settings', 'write', 'Manage Tenant Settings', 'Update configuration and general settings for the tenant.', FALSE, FALSE, NOW(), NOW()),
                        ('users:read', 'identity', 'users', 'read', 'View Users', 'View user accounts and tenant memberships.', FALSE, FALSE, NOW(), NOW()),
                        ('users:write', 'identity', 'users', 'write', 'Manage Users', 'Create, update, or deactivate tenant users.', FALSE, FALSE, NOW(), NOW()),
                        ('roles:read', 'identity', 'roles', 'read', 'View Roles', 'View system and custom roles and their assigned capabilities.', FALSE, FALSE, NOW(), NOW()),
                        ('roles:write', 'identity', 'roles', 'write', 'Manage Roles', 'Create, modify, and assign custom roles.', FALSE, FALSE, NOW(), NOW()),
                        ('api_keys:read', 'identity', 'api_keys', 'read', 'View API Keys', 'Inspect configured API keys and tokens.', FALSE, FALSE, NOW(), NOW()),
                        ('api_keys:write', 'identity', 'api_keys', 'write', 'Manage API Keys', 'Generate or revoke API keys and tokens.', TRUE, FALSE, NOW(), NOW()),
                        ('webhooks:read', 'integration', 'webhooks', 'read', 'View Webhooks', 'View outgoing webhook subscriptions and delivery logs.', FALSE, TRUE, NOW(), NOW()),
                        ('webhooks:write', 'integration', 'webhooks', 'write', 'Manage Webhooks', 'Configure webhook endpoints and subscriptions.', FALSE, TRUE, NOW(), NOW()),
                        ('invoices:read', 'billing', 'invoices', 'read', 'View Invoices', 'View billing invoices and payment receipts.', FALSE, TRUE, NOW(), NOW()),
                        ('invoices:write', 'billing', 'invoices', 'write', 'Manage Invoices', 'Update billing and invoice settings.', FALSE, FALSE, NOW(), NOW()),
                        ('ip:records:canonical:read', 'ip', 'records:canonical', 'read', 'View Canonical Records (L3) & GEM', 'View business-ready normalized data and global entity identity crosswalks.', FALSE, TRUE, NOW(), NOW()),
                        ('ip:records:raw:read', 'ip', 'records:raw', 'read', 'View Raw Wire (L1) & Staging (L2)', 'Inspect raw incoming payload streams and universal staging replicas.', TRUE, TRUE, NOW(), NOW()),
                        ('ip:traces:read', 'ip', 'traces', 'read', 'View Traces & Waterfalls', 'Inspect integration pipeline execution traces, waterfalls, and status logs.', FALSE, TRUE, NOW(), NOW()),
                        ('ip:sync:trigger', 'ip', 'sync', 'execute', 'Trigger Batch Sync', 'Execute on-demand batch synchronization jobs between external apps and canonical models.', FALSE, TRUE, NOW(), NOW()),
                        ('ip:flows:read', 'ip', 'flows', 'read', 'View Integration Flows', 'View integration flow diagrams, stages, and transformations.', FALSE, TRUE, NOW(), NOW()),
                        ('ip:flows:write', 'ip', 'flows', 'write', 'Manage Integration Flows', 'Author, edit, and publish integration flow pipelines.', FALSE, TRUE, NOW(), NOW()),
                        ('ip:flows:execute', 'ip', 'flows', 'execute', 'Execute Integration Flows', 'Manually trigger execution runs of integration flows.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:as2:read', 'edi', 'as2', 'read', 'View EDI AS2 Configuration', 'View local AS2 stations, certificates, endpoint URLs, and bilateral AS2 connections.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:as2:write', 'edi', 'as2', 'write', 'Manage EDI AS2 Configuration', 'Provision AS2 stations, rotate X.509 certificates, and manage bilateral AS2 connections.', TRUE, TRUE, NOW(), NOW()),
                        ('edi:partners:read', 'edi', 'partners', 'read', 'View EDI Trading Partners', 'View EDI trading partner profiles and SFTP transport connections.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:partners:write', 'edi', 'partners', 'write', 'Manage EDI Trading Partners', 'Create, onboard, update, and remove EDI trading partners and SFTP transport connections.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:routes:read', 'edi', 'routes', 'read', 'View EDI Routes', 'View inbound and outbound EDI message routing rules.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:routes:write', 'edi', 'routes', 'write', 'Manage EDI Routes', 'Create, update, and delete inbound and outbound EDI routing rules.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:transactions:read', 'edi', 'transactions', 'read', 'View EDI Transactions', 'Inspect inbound and outbound EDI interchanges, payloads, delivery receipts, and trace timelines.', FALSE, TRUE, NOW(), NOW()),
                        ('edi:transactions:write', 'edi', 'transactions', 'write', 'Send, Replay & Modify EDI Transactions', 'Submit outbound EDI JSON messages and trigger single, bulk, or modify-and-replay interventions on EDI interchanges.', TRUE, TRUE, NOW(), NOW())
                    ON CONFLICT (code) DO UPDATE SET
                        display_name = EXCLUDED.display_name,
                        description = EXCLUDED.description,
                        is_sensitive = EXCLUDED.is_sensitive,
                        machine_allowed = EXCLUDED.machine_allowed,
                        updated_at = NOW();
                    """)
                )

                # Roles with CustomerSupport and Customer, plus updated TenantAdmin and Viewer roles
                logger.info("upserting_identity_roles")
                await session.execute(
                    text("""
                    INSERT INTO identity.roles (id, tenant_id, name, description, capabilities, created_at, updated_at)
                    VALUES
                        ('rol_a62f2225bf70bfac', :platform_tenant_id, 'TenantAdmin', 'Full access to manage a specific tenant.', ARRAY['tenant:admin', 'tenant_settings:read', 'tenant_settings:write', 'users:read', 'users:write', 'roles:read', 'roles:write', 'api_keys:read', 'api_keys:write', 'webhooks:read', 'webhooks:write', 'invoices:read', 'invoices:write', 'edi:as2:read', 'edi:as2:write', 'edi:partners:read', 'edi:partners:write', 'edi:routes:read', 'edi:routes:write', 'edi:transactions:read', 'edi:transactions:write'], NOW(), NOW()),
                        ('rol_1d55e88863640224', :platform_tenant_id, 'Viewer', 'Read-only access to a specific tenant.', ARRAY['tenant_settings:read', 'users:read', 'roles:read', 'api_keys:read', 'webhooks:read', 'invoices:read', 'ip:records:canonical:read', 'ip:traces:read', 'edi:as2:read', 'edi:partners:read', 'edi:routes:read', 'edi:transactions:read'], NOW(), NOW()),
                        ('rol_c58e771032bf4aa1', :platform_tenant_id, 'CustomerSupport', 'Customer Support with diagnostic access including L1, L2, L3 records and Traces.', ARRAY['ip:records:canonical:read', 'ip:records:raw:read', 'ip:traces:read', 'ip:sync:trigger', 'ip:flows:read'], NOW(), NOW()),
                        ('rol_e93f882143cc5bb2', :platform_tenant_id, 'Customer', 'Customer role with restricted view (L3 normalized data, GEM crosswalk, and Traces only).', ARRAY['ip:records:canonical:read', 'ip:traces:read', 'ip:flows:read'], NOW(), NOW())
                    ON CONFLICT (tenant_id, name) DO UPDATE SET
                        description = EXCLUDED.description,
                        capabilities = EXCLUDED.capabilities,
                        updated_at = NOW();
                    """),
                    {"platform_tenant_id": PLATFORM_TENANT_ID},
                )
                await _reconcile_identity_gold_standard_schema(session)
                await _reconcile_ucp_cellular_sharding(session)
                await _reconcile_pubsub_schema(session)
                await _reconcile_config_sync_schema(session)

            if target in ("all", "edi"):
                await _reconcile_edi_global_schema(session)

            await session.commit()
            await _reconcile_target_shards(target, settings)
            if target in ("all", "platform", "identity"):
                logger.info("platform_schema_reconciled")
            logger.info("reconcile_schema_drift_completed_successfully", domain=target)
    finally:
        await provider.close()


def _parse_cli_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile database schema drift for amended single migrations."
    )
    parser.add_argument(
        "--domain",
        default="all",
        type=lambda raw: raw.strip().lower(),
        choices=SUPPORTED_RECONCILE_DOMAINS,
        help="Target bounded context to reconcile (default: all)",
    )
    parser.add_argument(
        "--skip-dotenv",
        action="store_true",
        help="Do not load .env / SOOPA_ENV_FILE from disk; rely strictly on process environment",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = _parse_cli_args(argv)
    asyncio.run(reconcile(domain=args.domain, skip_dotenv=args.skip_dotenv))


if __name__ == "__main__":
    main()
