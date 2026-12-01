#!/usr/bin/env python3
"""Local database and file-store reset helper (IdP reset is handled by infra/local/identity/bootstrap.py)."""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

import asyncpg
import structlog
from dotenv import load_dotenv
from secret_store import PlatformSecretStoreSettings, SecretStoreBackend
from seedwork.infra.config import load_settings_safely
from seedwork.infra.repo_root import find_repo_root

load_dotenv()

logger = structlog.get_logger(__name__)
LOCAL_STATE_DIR_NAME = ".local"


def _clear_local_state_directory(target_dir: Path, *, local_state_root: Path, label: str) -> bool:
    """Safely remove contents of a local secrets/storage mount confined inside ``.local/``."""
    resolved_target = target_dir.resolve()
    resolved_root = local_state_root.resolve()
    if not resolved_target.is_relative_to(resolved_root) or resolved_target == resolved_root:
        logger.error(
            "skipping_unsafe_local_state_cleanup",
            label=label,
            target_dir=str(resolved_target),
            expected_root=str(resolved_root),
        )
        return False

    if not resolved_target.exists():
        return False

    for child in resolved_target.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    logger.info("local_state_directory_cleared", label=label, target_dir=str(resolved_target))
    return True


def reset_local_file_stores(*, repo_root: Path | None = None) -> None:
    """Clear local ``.local/secrets`` and ``.local/storage`` contents when running local file backends."""
    resolved_repo_root = (repo_root or find_repo_root(Path(__file__).resolve())).resolve()
    local_state_root = resolved_repo_root / LOCAL_STATE_DIR_NAME

    secret_settings = load_settings_safely(PlatformSecretStoreSettings)
    if secret_settings.backend == SecretStoreBackend.FILE:
        _clear_local_state_directory(
            Path(secret_settings.mount_path),
            local_state_root=local_state_root,
            label="secrets",
        )

    storage_backend = os.getenv("STORAGE_BACKEND", "aws").strip().lower()
    storage_file_path = os.getenv("STORAGE_FILE_PATH", "").strip()
    if storage_backend == "file" and storage_file_path:
        raw_path = Path(storage_file_path)
        resolved_storage = raw_path if raw_path.is_absolute() else resolved_repo_root / raw_path
        _clear_local_state_directory(
            resolved_storage,
            local_state_root=local_state_root,
            label="storage",
        )


async def drop_public_schema(dsn: str, db_name: str) -> None:
    logger.info("dropping_public_schema", db_name=db_name)
    try:
        conn = await asyncpg.connect(dsn)
        try:
            slots = await conn.fetch("SELECT slot_name FROM pg_replication_slots")
            for slot in slots:
                slot_name = slot["slot_name"]
                logger.info("dropping_replication_slot", slot_name=slot_name)
                await conn.execute("SELECT pg_drop_replication_slot($1);", slot_name)
        except asyncpg.Error as exc:
            logger.error("replication_slot_drop_failed", error=str(exc))

        await conn.execute("DROP SCHEMA IF EXISTS public CASCADE;")
        await conn.execute("CREATE SCHEMA public;")
        await conn.execute("GRANT ALL ON SCHEMA public TO public;")
        await conn.close()
        logger.info("public_schema_reset", db_name=db_name)
    except (asyncpg.Error, OSError) as exc:
        logger.exception("database_reset_failed", db_name=db_name, error=str(exc))
        sys.exit(1)


async def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Reset local PostgreSQL schemas and local .local/{secrets,storage} state."
    )
    parser.add_argument(
        "--keep-files",
        action="store_true",
        help="Preserve .local/secrets and .local/storage directories during DB reset.",
    )
    args = parser.parse_args(argv)

    logger.info("infra_reset_started", keep_files=args.keep_files)

    global_url = os.getenv("DATABASE_URL")
    if not global_url:
        logger.error("database_url_missing")
        sys.exit(1)

    edi_dsn = os.getenv(
        "EDI_DATABASE_URL", "postgresql://edi:edi_password@localhost:5433/edi_shard"
    )

    await drop_public_schema(global_url, "Global DB")
    await drop_public_schema(edi_dsn, "EDI Shard 1")
    if not args.keep_files:
        reset_local_file_stores()

    logger.info("infra_reset_complete")


if __name__ == "__main__":
    asyncio.run(main())
