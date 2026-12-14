"""Process topology isolation smoke tests proving ECS container startup without `.env` or SQS vars."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

from unified_api.registry import discover_api_module_entry_points

pytestmark = pytest.mark.integration


def _boot_and_assert_health(
    *,
    enabled_apps: str,
    port: int,
    tmp_path: Path,
) -> None:
    allowed_keys = {"PATH", "PYTHONPATH", "LANG", "LC_ALL", "PYTEST_CURRENT_TEST"}
    env = {k: v for k, v in os.environ.items() if k in allowed_keys}

    env["SOOPA_ENV_FILE"] = "/dev/null"
    env["ENABLED_APPS"] = enabled_apps
    env["DATABASE_URL"] = "postgresql+asyncpg://postgres:password@localhost/test"
    env["IDENTITY_DEFAULT_USER_PASSWORD"] = "dummy_password"  # noqa: S105 - Dummy password for integration test isolation
    env["PUBLIC_BASE_URL"] = "http://localhost:8000"
    env["CORS_ALLOWED_ORIGINS"] = '["http://localhost:3000"]'
    env["OTEL_ENABLED"] = "false"

    process = subprocess.Popen(  # noqa: S603 - Controlled uvicorn launch in isolated temp workspace
        [sys.executable, "-m", "uvicorn", "unified_api.main:app", "--port", str(port)],
        cwd=str(tmp_path),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    healthy = False
    stderr_out = ""
    try:
        for _ in range(60):
            if process.poll() is not None:
                break
            try:
                resp = requests.get(f"http://localhost:{port}/health", timeout=1)
                if resp.status_code == 200:
                    healthy = True
                    break
            except requests.RequestException:
                time.sleep(0.5)

        if not healthy:
            _, stderr_out = process.communicate() if process.poll() is not None else ("", "")
        assert healthy, (
            f"unified-api failed cleanly under ENABLED_APPS={enabled_apps}: {stderr_out}"
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        if not healthy and not stderr_out:
            _, stderr_out = process.communicate()


_TOPOLOGY_PROFILES: list[tuple[str, int]] = [
    ("platform", 18085),
    *((name, 18086 + idx) for idx, name in enumerate(sorted(discover_api_module_entry_points()))),
]


@pytest.mark.parametrize(("enabled_apps", "port"), _TOPOLOGY_PROFILES)
def test_api_starts_and_serves_health_isolated_without_dotenv_or_sqs_vars(
    enabled_apps: str,
    port: int,
    tmp_path: Path,
) -> None:
    """Proves `unified-api` boots without `.env`, SQS vars, or optional plugins installed."""
    _boot_and_assert_health(enabled_apps=enabled_apps, port=port, tmp_path=tmp_path)
