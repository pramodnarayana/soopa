"""Unit tests for namespace secret planning and idempotent relocation helpers."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from secret_store import (
    AwsSecretsManagerAdapter,
    MountedSecretPathResolver,
    SecretRefRelocation,
    copy_secret_to_namespaced_ref,
    plan_namespaced_ref,
)
from secret_store.adapters.file_system_secret_store import FileSystemSecretStoreAdapter
from secret_store.adapters.vault_secret_store import VaultSecretStoreAdapter
from secret_store.testing.fakes.in_memory_vault import InMemoryVaultAdapter

EDI_CATEGORIES = frozenset({"as2_key", "certificate", "credential"})


def test_plan_namespaced_ref_relocates_unprefixed_category_ref() -> None:
    planned = plan_namespaced_ref(
        "as2_key/sys_id_7a211071afda82d572dfeca0c0816fac",
        allowed_categories=EDI_CATEGORIES,
        target_namespace="edi",
    )
    assert planned == SecretRefRelocation(
        source_ref="as2_key/sys_id_7a211071afda82d572dfeca0c0816fac",
        target_ref="edi/as2_key/sys_id_7a211071afda82d572dfeca0c0816fac",
        category="as2_key",
        secret_id="sys_id_7a211071afda82d572dfeca0c0816fac",
    )


@pytest.mark.parametrize(
    ("raw_ref", "env_prefix"),
    [
        ("edi/as2_key/sys_id_7a211071afda82d572dfeca0c0816fac", ""),
        ("staging/edi/credential/sys_id_abc", "staging"),
        ("   ", ""),
    ],
)
def test_plan_namespaced_ref_skips_migrated_or_blank_refs(
    raw_ref: str,
    env_prefix: str,
) -> None:
    assert (
        plan_namespaced_ref(
            raw_ref,
            allowed_categories=EDI_CATEGORIES,
            target_namespace="edi",
            env_prefix=env_prefix,
        )
        is None
    )


def test_plan_namespaced_ref_preserves_env_prefix() -> None:
    staged = plan_namespaced_ref(
        "vault://staging/credential/sys_id_123/",
        allowed_categories=EDI_CATEGORIES,
        target_namespace="edi",
        env_prefix="staging",
    )
    assert staged == SecretRefRelocation(
        source_ref="staging/credential/sys_id_123",
        target_ref="staging/edi/credential/sys_id_123",
        category="credential",
        secret_id="sys_id_123",
    )


def test_plan_namespaced_ref_rejects_empty_target_namespace() -> None:
    with pytest.raises(ValueError, match="target_namespace"):
        plan_namespaced_ref(
            "as2_key/sys_id_1",
            allowed_categories=EDI_CATEGORIES,
            target_namespace="",
        )


@pytest.mark.parametrize(
    "bad_ref",
    [
        "ip/as2_key/sys_id_1",
        "as2_key/../secret",
    ],
)
def test_plan_namespaced_ref_rejects_foreign_or_traversal_refs(bad_ref: str) -> None:
    with pytest.raises(ValueError, match="outside target namespace"):
        plan_namespaced_ref(
            bad_ref,
            allowed_categories=EDI_CATEGORIES,
            target_namespace="edi",
        )


@pytest.mark.asyncio
async def test_copy_secret_to_namespaced_ref_is_idempotent_on_filesystem(tmp_path: Path) -> None:
    resolver = MountedSecretPathResolver()
    legacy = FileSystemSecretStoreAdapter(
        secrets_mount_path=str(tmp_path),
        secrets_prefix="",
        path_resolver=resolver,
    )
    target = FileSystemSecretStoreAdapter(
        secrets_mount_path=str(tmp_path),
        secrets_prefix="edi",
        path_resolver=resolver,
    )

    legacy_file = tmp_path / "as2_key" / "sys_id_abc123"
    legacy_file.parent.mkdir(parents=True)
    legacy_file.write_bytes(b"PRIVATE_KEY_PEM")

    relocation = plan_namespaced_ref(
        "as2_key/sys_id_abc123",
        allowed_categories=EDI_CATEGORIES,
        target_namespace="edi",
    )
    assert relocation is not None

    copied = await copy_secret_to_namespaced_ref(
        source_store=legacy,
        target_store=target,
        relocation=relocation,
    )
    assert copied is True
    assert (tmp_path / "edi" / "as2_key" / "sys_id_abc123").read_bytes() == b"PRIVATE_KEY_PEM"
    assert await target.retrieve_secret(relocation.target_ref) == b"PRIVATE_KEY_PEM"

    # Re-running is idempotent even after the legacy file is removed.
    legacy_file.unlink()
    copied_again = await copy_secret_to_namespaced_ref(
        source_store=legacy,
        target_store=target,
        relocation=relocation,
    )
    assert copied_again is False


@pytest.mark.asyncio
async def test_copy_secret_to_namespaced_ref_supports_in_memory_adapter() -> None:
    shared_backing: dict[str, bytes] = {"as2_key/sys_id_mem1": b"MEM_KEY"}
    mem_legacy = InMemoryVaultAdapter(secrets_prefix="")
    mem_legacy.secrets = shared_backing
    mem_target = InMemoryVaultAdapter(secrets_prefix="edi")
    mem_target.secrets = shared_backing

    mem_reloc = plan_namespaced_ref(
        "as2_key/sys_id_mem1",
        allowed_categories=EDI_CATEGORIES,
        target_namespace="edi",
    )
    assert mem_reloc is not None
    copied = await copy_secret_to_namespaced_ref(
        source_store=mem_legacy,
        target_store=mem_target,
        relocation=mem_reloc,
    )
    assert copied is True
    assert shared_backing["edi/as2_key/sys_id_mem1"] == b"MEM_KEY"


@pytest.mark.asyncio
async def test_copy_secret_to_namespaced_ref_supports_vault_adapter(tmp_path: Path) -> None:
    kv_store: dict[str, str] = {"as2_key/sys_id_v1": "VAULT_KEY"}

    def vault_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1/secret/data/")
        if request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            kv_store[path] = body["data"]["value"]
            return httpx.Response(200, json={"data": {"version": 1}})
        if request.method == "GET":
            if path not in kv_store:
                return httpx.Response(404, json={"errors": []})
            return httpx.Response(200, json={"data": {"data": {"value": kv_store[path]}}})
        return httpx.Response(405)

    transport = httpx.MockTransport(vault_handler)
    v_legacy = VaultSecretStoreAdapter(
        vault_url="http://vault.test",
        vault_token="tok",
        secrets_mount_path=str(tmp_path / "v1"),
        secrets_prefix="",
        http_transport=transport,
    )
    v_target = VaultSecretStoreAdapter(
        vault_url="http://vault.test",
        vault_token="tok",
        secrets_mount_path=str(tmp_path / "v1"),
        secrets_prefix="edi",
        http_transport=transport,
    )
    try:
        v_reloc = plan_namespaced_ref(
            "as2_key/sys_id_v1",
            allowed_categories=EDI_CATEGORIES,
            target_namespace="edi",
        )
        assert v_reloc is not None
        copied = await copy_secret_to_namespaced_ref(
            source_store=v_legacy,
            target_store=v_target,
            relocation=v_reloc,
        )
        assert copied is True
        assert kv_store["edi/as2_key/sys_id_v1"] == "VAULT_KEY"
    finally:
        await v_legacy.aclose()
        await v_target.aclose()


@pytest.mark.asyncio
async def test_copy_secret_to_namespaced_ref_supports_aws_adapter(tmp_path: Path) -> None:
    aws_secrets: dict[str, str] = {"as2_key/sys_id_aws1": "AWS_KEY"}

    class _FakeAwsSecretsClient:
        def create_secret(
            self,
            *,
            Name: str,
            SecretString: str,
            Description: str = "",
        ) -> dict[str, object]:
            del Description
            aws_secrets[Name] = SecretString
            return {"ARN": f"arn:{Name}"}

        def get_secret_value(self, *, SecretId: str) -> dict[str, object]:
            if SecretId not in aws_secrets:
                raise ValueError(f"Secret not found: {SecretId}")
            return {"SecretString": aws_secrets[SecretId]}

        def delete_secret(
            self,
            *,
            SecretId: str,
            RecoveryWindowInDays: int = 7,
        ) -> dict[str, object]:
            del RecoveryWindowInDays
            aws_secrets.pop(SecretId, None)
            return {}

    aws_client = _FakeAwsSecretsClient()
    a_legacy = AwsSecretsManagerAdapter(
        client=aws_client,
        secrets_mount_path=str(tmp_path / "aws_mnt"),
        secrets_prefix="",
    )
    a_target = AwsSecretsManagerAdapter(
        client=aws_client,
        secrets_mount_path=str(tmp_path / "aws_mnt"),
        secrets_prefix="edi",
    )
    a_reloc = plan_namespaced_ref(
        "as2_key/sys_id_aws1",
        allowed_categories=EDI_CATEGORIES,
        target_namespace="edi",
    )
    assert a_reloc is not None
    copied = await copy_secret_to_namespaced_ref(
        source_store=a_legacy,
        target_store=a_target,
        relocation=a_reloc,
    )
    assert copied is True
    assert aws_secrets["edi/as2_key/sys_id_aws1"] == "AWS_KEY"
