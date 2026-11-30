"""Pure domain service for generating URL-safe tenant slugs.

This module has zero external dependencies and is fully testable in isolation.
"""

import re

from seedwork.domain.exceptions import Result

from ucp.domain.exceptions import InvalidTenantNameError, InvalidTenantSlugError, UcpError

RESERVED_TENANT_SLUGS: frozenset[str] = frozenset(
    {
        "admin",
        "api",
        "app",
        "as2",
        "dashboard",
        "identity",
        "mail",
        "openas2",
        "platform",
        "prod",
        "production",
        "staging",
        "status",
        "test",
        "www",
    }
)


def is_reserved_tenant_slug(slug: str) -> bool:
    """Return True if the normalized slug collides with a reserved platform DNS label."""
    return slug.strip().lower() in RESERVED_TENANT_SLUGS


def try_generate_slug(name: str) -> Result[str, UcpError]:
    """Pure Result-returning variant of generate_slug for first-class error handling."""
    slug = name.lower().strip()
    slug = _transliterate(slug)
    slug = re.sub(r"[^a-z0-9\s_\-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug)
    slug = slug.strip("-")
    if not slug:
        return Result.fail(InvalidTenantSlugError.for_name(name))
    return Result.ok(slug)


def generate_slug(name: str) -> str:
    """Convert a tenant name into a URL-safe, lowercase, hyphen-separated slug.

    Examples:
        >>> generate_slug("Acme Corp")
        'acme-corp'
        >>> generate_slug("  Hello World!  ")
        'hello-world'
        >>> generate_slug("Café & Co.")
        'cafe-co'

    Raises:
        InvalidTenantNameError: If the name contains no alphanumeric characters
            and therefore produces an empty slug.
    """
    slug = name.lower().strip()
    # Normalise accented characters to their ASCII base (best-effort)
    slug = _transliterate(slug)
    # Remove every character that is not lowercase ASCII, digit, space, underscore, or hyphen
    slug = re.sub(r"[^a-z0-9\s_\-]", "", slug)
    # Collapse whitespace and underscores into single hyphens
    slug = re.sub(r"[\s_]+", "-", slug)
    # Collapse multiple consecutive hyphens
    slug = re.sub(r"-+", "-", slug)
    # Strip leading/trailing hyphens
    slug = slug.strip("-")
    if not slug:
        raise InvalidTenantNameError(
            f"Tenant name {name!r} produces an empty slug. "
            "Please use at least one alphanumeric character."
        )
    return slug


def generate_unique_slug(name: str, existing_slugs: set[str]) -> str:
    """Generate a slug guaranteed not to collide with ``existing_slugs`` or reserved DNS labels.

    If the base slug is already taken or reserved, a numeric suffix is appended:
        acme-corp -> acme-corp-2 -> acme-corp-3 -> ...
        test -> test-2
    """
    base = generate_slug(name)
    unavailable = {s.strip().lower() for s in existing_slugs} | RESERVED_TENANT_SLUGS
    if base not in unavailable:
        return base

    counter = 2
    while True:
        candidate = f"{base}-{counter}"
        if candidate not in unavailable:
            return candidate
        counter += 1


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

_TRANSLITERATION_MAP: dict[str, str] = {
    "à": "a",
    "á": "a",
    "â": "a",
    "ã": "a",
    "ä": "a",
    "å": "a",
    "æ": "ae",
    "ç": "c",
    "è": "e",
    "é": "e",
    "ê": "e",
    "ë": "e",
    "ì": "i",
    "í": "i",
    "î": "i",
    "ï": "i",
    "ð": "d",
    "ñ": "n",
    "ò": "o",
    "ó": "o",
    "ô": "o",
    "õ": "o",
    "ö": "o",
    "ù": "u",
    "ú": "u",
    "û": "u",
    "ü": "u",
    "ý": "y",
    "þ": "th",
    "ÿ": "y",
}


def _transliterate(text: str) -> str:
    """Best-effort ASCII transliteration of common Latin accented characters."""
    return "".join(_TRANSLITERATION_MAP.get(ch, ch) for ch in text)
