"""Shared persistence helper for PartnerAccount write Use Cases."""

from __future__ import annotations

from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    PartnerAccountAlreadyExistsEdiError,
)
from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort


async def save_partner_account_checked(
    uow: ControlPlaneUnitOfWorkPort,
    tenant_id: str,
    account: PartnerAccount,
) -> Result[PartnerAccount, EdiError]:
    """Enforce deterministic tenant-wide account_id uniqueness before saving, with DB race guard."""
    existing_by_acct = await uow.partner_accounts.get_by_account_id(tenant_id, account.account_id)
    if existing_by_acct is not None and existing_by_acct.id != account.id:
        return Result.fail(
            PartnerAccountAlreadyExistsEdiError.for_account_id(account.account_id, tenant_id)
        )

    try:
        await uow.partner_accounts.save(account)
    except DuplicateEntityError:
        return Result.fail(
            PartnerAccountAlreadyExistsEdiError.for_account_id(account.account_id, tenant_id)
        )
    return Result.ok(account)
