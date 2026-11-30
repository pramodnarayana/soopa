"""Inbound Pub/Sub event adapter translating UCP lifecycle envelopes to EDI provisioning."""

from __future__ import annotations

import structlog
from edi.application.use_cases.local_as2_profiles.handle_edi_app_subscribed_use_case import (
    EdiSubscriptionEventCmd,
    HandleEdiAppSubscribedUseCase,
)
from edi.domain.exceptions import OrchestrationError
from seedwork.domain.types import JsonDict

logger = structlog.get_logger(__name__)


class EdiPlatformSubscriptionEventHandler:
    """Translates raw `platform-events-topic` envelopes into `EdiSubscriptionEventCmd`."""

    def __init__(self, use_case: HandleEdiAppSubscribedUseCase) -> None:
        self._use_case = use_case

    async def handle(self, message: JsonDict) -> None:
        event_id = str(message.get("id", "")).strip()
        event_type = str(message.get("event_type", "")).strip()
        raw_payload = message.get("payload")
        payload: JsonDict = raw_payload if isinstance(raw_payload, dict) else {}

        raw_tenant_id = payload.get("tenant_id") or message.get("tenant_id")
        tenant_id = str(raw_tenant_id).strip() if raw_tenant_id else ""
        if not tenant_id or not event_type:
            logger.error(
                "edi_platform_event_missing_required_fields",
                event_id=event_id,
                event_type=event_type,
                has_tenant_id=bool(tenant_id),
            )
            return

        raw_app_slug = payload.get("app_slug")
        raw_subs = payload.get("subscriptions")
        subscriptions = tuple(str(item) for item in raw_subs) if isinstance(raw_subs, list) else ()

        res = await self._use_case.execute(
            EdiSubscriptionEventCmd(
                event_type=event_type,
                tenant_id=tenant_id,
                app_slug=str(raw_app_slug) if isinstance(raw_app_slug, str) else None,
                subscriptions=subscriptions,
                idempotency_key=event_id or None,
            )
        )
        if res.is_err:
            err = res.unwrap_err()
            raise OrchestrationError(
                f"Failed to auto-provision EDI AS2 stations for tenant '{tenant_id}': {err.message}"
            )
