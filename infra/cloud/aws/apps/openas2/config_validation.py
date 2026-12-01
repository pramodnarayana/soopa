"""Pure configuration validators for the OpenAS2 testing Pulumi stack."""

from __future__ import annotations

import re

_AS2_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def validate_as2_id(value: str, *, field_name: str = "test_as2_id") -> str:
    """Validate an AS2 identifier safe for filesystem mount paths and POSIX shell args."""
    cleaned = value.strip()
    if not _AS2_ID_PATTERN.fullmatch(cleaned):
        raise ValueError(
            f"Invalid OpenAS2 '{field_name}': expected 1-64 characters matching "
            "^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$."
        )
    return cleaned


def derive_default_test_as2_id(tenant_slug: str) -> str:
    """Derive the canonical default AS2 ID (e.g. 'greatlakes' -> 'GREATLAKES_AS2')."""
    return validate_as2_id(
        f"{tenant_slug.upper().replace('-', '_')}_AS2",
        field_name="test_tenant_slug",
    )
