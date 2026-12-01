"""In-memory test fake implementation of SecretStorePort."""

from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id

from secret_store.ports.secret_store_port import (
    Category,
    SecretStorePort,
    build_prefixed_secret_ref,
    compose_secret_prefix,
    normalize_prefixed_category_ref,
    normalize_prefixed_ref,
)


class InMemoryVaultAdapter(SecretStorePort):
    """In-memory vault for testing without AWS Secrets Manager or LocalStack dependencies."""

    def __init__(self, secrets_prefix: str = "") -> None:
        self.secrets: dict[str, bytes] = {}
        self._secrets_prefix = compose_secret_prefix(secrets_prefix)

    def normalize_category_ref(self, vault_ref: str, category: Category) -> str | None:
        return normalize_prefixed_category_ref(
            vault_ref,
            category=category,
            secrets_prefix=self._secrets_prefix,
        )

    async def get_secret(self, vault_ref: str) -> str:
        b = await self.retrieve_secret(vault_ref)
        return b.decode("utf-8")

    async def store_private_key(self, private_key_pem: bytes, category: str | None = None) -> str:
        secret_id = generate_id(SystemIdPrefix.GENERIC)
        ref = build_prefixed_secret_ref(
            category,
            secret_id,
            secrets_prefix=self._secrets_prefix,
        )
        self.secrets[ref] = private_key_pem
        return ref

    async def store_secret_at_ref(self, secret_ref: str, secret_value: bytes) -> str:
        """Store secret bytes at a validated namespace-scoped reference in memory."""
        canonical_ref = normalize_prefixed_ref(secret_ref, secrets_prefix=self._secrets_prefix)
        self.secrets[canonical_ref] = secret_value
        return canonical_ref

    async def retrieve_secret(self, vault_ref: str) -> bytes:
        canonical_ref = normalize_prefixed_ref(vault_ref, secrets_prefix=self._secrets_prefix)
        if canonical_ref not in self.secrets:
            raise ValueError(f"Secret not found in in-memory vault: {canonical_ref}")
        return self.secrets[canonical_ref]

    async def retrieve_private_key(self, vault_ref: str) -> bytes:
        return await self.retrieve_secret(vault_ref)

    async def delete_secret(self, vault_ref: str) -> None:
        canonical_ref = normalize_prefixed_ref(vault_ref, secrets_prefix=self._secrets_prefix)
        self.secrets.pop(canonical_ref, None)
