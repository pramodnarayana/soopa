"""Shared tenant-scoped FK & partner ownership validation for Route write Use Cases."""

from __future__ import annotations

from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    As2ConnectionNotFoundEdiError,
    EdiError,
    EdiErrorCode,
    EdiRoutingError,
    EdiValidationError,
    EnvelopeNotFoundEdiError,
    PartnerAccountNotFoundEdiError,
    SftpConnectionNotFoundEdiError,
    TradingPartnerNotFoundEdiError,
)
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort


async def _validate_webhook_owned_by_tenant(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    webhook_id: str | None,
) -> Result[None, EdiError]:
    if not webhook_id:
        return Result.ok(None)
    webhook = await uow.webhooks.get_webhook(tenant_id, webhook_id)
    if webhook is None:
        return Result.fail(
            EdiRoutingError(
                code=EdiErrorCode.ROUTE_NOT_FOUND,
                message=f"Webhook '{webhook_id}' not found for tenant '{tenant_id}'.",
                details={"webhook_id": webhook_id, "tenant_id": tenant_id},
            )
        )
    return Result.ok(None)


async def _validate_partner_owned_account(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    partner_id: str,
    partner_account_id: str | None,
) -> Result[None, EdiError]:
    if not partner_account_id:
        return Result.ok(None)
    account = await uow.partner_accounts.get_by_id(tenant_id, partner_account_id)
    if account is None:
        return Result.fail(PartnerAccountNotFoundEdiError.for_id(partner_account_id, tenant_id))
    if account.trading_partner_id != partner_id:
        return Result.fail(
            EdiValidationError.with_message(
                f"Partner account '{partner_account_id}' does not belong to trading partner '{partner_id}'.",
                details={
                    "partner_account_id": partner_account_id,
                    "trading_partner_id": partner_id,
                },
            )
        )
    return Result.ok(None)


async def validate_inbound_route_references(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    *,
    trading_partner_id: str,
    partner_account_id: str | None = None,
    as2_connection_id: str | None,
    sftp_connection_id: str | None,
    webhook_id: str | None,
) -> Result[None, EdiError]:
    """Verify every referenced partner/account/connection/webhook target exists and belongs to `tenant_id`."""
    if not trading_partner_id.strip():
        return Result.fail(
            EdiValidationError.with_message("InboundRoute requires a valid trading_partner_id.")
        )
    partner = await uow.trading_partners.get_by_id(tenant_id, trading_partner_id)
    if partner is None:
        return Result.fail(TradingPartnerNotFoundEdiError.for_id(trading_partner_id, tenant_id))

    acct_res = await _validate_partner_owned_account(
        uow,
        tenant_id,
        partner.id,
        partner_account_id,
    )
    if acct_res.is_err:
        return acct_res

    if as2_connection_id:
        as2_conn = await uow.as2_connections.get_by_id(tenant_id, as2_connection_id)
        if as2_conn is None:
            return Result.fail(As2ConnectionNotFoundEdiError.for_id(as2_connection_id, tenant_id))

    if sftp_connection_id:
        sftp_conn = await uow.sftp_connections.get_by_id(tenant_id, sftp_connection_id)
        if sftp_conn is None:
            return Result.fail(SftpConnectionNotFoundEdiError.for_id(sftp_connection_id, tenant_id))

    return await _validate_webhook_owned_by_tenant(uow, tenant_id, webhook_id)


async def _validate_partner_owned_as2_connection(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    partner_id: str,
    as2_connection_id: str | None,
) -> Result[None, EdiError]:
    if not as2_connection_id:
        return Result.ok(None)
    as2_conn = await uow.as2_connections.get_by_id(tenant_id, as2_connection_id)
    if as2_conn is None:
        return Result.fail(As2ConnectionNotFoundEdiError.for_id(as2_connection_id, tenant_id))
    if as2_conn.trading_partner_id != partner_id:
        return Result.fail(
            EdiValidationError.with_message(
                f"AS2 connection '{as2_connection_id}' does not belong to trading partner '{partner_id}'.",
                details={"as2_connection_id": as2_connection_id, "trading_partner_id": partner_id},
            )
        )
    return Result.ok(None)


async def _validate_partner_owned_sftp_connection(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    partner_id: str,
    sftp_connection_id: str | None,
) -> Result[None, EdiError]:
    if not sftp_connection_id:
        return Result.ok(None)
    sftp_conn = await uow.sftp_connections.get_by_id(tenant_id, sftp_connection_id)
    if sftp_conn is None:
        return Result.fail(SftpConnectionNotFoundEdiError.for_id(sftp_connection_id, tenant_id))
    if sftp_conn.trading_partner_id != partner_id:
        return Result.fail(
            EdiValidationError.with_message(
                f"SFTP connection '{sftp_connection_id}' does not belong to trading partner '{partner_id}'.",
                details={
                    "sftp_connection_id": sftp_connection_id,
                    "trading_partner_id": partner_id,
                },
            )
        )
    return Result.ok(None)


async def _validate_partner_owned_envelope(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    partner_id: str,
    edi_envelope_id: str | None,
) -> Result[None, EdiError]:
    if not edi_envelope_id:
        return Result.ok(None)
    envelope = await uow.edi_envelopes.get_by_id(tenant_id, edi_envelope_id)
    if envelope is None:
        return Result.fail(EnvelopeNotFoundEdiError.for_id(edi_envelope_id, tenant_id))
    if envelope.trading_partner_id != partner_id:
        return Result.fail(
            EdiValidationError.with_message(
                f"EDI envelope '{edi_envelope_id}' does not belong to trading partner '{partner_id}'.",
                details={"edi_envelope_id": edi_envelope_id, "trading_partner_id": partner_id},
            )
        )
    return Result.ok(None)


async def validate_outbound_route_references(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    *,
    trading_partner_id: str,
    partner_account_id: str | None = None,
    edi_envelope_id: str | None,
    as2_connection_id: str | None,
    sftp_connection_id: str | None,
) -> Result[None, EdiError]:
    """Verify partner, account, envelope, and AS2/SFTP connection belong to `tenant_id` and `trading_partner_id`."""
    if not trading_partner_id.strip():
        return Result.fail(
            EdiValidationError.with_message("OutboundRoute requires a valid trading_partner_id.")
        )
    partner = await uow.trading_partners.get_by_id(tenant_id, trading_partner_id)
    if partner is None:
        return Result.fail(TradingPartnerNotFoundEdiError.for_id(trading_partner_id, tenant_id))

    acct_res = await _validate_partner_owned_account(uow, tenant_id, partner.id, partner_account_id)
    if acct_res.is_err:
        return acct_res

    as2_res = await _validate_partner_owned_as2_connection(
        uow, tenant_id, partner.id, as2_connection_id
    )
    if as2_res.is_err:
        return as2_res

    sftp_res = await _validate_partner_owned_sftp_connection(
        uow, tenant_id, partner.id, sftp_connection_id
    )
    if sftp_res.is_err:
        return sftp_res

    return await _validate_partner_owned_envelope(uow, tenant_id, partner.id, edi_envelope_id)
