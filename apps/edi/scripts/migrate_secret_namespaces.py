#!/usr/bin/env python3
"""Idempotently migrate pre-namespace EDI secrets & DB references into ``edi/...``.

Phase 1: Relocate every referenced un-namespaced secret (``as2_key/<id>``,
         ``certificate/<id>``, ``credential/<id>``) to ``[<prefix>/]edi/<category>/<id>``
         with read-back verification before any database write.
Phase 2: Atomically update Control Plane (``global_db``) and Data Plane (``edi`` shards)
         references inside SQLAlchemy transactions.
Phase 3: When ``--prune-legacy`` is specified, remove verified migrated legacy secrets
         (and, for filesystem backend, also migrate any remaining valid un-namespaced
         secret files and remove empty legacy category directories).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeAlias

import structlog
from database.router import DatabaseRouter
from dotenv import load_dotenv
from edi.adapters.outbound.database.models.control_plane import (
    As2Connection as ControlPlaneAs2Connection,
)
from edi.adapters.outbound.database.models.control_plane import (
    LocalAs2Profile as ControlPlaneLocalAs2Profile,
)
from edi.adapters.outbound.database.models.control_plane import (
    SftpConnection as ControlPlaneSftpConnection,
)
from edi.adapters.outbound.database.models.data_plane import (
    As2Connection as DataPlaneAs2Connection,
)
from edi.adapters.outbound.database.models.data_plane import (
    LocalAs2Profile as DataPlaneLocalAs2Profile,
)
from edi.adapters.outbound.database.models.data_plane import (
    SftpConnection as DataPlaneSftpConnection,
)
from edi.adapters.outbound.database.models.data_plane import (
    Webhook as DataPlaneWebhook,
)
from edi.config.constants import SecretCategory
from edi.domain.enums import EDI_CONFIG_APP_ID
from secret_store import (
    PlatformSecretStoreSettings,
    RelocatableSecretStorePort,
    SecretRefRelocation,
    SecretStoreBackend,
    SecretStorePort,
    compose_secret_prefix,
    copy_secret_to_namespaced_ref,
    open_relocation_stores,
    plan_namespaced_ref,
)
from secret_store.adapters.vault_secret_store import VaultSecretStoreAdapter
from seedwork.infra.config import load_settings_safely
from seedwork.infra.config_models import PlatformAwsSettings, PlatformDatabaseSettings
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

logger = structlog.get_logger(__name__)

EDI_SECRET_CATEGORIES: frozenset[str] = frozenset(c.value for c in SecretCategory)

VaultRefAttr: TypeAlias = InstrumentedAttribute[str] | InstrumentedAttribute[str | None]
SecretTableModel: TypeAlias = (
    type[ControlPlaneLocalAs2Profile]
    | type[ControlPlaneAs2Connection]
    | type[ControlPlaneSftpConnection]
    | type[DataPlaneLocalAs2Profile]
    | type[DataPlaneAs2Connection]
    | type[DataPlaneSftpConnection]
    | type[DataPlaneWebhook]
)


@dataclass(frozen=True)
class _SecretColumnSpec:
    table_label: str
    model: SecretTableModel
    id_col: InstrumentedAttribute[str]
    ref_col: VaultRefAttr
    column_name: str


@dataclass(frozen=True)
class PendingDbUpdate:
    """Single non-empty column value planned for namespace update."""

    spec: _SecretColumnSpec
    row_id: str
    relocation: SecretRefRelocation


@dataclass(frozen=True)
class _MigrationPlan:
    cp_updates: list[PendingDbUpdate]
    dp_updates_by_shard: dict[tuple[str, str], list[PendingDbUpdate]]
    relocations_by_source: dict[str, SecretRefRelocation]


@dataclass(frozen=True)
class RelocationReport:
    """Summary metrics returned by a namespace relocation run."""

    secrets_copied: int
    control_plane_rows_updated: int
    data_plane_rows_updated: int
    legacy_pruned: int
    unreferenced_files_relocated: int


_CONTROL_PLANE_SPECS: tuple[_SecretColumnSpec, ...] = (
    _SecretColumnSpec(
        "edi.local_as2_profiles",
        ControlPlaneLocalAs2Profile,
        ControlPlaneLocalAs2Profile.id,
        ControlPlaneLocalAs2Profile.private_key_vault_ref,
        "private_key_vault_ref",
    ),
    _SecretColumnSpec(
        "edi.local_as2_profiles",
        ControlPlaneLocalAs2Profile,
        ControlPlaneLocalAs2Profile.id,
        ControlPlaneLocalAs2Profile.prev_private_key_vault_ref,
        "prev_private_key_vault_ref",
    ),
    _SecretColumnSpec(
        "edi.as2_connections",
        ControlPlaneAs2Connection,
        ControlPlaneAs2Connection.id,
        ControlPlaneAs2Connection.outbound_auth_vault_ref,
        "outbound_auth_vault_ref",
    ),
    _SecretColumnSpec(
        "edi.sftp_connections",
        ControlPlaneSftpConnection,
        ControlPlaneSftpConnection.id,
        ControlPlaneSftpConnection.credentials_vault_ref,
        "credentials_vault_ref",
    ),
)

_DATA_PLANE_SPECS: tuple[_SecretColumnSpec, ...] = (
    _SecretColumnSpec(
        "local_as2_profiles",
        DataPlaneLocalAs2Profile,
        DataPlaneLocalAs2Profile.id,
        DataPlaneLocalAs2Profile.private_key_vault_ref,
        "private_key_vault_ref",
    ),
    _SecretColumnSpec(
        "local_as2_profiles",
        DataPlaneLocalAs2Profile,
        DataPlaneLocalAs2Profile.id,
        DataPlaneLocalAs2Profile.prev_private_key_vault_ref,
        "prev_private_key_vault_ref",
    ),
    _SecretColumnSpec(
        "as2_connections",
        DataPlaneAs2Connection,
        DataPlaneAs2Connection.id,
        DataPlaneAs2Connection.outbound_auth_vault_ref,
        "outbound_auth_vault_ref",
    ),
    _SecretColumnSpec(
        "sftp_connections",
        DataPlaneSftpConnection,
        DataPlaneSftpConnection.id,
        DataPlaneSftpConnection.credentials_vault_ref,
        "credentials_vault_ref",
    ),
    _SecretColumnSpec(
        "webhooks",
        DataPlaneWebhook,
        DataPlaneWebhook.id,
        DataPlaneWebhook.auth_header_vault_ref,
        "auth_header_vault_ref",
    ),
)


async def _collect_updates(
    session: AsyncSession,
    *,
    specs: Sequence[_SecretColumnSpec],
    env_prefix: str,
) -> list[PendingDbUpdate]:
    updates: list[PendingDbUpdate] = []
    for spec in specs:
        stmt = select(spec.id_col, spec.ref_col).where(spec.ref_col.is_not(None))
        rows = (await session.execute(stmt)).all()
        for row_id, raw_ref in rows:
            if not isinstance(raw_ref, str) or not raw_ref.strip():
                continue
            reloc = plan_namespaced_ref(
                raw_ref,
                allowed_categories=EDI_SECRET_CATEGORIES,
                target_namespace=EDI_CONFIG_APP_ID,
                env_prefix=env_prefix,
            )
            if reloc is not None:
                updates.append(
                    PendingDbUpdate(
                        spec=spec,
                        row_id=str(row_id),
                        relocation=reloc,
                    )
                )
    return updates


async def _apply_updates(
    session: AsyncSession,
    updates: Sequence[PendingDbUpdate],
) -> int:
    now = datetime.now(UTC)
    count = 0
    for item in updates:
        stmt = (
            update(item.spec.model)
            .where(item.spec.id_col == item.row_id)
            .values({item.spec.column_name: item.relocation.target_ref, "updated_at": now})
        )
        await session.execute(stmt)
        count += 1
    return count


def _collect_legacy_filesystem_relocations(
    *,
    mount_path: Path,
    env_prefix: str,
) -> list[SecretRefRelocation]:
    """Find un-namespaced ``[<env_prefix>/]<category>/<secret_id>`` files under ``mount_path``."""
    base_dir = mount_path / compose_secret_prefix(env_prefix) if env_prefix else mount_path
    if not base_dir.is_dir():
        return []

    found: list[SecretRefRelocation] = []
    for category in sorted(EDI_SECRET_CATEGORIES):
        cat_dir = base_dir / category
        if not cat_dir.is_dir() or cat_dir.is_symlink():
            continue
        for entry in sorted(cat_dir.iterdir()):
            if entry.is_symlink() or not entry.is_file() or entry.name.startswith("."):
                continue
            rel = entry.relative_to(mount_path).as_posix()
            reloc = plan_namespaced_ref(
                rel,
                allowed_categories=EDI_SECRET_CATEGORIES,
                target_namespace=EDI_CONFIG_APP_ID,
                env_prefix=env_prefix,
            )
            if reloc is not None:
                found.append(reloc)
    return found


def _prune_empty_legacy_category_dirs(*, mount_path: Path, env_prefix: str) -> None:
    base_dir = mount_path / compose_secret_prefix(env_prefix) if env_prefix else mount_path
    if not base_dir.is_dir():
        return
    for category in EDI_SECRET_CATEGORIES:
        cat_dir = base_dir / category
        if cat_dir.is_dir() and not cat_dir.is_symlink():
            with contextlib.suppress(OSError):
                if not any(cat_dir.iterdir()):
                    cat_dir.rmdir()


async def _plan_all_updates(
    *,
    db_router: DatabaseRouter,
    env_prefix: str,
) -> _MigrationPlan:
    async with db_router.global_session_scope() as cp_session:
        cp_updates = await _collect_updates(
            cp_session,
            specs=_CONTROL_PLANE_SPECS,
            env_prefix=env_prefix,
        )

    shards = await db_router.get_all_shards(app_slug=EDI_CONFIG_APP_ID)
    dp_updates_by_shard: dict[tuple[str, str], list[PendingDbUpdate]] = {}
    for shard_key, shard_url in shards:
        async for dp_session in db_router.get_shard_session(shard_key, shard_url):
            shard_updates = await _collect_updates(
                dp_session,
                specs=_DATA_PLANE_SPECS,
                env_prefix=env_prefix,
            )
            if shard_updates:
                dp_updates_by_shard[(shard_key, shard_url)] = shard_updates

    relocations_by_source: dict[str, SecretRefRelocation] = {}
    for item in cp_updates:
        relocations_by_source[item.relocation.source_ref] = item.relocation
    for shard_items in dp_updates_by_shard.values():
        for item in shard_items:
            relocations_by_source[item.relocation.source_ref] = item.relocation

    return _MigrationPlan(
        cp_updates=cp_updates,
        dp_updates_by_shard=dp_updates_by_shard,
        relocations_by_source=relocations_by_source,
    )


async def _prune_legacy_secrets(
    *,
    secrets_settings: PlatformSecretStoreSettings,
    source_store: SecretStorePort,
    target_store: RelocatableSecretStorePort,
    relocations: Sequence[SecretRefRelocation],
) -> tuple[int, int]:
    legacy_pruned = 0
    for reloc in relocations:
        await source_store.delete_secret(reloc.source_ref)
        legacy_pruned += 1

    unreferenced_relocated = 0
    if secrets_settings.backend == SecretStoreBackend.FILE:
        mount_path = Path(secrets_settings.mount_path).resolve()
        leftovers = _collect_legacy_filesystem_relocations(
            mount_path=mount_path,
            env_prefix=secrets_settings.prefix,
        )
        for reloc in leftovers:
            await copy_secret_to_namespaced_ref(
                source_store=source_store,
                target_store=target_store,
                relocation=reloc,
            )
            await source_store.delete_secret(reloc.source_ref)
            unreferenced_relocated += 1
        _prune_empty_legacy_category_dirs(
            mount_path=mount_path,
            env_prefix=secrets_settings.prefix,
        )
    return legacy_pruned, unreferenced_relocated


async def _execute_migration_plan(
    *,
    plan: _MigrationPlan,
    db_router: DatabaseRouter,
    secrets_settings: PlatformSecretStoreSettings,
    source_store: SecretStorePort,
    target_store: RelocatableSecretStorePort,
    prune_legacy: bool,
) -> RelocationReport:
    # Phase 1: Copy & readback-verify all referenced secrets before touching any DB row.
    secrets_copied = 0
    for reloc in plan.relocations_by_source.values():
        if await copy_secret_to_namespaced_ref(
            source_store=source_store,
            target_store=target_store,
            relocation=reloc,
        ):
            secrets_copied += 1

    # Phase 2: Commit Control Plane + Data Plane DB updates atomically.
    cp_updated = 0
    if plan.cp_updates:
        async with db_router.global_session_scope() as cp_session:
            cp_updated = await _apply_updates(cp_session, plan.cp_updates)
            await cp_session.commit()

    dp_updated = 0
    for (shard_key, shard_url), shard_updates in plan.dp_updates_by_shard.items():
        async for dp_session in db_router.get_shard_session(shard_key, shard_url):
            dp_updated += await _apply_updates(dp_session, shard_updates)
            await dp_session.commit()

    # Phase 3: Prune migrated legacy secrets safely after DB commit.
    legacy_pruned = 0
    unreferenced_relocated = 0
    if prune_legacy:
        legacy_pruned, unreferenced_relocated = await _prune_legacy_secrets(
            secrets_settings=secrets_settings,
            source_store=source_store,
            target_store=target_store,
            relocations=tuple(plan.relocations_by_source.values()),
        )

    return RelocationReport(
        secrets_copied=secrets_copied,
        control_plane_rows_updated=cp_updated,
        data_plane_rows_updated=dp_updated,
        legacy_pruned=legacy_pruned,
        unreferenced_files_relocated=unreferenced_relocated,
    )


async def migrate_edi_secret_namespaces(
    *,
    dry_run: bool = False,
    prune_legacy: bool = False,
) -> RelocationReport:
    """Relocate all EDI secret references from un-namespaced paths into ``edi/...``."""
    db_settings = load_settings_safely(PlatformDatabaseSettings)
    secrets_settings = load_settings_safely(PlatformSecretStoreSettings)
    aws_settings = load_settings_safely(PlatformAwsSettings)

    source_store, target_store = open_relocation_stores(
        secrets_settings,
        target_namespace=EDI_CONFIG_APP_ID,
        aws_settings=aws_settings,
    )

    db_router = DatabaseRouter(
        global_db_url=db_settings.global_url,
        shard_overrides=db_settings.shard_overrides,
    )

    try:
        plan = await _plan_all_updates(
            db_router=db_router,
            env_prefix=secrets_settings.prefix,
        )
        logger.info(
            "secret_namespace_migration_plan",
            dry_run=dry_run,
            prune_legacy=prune_legacy,
            unique_db_secrets=len(plan.relocations_by_source),
            control_plane_updates=len(plan.cp_updates),
            data_plane_shards=len(plan.dp_updates_by_shard),
        )
        if dry_run:
            return RelocationReport(
                secrets_copied=len(plan.relocations_by_source),
                control_plane_rows_updated=len(plan.cp_updates),
                data_plane_rows_updated=sum(len(v) for v in plan.dp_updates_by_shard.values()),
                legacy_pruned=0,
                unreferenced_files_relocated=0,
            )

        report = await _execute_migration_plan(
            plan=plan,
            db_router=db_router,
            secrets_settings=secrets_settings,
            source_store=source_store,
            target_store=target_store,
            prune_legacy=prune_legacy,
        )
        logger.info("secret_namespace_migration_completed", **report.__dict__)
        return report
    finally:
        await db_router.close_all()
        if isinstance(source_store, VaultSecretStoreAdapter):
            await source_store.aclose()
        if isinstance(target_store, VaultSecretStoreAdapter):
            await target_store.aclose()


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Relocate pre-namespace EDI secrets and DB references into edi/<category>/<id>."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report pending migrations without modifying secrets or databases.",
    )
    parser.add_argument(
        "--prune-legacy",
        action="store_true",
        help="Delete old un-namespaced secrets after verified copy and DB commit.",
    )
    args = parser.parse_args(argv)
    asyncio.run(
        migrate_edi_secret_namespaces(
            dry_run=args.dry_run,
            prune_legacy=args.prune_legacy,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
