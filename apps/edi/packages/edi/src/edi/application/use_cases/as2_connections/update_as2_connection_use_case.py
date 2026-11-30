"""Use Case for updating an existing bilateral As2Connection aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.domain.exceptions import (
    As2ConnectionAlreadyExistsEdiError,
    As2ConnectionNotFoundEdiError,
    EdiError,
    LocalAs2ProfileNotFoundEdiError,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateAs2ConnectionCmd:
    name: str | UnsetType = UNSET
    local_profile_id: str | UnsetType = UNSET
    environment: PartnerEnvironment | UnsetType = UNSET
    remote_as2_id: str | UnsetType = UNSET
    remote_url: str | UnsetType = UNSET
    encryption_algorithm: str | UnsetType = UNSET
    signature_algorithm: str | UnsetType = UNSET
    mdn_mode: str | UnsetType = UNSET
    mdn_signing_algorithm: str | UnsetType = UNSET
    async_mdn_url: str | None | UnsetType = UNSET
    compression_enabled: bool | UnsetType = UNSET
    require_signed_inbound: bool | UnsetType = UNSET
    require_encrypted_inbound: bool | UnsetType = UNSET
    outbound_auth_vault_ref: str | None | UnsetType = UNSET
    active: bool | UnsetType = UNSET


class UpdateAs2ConnectionUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        connection_id: str,
        cmd: UpdateAs2ConnectionCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiError]:
        connection = await self._uow.as2_connections.get_by_id(tenant_id, connection_id)
        if connection is None:
            return Result.fail(As2ConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        if not isinstance(cmd.local_profile_id, UnsetType):
            profile = await self._uow.local_as2_profiles.get_by_id(tenant_id, cmd.local_profile_id)
            if profile is None:
                return Result.fail(
                    LocalAs2ProfileNotFoundEdiError.for_id(cmd.local_profile_id, tenant_id)
                )

        upd_res = connection.update(
            name=cmd.name,
            local_profile_id=cmd.local_profile_id,
            environment=cmd.environment,
            remote_as2_id=cmd.remote_as2_id,
            remote_url=cmd.remote_url,
            encryption_algorithm=cmd.encryption_algorithm,
            signature_algorithm=cmd.signature_algorithm,
            mdn_mode=cmd.mdn_mode,
            mdn_signing_algorithm=cmd.mdn_signing_algorithm,
            async_mdn_url=cmd.async_mdn_url,
            compression_enabled=cmd.compression_enabled,
            require_signed_inbound=cmd.require_signed_inbound,
            require_encrypted_inbound=cmd.require_encrypted_inbound,
            outbound_auth_vault_ref=cmd.outbound_auth_vault_ref,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            return Result.fail(upd_res.unwrap_err())

        try:
            await self._uow.as2_connections.save(connection)
        except DuplicateEntityError:
            return Result.fail(
                As2ConnectionAlreadyExistsEdiError.for_pair(
                    local_profile_id=connection.local_profile_id,
                    remote_as2_id=connection.remote_as2_id,
                    tenant_id=tenant_id,
                )
            )

        logger.info(
            "as2_connection_updated",
            tenant_id=tenant_id,
            as2_connection_id=connection.id,
        )
        return Result.ok(connection)
