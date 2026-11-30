"""Use Case for updating an existing tenant-owned Local AS2 Profile."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.domain.exceptions import (
    EdiError,
    LocalAs2ProfileAlreadyExistsEdiError,
    LocalAs2ProfileNotFoundEdiError,
)
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateLocalAs2ProfileCmd:
    name: str | UnsetType = UNSET
    as2_id: str | UnsetType = UNSET
    is_default: bool | UnsetType = UNSET
    active: bool | UnsetType = UNSET


class UpdateLocalAs2ProfileUseCase:
    """Updates editable metadata (including human-readable AS2 ID) on a LocalAs2Profile."""

    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        profile_id: str,
        cmd: UpdateLocalAs2ProfileCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiError]:
        profile = await self._uow.local_as2_profiles.get_by_id(tenant_id, profile_id)
        if profile is None:
            return Result.fail(LocalAs2ProfileNotFoundEdiError.for_id(profile_id, tenant_id))

        if not isinstance(cmd.as2_id, UnsetType) and cmd.as2_id.strip() != profile.as2_id:
            conflict = await self._uow.local_as2_profiles.get_by_as2_id(
                tenant_id, cmd.as2_id.strip()
            )
            if conflict is not None and conflict.id != profile.id:
                return Result.fail(
                    LocalAs2ProfileAlreadyExistsEdiError.for_as2_id(cmd.as2_id.strip(), tenant_id)
                )

        if cmd.is_default is True and not profile.is_default:
            prev_default = await self._uow.local_as2_profiles.get_default(
                tenant_id, environment=profile.environment
            )
            if prev_default is not None and prev_default.id != profile.id:
                demote_res = prev_default.update(is_default=False)
                if demote_res.is_ok:
                    await self._uow.local_as2_profiles.save(prev_default)

        upd_res = profile.update(
            name=cmd.name,
            as2_id=cmd.as2_id,
            is_default=cmd.is_default,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            return Result.fail(upd_res.unwrap_err())

        try:
            await self._uow.local_as2_profiles.save(profile)
        except DuplicateEntityError:
            return Result.fail(
                LocalAs2ProfileAlreadyExistsEdiError.for_as2_id(profile.as2_id, tenant_id)
            )

        logger.info(
            "local_as2_profile_updated",
            tenant_id=tenant_id,
            profile_id=profile.id,
            as2_id=profile.as2_id,
        )
        return Result.ok(profile)
