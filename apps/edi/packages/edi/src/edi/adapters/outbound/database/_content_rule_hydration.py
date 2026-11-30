"""Shared fail-closed JSONB hydrator for InboundRoute content_match_rule."""

from __future__ import annotations

import structlog
from seedwork.domain.types import JsonDict

from edi.domain.routing.content_match_rule import ContentMatchRule, parse_content_match_rule

logger = structlog.get_logger(__name__)

__all__ = ["hydrate_content_match_rule"]


def hydrate_content_match_rule(
    raw: JsonDict | None,
    *,
    route_id: str,
    tenant_id: str,
) -> ContentMatchRule | None:
    """Hydrate persisted JSONB content_match_rule; fail closed on schema corruption."""
    if raw is None:
        return None
    parsed = parse_content_match_rule(raw)
    if parsed.is_err:
        err = parsed.unwrap_err()
        logger.error(
            "inbound_route.corrupt_content_match_rule",
            route_id=route_id,
            tenant_id=tenant_id,
            error_code=err.code.value,
            reason=err.message,
        )
        raise ValueError(
            f"Corrupt content_match_rule persisted on inbound route '{route_id}': {err.message}"
        )
    return parsed.value
