"""Centralized Enterprise Secret Store Package."""

from secret_store.adapters.aws_secrets_manager import (
    AwsSecretsManagerAdapter,
    SecretsManagerClientProtocol,
)
from secret_store.adapters.file_system_secret_store import (
    atomic_write_secure_file,
    ensure_secure_directory,
)
from secret_store.adapters.mounted_path_resolver import MountedSecretPathResolver
from secret_store.config import DEFAULT_SECRETS_MOUNT_PATH, PlatformSecretStoreSettings
from secret_store.domain.enums import SecretStoreBackend
from secret_store.ports.secret_path_resolver_port import MountedSecretPathResolverPort
from secret_store.ports.secret_store_port import (
    DEFAULT_KEY_CATEGORY,
    SecretStorePort,
    build_prefixed_secret_ref,
    compose_secret_prefix,
    normalize_prefixed_ref,
)
from secret_store.provider import SecretStoreProvider
from secret_store.relocation import (
    RelocatableSecretStorePort,
    SecretRefRelocation,
    copy_secret_to_namespaced_ref,
    open_relocation_stores,
    plan_namespaced_ref,
)

__all__ = [
    "DEFAULT_KEY_CATEGORY",
    "DEFAULT_SECRETS_MOUNT_PATH",
    "AwsSecretsManagerAdapter",
    "MountedSecretPathResolver",
    "MountedSecretPathResolverPort",
    "PlatformSecretStoreSettings",
    "RelocatableSecretStorePort",
    "SecretRefRelocation",
    "SecretStoreBackend",
    "SecretStorePort",
    "SecretStoreProvider",
    "SecretsManagerClientProtocol",
    "atomic_write_secure_file",
    "build_prefixed_secret_ref",
    "compose_secret_prefix",
    "copy_secret_to_namespaced_ref",
    "ensure_secure_directory",
    "normalize_prefixed_ref",
    "open_relocation_stores",
    "plan_namespaced_ref",
]
