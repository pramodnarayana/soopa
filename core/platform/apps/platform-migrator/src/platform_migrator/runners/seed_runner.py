"""
Domain Data Seeding Runner (Isolated Bootstrap Tasks)
"""

import os
import runpy
from collections.abc import Callable, MutableMapping
from pathlib import Path

import structlog
from dotenv import dotenv_values
from seedwork.infra.config import ENV_FILE_SELECTOR_VAR, load_repo_env

logger = structlog.get_logger(__name__)


def sync_seed_environment(
    *,
    repo_root: Path,
    target_environ: MutableMapping[str, str] | None = None,
) -> None:
    """Synchronize the process environment with the active `.env` file on disk.

    In local interactive bootstrap chains (e.g. `pnpm bootstrap:edi`, where
    `infra:bootstrap-identity` rewrites `.env` before `db:seed:platform` runs),
    overwrite stale inherited shell variables with the freshly written `.env`
    values so `IDENTITY_PLATFORM_ADMIN_ID` and related keys never drift.
    When `SOOPA_ENV_FILE` is explicitly set (hermetic runners), preserve
    explicit process overrides (such as rewritten `*_test` database URLs).
    """
    env = os.environ if target_environ is None else target_environ
    selector = env.get(ENV_FILE_SELECTOR_VAR, "").strip()
    if selector:
        candidate = Path(selector)
        env_path = candidate if candidate.is_absolute() else repo_root / candidate
        fresh_env = (
            {k: v for k, v in dotenv_values(env_path).items() if v is not None}
            if env_path.is_file()
            else {}
        )
    else:
        fresh_env = load_repo_env(repo_root=repo_root)

    preserve_existing = bool(selector)
    for key, value in fresh_env.items():
        if preserve_existing:
            env.setdefault(key, value)
        else:
            env[key] = value


def find_repo_root() -> Path:
    """Find the root of the monorepo."""
    cwd = Path.cwd()
    if (cwd / "core").exists() and (cwd / "apps").exists():
        return cwd.resolve()

    current = Path(__file__).resolve()
    for parent in [current, *list(current.parents)]:
        if (parent / "core").exists() and (parent / "apps").exists():
            return parent.resolve()

    app_root = Path("/app")
    if (app_root / "core").exists():
        return app_root.resolve()

    raise FileNotFoundError("Could not locate monorepo root directory")


def execute_seed_script(script_relative_path: str) -> None:
    """Run an isolated seeding script using runpy."""
    repo_root = find_repo_root()
    target_path = repo_root / script_relative_path

    if not target_path.exists():
        raise FileNotFoundError(f"Seed script not found at path: {target_path}")

    # Synchronize process environment with the active .env file on disk
    # to eliminate stale environment variable inheritance in chained bootstrap commands.
    sync_seed_environment(repo_root=repo_root)

    logger.info("seed_script_started", script=script_relative_path)
    runpy.run_path(str(target_path), run_name="__main__")
    logger.info("seed_script_completed", script=script_relative_path)


def run_domain_seeds(
    domain: str,
    script_executor: Callable[[str], None] = execute_seed_script,
) -> None:
    """Execute data seeding for a specific domain or all domains."""
    domain = domain.lower()
    logger.info("domain_seeding_started", domain=domain)

    if domain in ("ucp", "platform", "all"):
        script_executor("core/ucp/packages/ucp/scripts/seed.py")
        script_executor("core/ucp/apps/ucp-jobs-worker/scripts/seed_jobs.py")

    if domain in ("identity", "platform", "all"):
        script_executor("core/platform/apps/identity-jobs-worker/scripts/seed_jobs.py")

    if domain in ("notification", "platform", "all"):
        script_executor("core/platform/apps/notification-jobs-worker/scripts/seed_jobs.py")

    if domain in ("scheduler", "pubsub", "platform", "all"):
        script_executor("core/platform/apps/scheduler-worker/scripts/seed_jobs.py")

    if domain in ("edi", "all"):
        script_executor("apps/edi/scripts/seed.py")
        script_executor("apps/edi/scripts/seed_jobs.py")
        script_executor("apps/edi/apps/edi-as2-server/scripts/seed.py")

    if domain in ("ip", "all"):
        script_executor("apps/ip/scripts/seed.py")
        script_executor("apps/ip/scripts/seed_jobs.py")

    logger.info("domain_seeding_completed", domain=domain)
