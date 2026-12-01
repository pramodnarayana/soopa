"""Unit tests for centralized PlatformSecretStoreSettings, fail-fast invariants, and directory security."""

from __future__ import annotations

import stat
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError
from secret_store.adapters.file_system_secret_store import FileSystemSecretStoreAdapter
from secret_store.adapters.mounted_path_resolver import MountedSecretPathResolver
from secret_store.adapters.vault_secret_store import VaultSecretStoreAdapter
from secret_store.config import PlatformSecretStoreSettings
from secret_store.domain.enums import SecretStoreBackend
from secret_store.ports.secret_store_port import (
    compose_secret_prefix,
    normalize_prefixed_category_ref,
)
from secret_store.provider import SecretStoreProvider
from secret_store.testing.fakes.in_memory_vault import InMemoryVaultAdapter
from seedwork.infra import config as seedwork_config
from seedwork.infra.config_models import PlatformAwsSettings
from seedwork.infra.repo_root import find_repo_root


def test_secret_store_backend_requires_sync_sidecar_policy() -> None:
    assert SecretStoreBackend.AWS.requires_sync_sidecar is True
    assert SecretStoreBackend.GCP.requires_sync_sidecar is True
    assert SecretStoreBackend.AZURE.requires_sync_sidecar is True
    assert SecretStoreBackend.FILE.requires_sync_sidecar is False
    assert SecretStoreBackend.KUBERNETES.requires_sync_sidecar is False
    assert SecretStoreBackend.VAULT.requires_sync_sidecar is False


def test_relative_mount_path_anchors_deterministically_to_repo_root() -> None:
    expected = str((find_repo_root(Path(__file__).resolve()) / ".local/secrets").resolve())
    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.FILE,
        mount_path=".local/secrets",
    )
    assert settings.mount_path == expected


def test_relative_mount_path_fails_fast_outside_monorepo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_repo_root(_start: Path) -> Path:
        raise RuntimeError("no git root in container")

    monkeypatch.setattr(seedwork_config, "find_repo_root", _no_repo_root)

    with pytest.raises(ValidationError, match="must be an absolute path"):
        PlatformSecretStoreSettings(
            backend=SecretStoreBackend.FILE,
            mount_path=".local/secrets",
        )


def test_vault_backend_requires_vault_url() -> None:
    with pytest.raises(ValidationError, match="VAULT_ADDR"):
        PlatformSecretStoreSettings(
            backend=SecretStoreBackend.VAULT,
            mount_path="/mnt/secrets",
            vault_url=None,
        )


def test_aws_backend_rejects_dummy_local_credentials_without_endpoint() -> None:
    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.AWS,
        mount_path="/mnt/secrets",
    )
    dummy_aws = PlatformAwsSettings(
        endpoint_url=None,
        access_key_id="test",
        secret_access_key="test",
    )

    with pytest.raises(ValueError, match="dummy local AWS_ACCESS_KEY_ID='test'"):
        SecretStoreProvider.from_settings(settings, aws_settings=dummy_aws)


def test_from_settings_resolves_file_backend(tmp_path: Path) -> None:
    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.FILE,
        mount_path=str(tmp_path / "vault"),
        prefix="edi",
    )
    store = SecretStoreProvider.from_settings(settings)
    assert isinstance(store, FileSystemSecretStoreAdapter)


