import os
import uuid
from enum import Enum


def generate_id(prefix: Enum | str, entropy_bytes: int = 16) -> str:
    """
    Generate an enterprise-grade Stripe-style prefixed ID.

    Args:
        prefix: An Enum member (e.g. SystemIdPrefix or domain-specific prefix) or str fallback
        entropy_bytes: The number of random bytes to generate (default 16 bytes = 32 hex chars)

    Returns:
        A strictly formatted ID string (e.g. "iam_usr_1a2b3c4d5e6f7g8h9i0j1k2l3m4n5o6p")
    """
    if not prefix:
        raise ValueError("Prefix cannot be empty")

    prefix_val = prefix.value if isinstance(prefix, Enum) else prefix
    return f"{prefix_val}_{os.urandom(entropy_bytes).hex()}"


def generate_random_hex(entropy_bytes: int = 16) -> str:
    """
    Generate a random hex string. Useful for test suffixes or pure randomness.
    """
    return os.urandom(entropy_bytes).hex()


def generate_deterministic_id(prefix: Enum | str, namespace: str, name: str) -> str:
    """
    Generate an enterprise-grade Stripe-style prefixed deterministic ID using UUIDv5.

    Args:
        prefix: An Enum member (e.g. SystemIdPrefix or domain-specific prefix) or str fallback
        namespace: The namespace string (e.g. trace_id)
        name: The specific name within the namespace (e.g. "TRANSFORM_COMPLETED")

    Returns:
        A strictly formatted deterministic ID string
    """
    if not prefix:
        raise ValueError("Prefix cannot be empty")

    prefix_val = prefix.value if isinstance(prefix, Enum) else prefix
    namespace_uuid = uuid.uuid5(uuid.NAMESPACE_OID, namespace)
    deterministic_uuid = uuid.uuid5(namespace_uuid, name)

    return f"{prefix_val}_{deterministic_uuid.hex}"


def trim(value: str | None) -> str | None:
    """Trim surrounding whitespace and convert blank strings to None."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None
