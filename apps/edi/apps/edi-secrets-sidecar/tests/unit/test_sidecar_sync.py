"""Unit tests for edi-secrets-sidecar pre-fetch filtering and prefix enforcement."""

from __future__ import annotations

import importlib.util
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType

import pytest
from secret_store import PlatformSecretStoreSettings, SecretStoreBackend

_SIDECAR_PATH = Path(__file__).resolve().parents[2] / "main.py"


def _load_sidecar_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("edi_secrets_sidecar_main", _SIDECAR_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakePaginator:
    def __init__(self, secret_names: list[str]) -> None:
        self._secret_names = secret_names
        self.received_filters: list[object] = []

    def paginate(self, **kwargs: object) -> Iterable[dict[str, object]]:
        self.received_filters.append(kwargs.get("Filters"))
        return [{"SecretList": [{"Name": name} for name in self._secret_names]}]


class _FakeSecretsClient:
    def __init__(self, secrets: dict[str, str]) -> None:
        self._secrets = secrets
        self.paginator = _FakePaginator(list(secrets.keys()))
        self.fetched_ids: list[str] = []

    def get_paginator(self, operation_name: str) -> _FakePaginator:
        assert operation_name == "list_secrets"
        return self.paginator

    def get_secret_value(
        self,
        *,
        SecretId: str,
        VersionId: str | None = None,
        VersionStage: str | None = None,
    ) -> dict[str, str]:
        del VersionId, VersionStage
        self.fetched_ids.append(SecretId)
        return {"SecretString": self._secrets[SecretId]}


def test_sidecar_skips_infra_credentials_before_fetching_secret_value(
    tmp_path: Path,
) -> None:
    sidecar = _load_sidecar_module()
    fake_client = _FakeSecretsClient(
        {
            "edi/staging-global-db-credentials-abc": "RDS_MASTER_PASSWORD",
            "edi/staging-edi-shard-db-credentials-xyz": "SHARD_PASSWORD",
            "edi/as2_key/sys_id_valid1": "VALID_AS2_KEY_PEM",
            "edi/credential/sys_id_valid2": "VALID_SFTP_CRED",
        }
    )

    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.AWS,
        mount_path=str(tmp_path / "mnt"),
        prefix="",
    )
    sidecar.sync_secrets(settings, client=fake_client)

    assert fake_client.fetched_ids == [
        "edi/as2_key/sys_id_valid1",
        "edi/credential/sys_id_valid2",
    ]
    assert (
        tmp_path / "mnt" / "edi" / "as2_key" / "sys_id_valid1"
    ).read_text() == "VALID_AS2_KEY_PEM"
    assert (
        tmp_path / "mnt" / "edi" / "credential" / "sys_id_valid2"
    ).read_text() == "VALID_SFTP_CRED"
    assert not (tmp_path / "mnt" / "edi" / "staging-global-db-credentials-abc").exists()


def test_sidecar_skips_overly_nested_paths_before_fetching_secret_value(
    tmp_path: Path,
) -> None:
    sidecar = _load_sidecar_module()
    fake_client = _FakeSecretsClient(
        {
            "edi/unexpected/nested/as2_key/sys_id_nested": "NESTED_SECRET",
            "edi/as2_key/sys_id_valid1": "VALID_AS2_KEY_PEM",
        }
    )

    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.AWS,
        mount_path=str(tmp_path / "mnt"),
        prefix="",
    )
    sidecar.sync_secrets(settings, client=fake_client)

    assert fake_client.fetched_ids == ["edi/as2_key/sys_id_valid1"]
    assert not (tmp_path / "mnt" / "edi" / "unexpected").exists()


def test_sidecar_composes_deployment_prefix_with_edi_namespace(
    tmp_path: Path,
) -> None:
    sidecar = _load_sidecar_module()
    fake_client = _FakeSecretsClient(
        {
            "staging/edi/as2_key/sys_id_stage1": "STAGING_KEY_PEM",
            "edi/as2_key/sys_id_wrong_env": "WRONG_ENV_PEM",
        }
    )

    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.AWS,
        mount_path=str(tmp_path / "mnt"),
        prefix="staging",
    )
    sidecar.sync_secrets(settings, client=fake_client)

    assert fake_client.paginator.received_filters == [[{"Key": "name", "Values": ["staging/edi/"]}]]
    assert fake_client.fetched_ids == ["staging/edi/as2_key/sys_id_stage1"]
    assert (
        tmp_path / "mnt" / "staging" / "edi" / "as2_key" / "sys_id_stage1"
    ).read_text() == "STAGING_KEY_PEM"


def test_sidecar_rejects_malformed_secret_names_before_fetch(
    tmp_path: Path,
) -> None:
    sidecar = _load_sidecar_module()
    fake_client = _FakeSecretsClient(
        {
            "edi//as2_key/sys_id_double_slash": "BAD_DOUBLE_SLASH",
            "edi/as2_key/%2e%2e": "BAD_URL_ENCODED",
            "edi/as2_key/sys_id_valid": "GOOD_KEY",
        }
    )

    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.AWS,
        mount_path=str(tmp_path / "mnt"),
        prefix="",
    )
    sidecar.sync_secrets(settings, client=fake_client)

    assert fake_client.fetched_ids == ["edi/as2_key/sys_id_valid"]


def test_sidecar_rejects_traversal_in_filter_prefix(tmp_path: Path) -> None:
    sidecar = _load_sidecar_module()
    fake_client = _FakeSecretsClient({})

    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.AWS,
        mount_path=str(tmp_path / "mnt"),
        filter_prefix="../platform/",
    )

    with pytest.raises(ValueError, match="Invalid secret prefix"):
        sidecar.sync_secrets(settings, client=fake_client)
