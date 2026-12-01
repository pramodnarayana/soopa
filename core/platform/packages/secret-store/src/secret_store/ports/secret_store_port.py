"""Port protocol for external secrets management (Vault / AWS Secrets Manager)."""

from typing import Protocol, TypeAlias

Category: TypeAlias = str

DEFAULT_KEY_CATEGORY: Category = "keys"
_FORBIDDEN_REF_CHARS = frozenset({"\\", "\x00", "%", "?", "#"})


def _validate_prefix_segments(raw: str | None) -> tuple[str, ...]:
    """Validate and split a secret prefix or namespace into clean path segments."""
    cleaned = (raw or "").strip().strip("/")
    if not cleaned:
        return ()
    if any(ch in _FORBIDDEN_REF_CHARS or ch.isspace() for ch in cleaned):
        raise ValueError(
            f"Invalid secret prefix {raw!r}: whitespace, backslashes, NUL, and URL control characters are forbidden."
        )
    segments = tuple(cleaned.split("/"))
    for seg in segments:
        if not seg or seg in {".", ".."}:
            raise ValueError(f"Invalid secret prefix segment {seg!r} in {raw!r}.")
    return segments


def compose_secret_prefix(
    prefix: str | None = None,
    namespace: str | None = None,
) -> str:
    """Compose an optional deployment/environment prefix with an app namespace.

    Produces a canonical ``[<prefix>/]<namespace>`` key prefix without duplicating the
    trailing namespace segment if already present, while rejecting traversal segments,
    backslashes, URL control characters, and embedded whitespace.
    """
    prefix_segs = _validate_prefix_segments(prefix)
    ns_segs = _validate_prefix_segments(namespace)
    if not prefix_segs:
        return "/".join(ns_segs)
    if not ns_segs:
        return "/".join(prefix_segs)
    if len(prefix_segs) >= len(ns_segs) and prefix_segs[-len(ns_segs) :] == ns_segs:
        return "/".join(prefix_segs)
    return "/".join((*prefix_segs, *ns_segs))


def normalize_prefixed_ref(
    vault_ref: str,
    *,
    secrets_prefix: str = "",
) -> str:
    """Normalize a secret reference and enforce containment within ``secrets_prefix``.

    Strips optional ``vault://`` scheme and boundary slashes, rejects path traversal,
    backslashes, URL control characters, whitespace, and NUL bytes, and fails fast if a
    configured namespace prefix is violated.
    """
    clean_ref = vault_ref.strip().removeprefix("vault://").strip("/")
    if not clean_ref or any(ch in _FORBIDDEN_REF_CHARS or ch.isspace() for ch in clean_ref):
        raise ValueError(f"Invalid secret reference: {vault_ref!r}")
    segments = clean_ref.split("/")
    if any(not seg or seg in {".", ".."} for seg in segments):
        raise ValueError(f"Invalid secret reference: {vault_ref!r}")

    clean_prefix = compose_secret_prefix(secrets_prefix)
    if clean_prefix and not clean_ref.startswith(f"{clean_prefix}/"):
        raise ValueError(
            f"Secret reference '{clean_ref}' is outside configured namespace '{clean_prefix}'."
        )
    return clean_ref


def build_prefixed_secret_ref(
    category: Category | None,
    secret_id: str,
    *,
    secrets_prefix: str = "",
) -> str:
    """Build and validate a canonical ``[<secrets_prefix>/]<category>/<secret_id>`` reference."""
    raw_category = category if category is not None and category.strip() else DEFAULT_KEY_CATEGORY
    try:
        category_segs = _validate_prefix_segments(raw_category)
    except ValueError as exc:
        raise ValueError(f"Invalid secret category {category!r}: {exc}") from exc
    if len(category_segs) != 1:
        raise ValueError(f"Invalid secret category {category!r}: must be a single path segment.")

    try:
        id_segs = _validate_prefix_segments(secret_id)
    except ValueError as exc:
        raise ValueError(f"Invalid secret id {secret_id!r}: {exc}") from exc
    if len(id_segs) != 1:
        raise ValueError(f"Invalid secret id {secret_id!r}: must be a single path segment.")

    clean_prefix = compose_secret_prefix(secrets_prefix)
    candidate = (
        f"{clean_prefix}/{category_segs[0]}/{id_segs[0]}"
        if clean_prefix
        else f"{category_segs[0]}/{id_segs[0]}"
    )
    return normalize_prefixed_ref(candidate, secrets_prefix=clean_prefix)


def normalize_prefixed_category_ref(
    vault_ref: str,
    *,
    category: Category,
    secrets_prefix: str = "",
) -> str | None:
    """Validate and normalize a secret reference against ``[<secrets_prefix>/]<category>/<id>``."""
    try:
        category_segs = _validate_prefix_segments(category)
        if len(category_segs) != 1:
            return None
        clean_prefix = compose_secret_prefix(secrets_prefix)
        canonical_ref = normalize_prefixed_ref(vault_ref, secrets_prefix=clean_prefix)
    except ValueError:
        return None

    expected_prefix = (
        f"{clean_prefix}/{category_segs[0]}/" if clean_prefix else f"{category_segs[0]}/"
    )
    if not canonical_ref.startswith(expected_prefix):
        return None

    secret_leaf = canonical_ref.removeprefix(expected_prefix)
    if not secret_leaf or "/" in secret_leaf:
        return None
    return canonical_ref


class SecretStorePort(Protocol):
    """Hexagonal outbound port for retrieving and storing external secrets/certificates."""

    def normalize_category_ref(self, vault_ref: str, category: Category) -> str | None:
        """Return canonical secret ref if ``vault_ref`` belongs to ``category`` under this store's prefix."""
        ...

    async def get_secret(self, vault_ref: str) -> str:
        """Fetch a secret string given its reference path."""
        ...

    async def store_private_key(
        self, private_key_pem: bytes, category: Category | None = None
    ) -> str:
        """Stores a private key in the vault and returns its reference path."""
        ...

    async def retrieve_secret(self, vault_ref: str) -> bytes:
        """Retrieves any secret (private key, certificate, or credential) from vault."""
        ...

    async def retrieve_private_key(self, vault_ref: str) -> bytes:
        """Retrieves a private key from vault."""
        ...

    async def delete_secret(self, vault_ref: str) -> None:
        """Deletes a secret reference from vault."""
        ...
