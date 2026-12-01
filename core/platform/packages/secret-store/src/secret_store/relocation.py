"""Idempotent secret reference planning and namespace relocation helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import structlog
from seedwork.infra.config_models import PlatformAwsSettings

from secret_store.config import PlatformSecretStoreSettings
from secret_store.ports.secret_store_port import (
    Category,
    SecretStorePort,
    build_prefixed_secret_ref,
    compose_secret_prefix,
    normalize_prefixed_category_ref,
    normalize_prefixed_ref,
)
from secret_store.provider import SecretStoreProvider

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class SecretRefRelocation:
    """Planned relocation from a pre-namespace secret ref to a namespace-scoped ref."""

    source_ref: str
    target_ref: str
    category: str
    secret_id: str


@runtime_checkable
class RelocatableSecretStorePort(SecretStorePort, Protocol):
    """Secret store backend capable of writing secret bytes at an explicit canonical ref."""

    async def store_secret_at_ref(self, secret_ref: str, secret_value: bytes) -> str: ...


def open_relocation_stores(
    settings: PlatformSecretStoreSettings,
    *,
    target_namespace: str,
    aws_settings: PlatformAwsSettings | None = None,
) -> tuple[SecretStorePort, RelocatableSecretStorePort]:
    """Instantiate legacy un-namespaced read store and namespace-scoped relocatable target store."""
    source_store = SecretStoreProvider.from_settings(
        settings,
        namespace=None,
        aws_settings=aws_settings,
    )
    target_store_raw = SecretStoreProvider.from_settings(
        settings,
        namespace=target_namespace,
        aws_settings=aws_settings,
    )
    if not isinstance(target_store_raw, RelocatableSecretStorePort):
        raise TypeError("Target secret store adapter does not support deterministic relocation.")
    return source_store, target_store_raw


def plan_namespaced_ref(
    raw_ref: str,
    *,
    allowed_categories: frozenset[Category],
    target_namespace: str,
    env_prefix: str = "",
) -> SecretRefRelocation | None:
    """Plan relocation from ``[<env_prefix>/]<category>/<id>`` to ``[<env_prefix>/]<namespace>/<category>/<id>``.

    Returns ``None`` if ``raw_ref`` is empty or already resides inside ``target_namespace``.
    Raises ``ValueError`` if ``target_namespace`` is empty or ``raw_ref`` cannot be safely
    matched to an allowed single-segment category under ``env_prefix``.
    """
    base_prefix = compose_secret_prefix(env_prefix)
    target_prefix = compose_secret_prefix(env_prefix, target_namespace)
    if not target_prefix or target_prefix == base_prefix:
        raise ValueError("target_namespace must resolve to a distinct non-empty namespace segment.")

    stripped = raw_ref.strip()
    if not stripped:
        return None

    try:
        normalize_prefixed_ref(stripped, secrets_prefix=target_prefix)
        return None
    except ValueError:
        pass

    for category in sorted(allowed_categories):
        source_canonical = normalize_prefixed_category_ref(
            stripped,
            category=category,
            secrets_prefix=base_prefix,
        )
        if source_canonical is None:
            continue
        secret_id = source_canonical.rsplit("/", maxsplit=1)[-1]
        target_ref = build_prefixed_secret_ref(
            category,
            secret_id,
            secrets_prefix=target_prefix,
        )
        return SecretRefRelocation(
            source_ref=source_canonical,
            target_ref=target_ref,
            category=category,
            secret_id=secret_id,
        )

    raise ValueError(
        f"Secret reference '{stripped}' is outside target namespace '{target_prefix}' "
        f"and does not match an allowed category under '{base_prefix}'."
    )


async def copy_secret_to_namespaced_ref(
    *,
    source_store: SecretStorePort,
    target_store: RelocatableSecretStorePort,
    relocation: SecretRefRelocation,
) -> bool:
    """Copy a secret into its namespaced target ref idempotently and verify readback.

    Returns ``True`` if secret bytes were copied into ``target_ref``, or ``False`` if
    ``target_ref`` already held a non-empty secret value.
    """
    try:
        existing = await target_store.retrieve_secret(relocation.target_ref)
        if existing:
            return False
    except ValueError:
        pass

    payload = await source_store.retrieve_secret(relocation.source_ref)
    await target_store.store_secret_at_ref(relocation.target_ref, payload)
    verified = await target_store.retrieve_secret(relocation.target_ref)
    if verified != payload:
        raise RuntimeError(
            f"Secret verification mismatch after copying '{relocation.source_ref}' "
            f"to '{relocation.target_ref}'."
        )

    logger.info(
        "secret_relocated_to_namespace",
        source_ref=relocation.source_ref,
        target_ref=relocation.target_ref,
        category=relocation.category,
    )
    return True