async def test_file_system_secret_store_enforces_owner_only_permissions(
    tmp_path: Path,
) -> None:
    mount_dir = tmp_path / "secure-secrets"
    store = SecretStoreProvider.from_settings(
        PlatformSecretStoreSettings(
            backend=SecretStoreBackend.FILE,
            mount_path=str(mount_dir),
        )
    )

    ref = await store.store_private_key(b"-----BEGIN PRIVATE KEY-----\ntest\n", category="as2_key")
    key_file = mount_dir / ref

    assert stat.S_IMODE(mount_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(key_file.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    ("prefix", "namespace", "expected"),
    [
        ("", "", ""),
        ("", "edi", "edi"),
        ("staging", "", "staging"),
        ("staging", "edi", "staging/edi"),
        ("/staging/", "/edi/", "staging/edi"),
    ],
)
def test_compose_secret_prefix_composes_segments(
    prefix: str,
    namespace: str,
    expected: str,
) -> None:
    assert compose_secret_prefix(prefix, namespace) == expected


@pytest.mark.parametrize(
    ("prefix", "namespace", "expected"),
    [
        ("edi", "edi", "edi"),
        ("staging/edi", "edi", "staging/edi"),
    ],
)
def test_compose_secret_prefix_deduplicates_trailing_namespace(
    prefix: str,
    namespace: str,
    expected: str,
) -> None:
    assert compose_secret_prefix(prefix, namespace) == expected


@pytest.mark.parametrize(
    "bad_value",
    ["../platform", "edi/../platform", "edi/\x00bad", "edi\\..\\platform", "edi / bad"],
)
def test_compose_secret_prefix_rejects_unsafe_segments(bad_value: str) -> None:
    with pytest.raises(ValueError, match="Invalid secret prefix"):
        compose_secret_prefix(bad_value, "edi")
    with pytest.raises(ValueError, match="Invalid secret prefix"):
        compose_secret_prefix("staging", bad_value)


async def test_from_settings_scopes_multi_app_stores_independently(tmp_path: Path) -> None:
    settings = PlatformSecretStoreSettings(
        backend=SecretStoreBackend.FILE,
        mount_path=str(tmp_path / "vault"),
        prefix="staging",
    )
    edi_store = SecretStoreProvider.from_settings(settings, namespace="edi")
    ip_store = SecretStoreProvider.from_settings(settings, namespace="ip")

    edi_ref = await edi_store.store_private_key(b"edi-key", category="as2_key")
    ip_ref = await ip_store.store_private_key(b"ip-key", category="connector_key")

    assert edi_ref.startswith("staging/edi/as2_key/")
    assert ip_ref.startswith("staging/ip/connector_key/")
    assert edi_store.normalize_category_ref(edi_ref, "as2_key") == edi_ref
    assert edi_store.normalize_category_ref(ip_ref, "connector_key") is None
    assert ip_store.normalize_category_ref(edi_ref, "as2_key") is None

    # Direct read/delete across app namespaces must fail closed even without normalize_category_ref
    with pytest.raises(ValueError, match="outside configured namespace"):
        await edi_store.retrieve_secret(ip_ref)
    with pytest.raises(ValueError, match="outside configured namespace"):
        await edi_store.delete_secret(ip_ref)


async def test_aws_backend_from_settings_enforces_app_namespace_boundary() -> None:
    created_names: list[str] = []
    fetched_ids: list[str] = []
    deleted_ids: list[str] = []

    class FakeSecretsClient:
        def create_secret(
            self, *, Name: str, SecretString: str, Description: str = ""
        ) -> dict[str, object]:
            del SecretString, Description
            created_names.append(Name)
            return {"Name": Name}

        def get_secret_value(self, *, SecretId: str) -> dict[str, object]:
            fetched_ids.append(SecretId)
            return {"SecretString": f"value-for-{SecretId}"}

        def delete_secret(
            self, *, SecretId: str, RecoveryWindowInDays: int = 7
        ) -> dict[str, object]:
            del RecoveryWindowInDays
            deleted_ids.append(SecretId)
            return {}

    store = SecretStoreProvider.from_settings(
        PlatformSecretStoreSettings(
            backend=SecretStoreBackend.AWS,
            mount_path="/mnt/secrets",
            prefix="",
        ),
        namespace="edi",
        client=FakeSecretsClient(),
    )

    ref = await store.store_private_key(b"-----BEGIN PRIVATE KEY-----\npem\n", category="as2_key")

    assert ref.startswith("edi/as2_key/")
    assert created_names == [ref]
    assert store.normalize_category_ref(ref, "as2_key") == ref
    assert store.normalize_category_ref("platform/casdoor-admin-password", "as2_key") is None

    # Strips vault:// consistently with File/Vault adapters
    assert await store.get_secret(f"vault://{ref}") == f"value-for-{ref}"
    assert fetched_ids == [ref]

    # Out-of-namespace read/delete fails closed before touching AWS Secrets Manager
    with pytest.raises(ValueError, match="outside configured namespace"):
        await store.retrieve_secret("platform/casdoor-admin-password")
    with pytest.raises(ValueError, match="outside configured namespace"):
        await store.delete_secret("platform/casdoor-admin-password")
    with pytest.raises(ValueError, match="Invalid secret category"):
        await store.store_private_key(b"pem", category="../platform")
    assert fetched_ids == [ref]
    assert deleted_ids == []
    assert created_names == [ref]


async def test_in_memory_vault_enforces_namespace_boundary() -> None:
    vault = InMemoryVaultAdapter(secrets_prefix="edi")
    ref = await vault.store_private_key(b"secret", category="as2_key")
    assert ref.startswith("edi/as2_key/")
    assert await vault.retrieve_secret(f"vault://{ref}") == b"secret"

    with pytest.raises(ValueError, match="outside configured namespace"):
        await vault.retrieve_secret("platform/other")
    with pytest.raises(ValueError, match="outside configured namespace"):
        await vault.delete_secret("platform/other")
    with pytest.raises(ValueError, match="Invalid secret category"):
        await vault.store_private_key(b"secret", category="../platform")


@pytest.mark.parametrize(
    "bad_category",
    ["../platform", "as2_key/nested", "as2_key\\bad", "%2e%2e", "as2_key?x=1", "as2_key#frag"],
)
async def test_file_system_store_rejects_unsafe_key_category(
    tmp_path: Path,
    bad_category: str,
) -> None:
    store = SecretStoreProvider.from_settings(
        PlatformSecretStoreSettings(
            backend=SecretStoreBackend.FILE,
            mount_path=str(tmp_path / "vault"),
            prefix="",
        ),
        namespace="edi",
    )

    with pytest.raises(ValueError, match="Invalid secret category"):
        await store.store_private_key(b"pem", category=bad_category)


async def test_vault_backend_enforces_namespace_boundary_against_traversal(
    tmp_path: Path,
) -> None:
    called_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        called_urls.append(str(request.url))
        return httpx.Response(200, json={"data": {"data": {"value": "ok"}}})

    store = VaultSecretStoreAdapter(
        vault_url="http://vault.internal:8200",
        vault_token="tok",
        secrets_mount_path=str(tmp_path / "vault"),
        secrets_prefix="edi",
        path_resolver=MountedSecretPathResolver(),
        http_transport=httpx.MockTransport(_handler),
    )
    try:
        with pytest.raises(ValueError, match="outside configured namespace"):
            await store.retrieve_secret("platform/casdoor-admin-password")
        with pytest.raises(ValueError, match="outside configured namespace"):
            await store.delete_secret("platform/casdoor-admin-password")
        with pytest.raises(ValueError, match="Invalid secret reference"):
            await store.retrieve_secret("edi/%2e%2e/platform/casdoor-admin-password")
        with pytest.raises(ValueError, match="Invalid secret reference"):
            await store.retrieve_secret("edi/as2_key/key1?version=1")
        with pytest.raises(ValueError, match="Invalid secret category"):
            await store.store_private_key(b"pem", category="../platform")
        assert called_urls == []

        stored_ref = await store.store_private_key(b"pem-body", category="as2_key")
        assert stored_ref.startswith("edi/as2_key/")
        assert called_urls == [f"http://vault.internal:8200/v1/secret/data/{stored_ref}"]
    finally:
        await store.aclose()


@pytest.mark.parametrize(
    ("vault_ref", "category"),
    [
        ("edi/as2_key/..\\..\\platform\\db", "as2_key"),
        ("edi/as2_key/%2e%2e", "as2_key"),
        ("edi/as2_key/key1?version=1", "as2_key"),
        ("edi/../platform/key1", ".."),
    ],
)
def test_normalize_prefixed_category_ref_rejects_unsafe_references(
    vault_ref: str,
    category: str,
) -> None:
    assert (
        normalize_prefixed_category_ref(vault_ref, category=category, secrets_prefix="edi") is None
    )
