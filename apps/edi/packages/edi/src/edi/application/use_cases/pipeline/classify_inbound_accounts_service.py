"""Orchestrator Service for Unified Inbound Route & PartnerAccount Classification.

Runs exclusively inside `edi-orchestrator-worker` after `edi-compute-worker` completes
pure EDI -> JSON translation, preserving strict SRP across Compute, Orchestrator, and Delivery.
Matches each parsed transaction against tenant InboundRoutes using explicit Inbound EDI Headers
(ISA/GS), Document Type, and optional ContentMatchRule, then stamps the matched route's active
PartnerAccount metadata onto EdiJson.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import structlog

from edi.domain.partner.enums import PartnerAccountStatus, TradingPartnerStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.transaction.edi_json import EdiJson
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

__all__ = ["ClassifyInboundAccountsService"]


def _to_inbound_candidates(routes: Sequence[InboundRoute]) -> list[InboundRouteCandidate]:
    return [
        InboundRouteCandidate(
            route_id=r.id,
            tenant_id=r.tenant_id,
            name=r.name,
            active=r.active,
            trading_partner_id=r.trading_partner_id,
            partner_account_id=r.partner_account_id,
            isa_sender_id=r.isa_sender_id,
            isa_receiver_id=r.isa_receiver_id,
            gs_sender_id=r.gs_sender_id,
            gs_receiver_id=r.gs_receiver_id,
            transaction_type=r.transaction_type,
            content_match_rule=r.content_match_rule,
        )
        for r in routes
    ]


class ClassifyInboundAccountsService:
    """Classifies parsed inbound EdiJson records into PartnerAccounts via InboundRoutes."""

    @staticmethod
    def _resolve_trading_partner_id(
        *,
        edi_msg_partner_id: str | None,
        edi_jsons: Sequence[EdiJson],
    ) -> str | None:
        return edi_msg_partner_id or next(
            (j.trading_partner_id for j in edi_jsons if j.trading_partner_id),
            None,
        )

    async def _classify_single_json(
        self,
        *,
        uow: DataPlaneUnitOfWorkPort,
        candidates: Sequence[InboundRouteCandidate],
        accounts_by_id: Mapping[str, PartnerAccount],
        tenant_id: str,
        trace_id: str,
        trading_partner_id: str | None,
        edi_json: EdiJson,
        isa_sender_id: str | None,
        isa_receiver_id: str | None,
        gs_sender_id: str | None,
        gs_receiver_id: str | None,
        default_txn_type: str | None,
    ) -> None:
        resolution = resolve_inbound_route_candidates(
            candidates,
            trading_partner_id=trading_partner_id,
            isa_sender=isa_sender_id,
            isa_receiver=isa_receiver_id,
            gs_sender=gs_sender_id,
            gs_receiver=gs_receiver_id,
            transaction_type=edi_json.transaction_type or default_txn_type,
            payload=edi_json.payload,
        )

        resolved_partner_account_id: str | None = None
        resolved_account_id: str | None = None
        resolved_account_name: str | None = None

        if (
            resolution.status == InboundRouteResolutionStatus.ACTIVE
            and resolution.partner_account_id is not None
        ):
            account = accounts_by_id.get(resolution.partner_account_id)
            if account is not None and account.status == PartnerAccountStatus.ACTIVE:
                resolved_partner_account_id = account.id
                resolved_account_id = account.account_id
                resolved_account_name = account.name
                logger.info(
                    "inbound_classification.account_resolved",
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    route_id=resolution.route_id,
                    partner_account_id=resolved_partner_account_id,
                    account_id=resolved_account_id,
                )
            elif account is not None:
                logger.error(
                    "inbound_classification.matched_account_inactive",
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    route_id=resolution.route_id,
                    partner_account_id=account.id,
                    account_id=account.account_id,
                )
        elif resolution.status == InboundRouteResolutionStatus.AMBIGUOUS:
            logger.error(
                "inbound_classification.route_resolution_ambiguous",
                trace_id=trace_id,
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                matched_route_ids=list(resolution.matched_route_ids),
            )

        needs_partner_update = (
            trading_partner_id is not None and edi_json.trading_partner_id != trading_partner_id
        )
        if needs_partner_update or resolved_partner_account_id is not None:
            await uow.edi_jsons.update_edi_json_routing_metadata(
                trace_id,
                trading_partner_id=trading_partner_id if needs_partner_update else None,
                partner_account_id=resolved_partner_account_id,
                account_id=resolved_account_id,
                account_name=resolved_account_name,
                record_id=edi_json.id,
            )
            await uow.business_jsons.update_routing_metadata(
                trace_id,
                trading_partner_id=trading_partner_id if needs_partner_update else None,
                partner_account_id=resolved_partner_account_id,
                account_id=resolved_account_id,
                account_name=resolved_account_name,
                doc_index=edi_json.doc_index,
            )

    async def classify_trace(
        self,
        *,
        uow: DataPlaneUnitOfWorkPort,
        tenant_id: str,
        trace_id: str,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
    ) -> None:
        edi_msg = await uow.edi_messages.get_edi_message(trace_id, tenant_id=tenant_id)
        edi_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id, tenant_id=tenant_id)
        if not edi_jsons:
            return

        eff_isa_sender = isa_sender_id or (edi_msg.sender_id if edi_msg else None)
        eff_isa_receiver = isa_receiver_id or (edi_msg.receiver_id if edi_msg else None)
        eff_gs_sender = gs_sender_id or (edi_msg.gs_sender_id if edi_msg else None)
        eff_gs_receiver = gs_receiver_id or (edi_msg.gs_receiver_id if edi_msg else None)
        eff_txn_type = (
            transaction_type
            or (edi_msg.transaction_type if edi_msg else None)
            or edi_jsons[0].transaction_type
        )

        trading_partner_id = self._resolve_trading_partner_id(
            edi_msg_partner_id=edi_msg.trading_partner_id if edi_msg else None,
            edi_jsons=edi_jsons,
        )
        if trading_partner_id is None:
            logger.error(
                "inbound_classification.missing_trading_partner_id",
                trace_id=trace_id,
                tenant_id=tenant_id,
            )
            return

        partner = await uow.trading_partners.get_by_id(tenant_id, trading_partner_id)
        if partner is None or partner.status != TradingPartnerStatus.ACTIVE:
            logger.error(
                "inbound_classification.trading_partner_inactive",
                trace_id=trace_id,
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                status=partner.status.value if partner is not None else "MISSING",
            )
            return

        routes = await uow.inbound_routes.list_inbound_routes(tenant_id)
        candidates = _to_inbound_candidates(routes)
        partner_accounts = await uow.partner_accounts.list_accounts(
            tenant_id, trading_partner_id=trading_partner_id
        )
        accounts_by_id: Mapping[str, PartnerAccount] = {acct.id: acct for acct in partner_accounts}

        for edi_json in edi_jsons:
            await self._classify_single_json(
                uow=uow,
                candidates=candidates,
                accounts_by_id=accounts_by_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                trading_partner_id=trading_partner_id,
                edi_json=edi_json,
                isa_sender_id=eff_isa_sender,
                isa_receiver_id=eff_isa_receiver,
                gs_sender_id=eff_gs_sender,
                gs_receiver_id=eff_gs_receiver,
                default_txn_type=eff_txn_type,
            )
