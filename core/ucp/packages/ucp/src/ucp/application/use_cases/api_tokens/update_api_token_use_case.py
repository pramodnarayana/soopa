from __future__ import annotations

from dataclasses import dataclass

import structlog
from identity.domain.api_token import ApiToken
from seedwork.domain.exceptions import Result

from ucp.application.use_cases._identity_error_translator import translate_identity_error
from ucp.application.use_cases.api_tokens._scope_grant_policy import authorize_api_token_scopes
from ucp.domain.exceptions import TokenNotFoundUcpError, UcpError
from ucp.ports.outbound.uow_port import UcpUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateApiTokenCommand:
    name: str | None = None
    active: bool | None = None
    scopes: tuple[str, ...] | None = None
    caller_capabilities: frozenset[str] = frozenset()
    is_admin_caller: bool = False
    caller_user_id: str | None = None


class UpdateApiTokenUseCase:
    def __init__(self, uow: UcpUnitOfWorkPort) -> None:
        self.uow = uow

    @staticmethod
    def _apply_mutations(
        token: ApiToken,
        command: UpdateApiTokenCommand,
        authorized_scopes: tuple[str, ...] | None,
        bound_logger: structlog.stdlib.BoundLogger,
    ) -> Result[ApiToken, UcpError]:
        if command.name is not None:
            rename_res = token.rename(command.name)
            if rename_res.is_err:
                err = rename_res.unwrap_err()
                bound_logger.error(
                    "api_token_update.rename_failed",
                    code=err.code.value,
                    reason=err.message,
                )
                return Result.fail(translate_identity_error(err))

        if authorized_scopes is not None:
            scopes_res = token.update_scopes(authorized_scopes)
            if scopes_res.is_err:
                err = scopes_res.unwrap_err()
                bound_logger.error(
                    "api_token_update.scopes_failed",
                    code=err.code.value,
                    reason=err.message,
                )
                return Result.fail(translate_identity_error(err))

        if command.active is not None:
            transition = (
                token.activate()
                if command.active
                else (token.revoke() if token.active else Result.ok(token))
            )
            if transition.is_err:
                err = transition.unwrap_err()
                event = (
                    "api_token_update.activate_failed"
                    if command.active
                    else "api_token_update.revoke_failed"
                )
                bound_logger.error(event, code=err.code.value, reason=err.message)
                return Result.fail(translate_identity_error(err))

        return Result.ok(token)

    async def execute(
        self, token_id: str, tenant_id: str, command: UpdateApiTokenCommand
    ) -> Result[ApiToken, UcpError]:
        bound_logger = logger.bind(tenant_id=tenant_id, token_id=token_id)
        bound_logger.info("api_token_update.started")

        async with self.uow:
            token = await self.uow.api_token_repo.get_by_id(token_id, tenant_id)
            if token is None:
                bound_logger.error("api_token_update.not_found")
                return Result.fail(TokenNotFoundUcpError.for_id(token_id))

            authorized_scopes: tuple[str, ...] | None = None
            if command.scopes is not None:
                scopes_policy_res = await authorize_api_token_scopes(
                    self.uow,
                    tenant_id=tenant_id,
                    requested_scopes=command.scopes,
                    caller_capabilities=command.caller_capabilities,
                    is_admin_caller=command.is_admin_caller,
                    caller_user_id=command.caller_user_id,
                )
                if scopes_policy_res.is_err:
                    policy_err = scopes_policy_res.unwrap_err()
                    bound_logger.error(
                        "api_token_update.scope_policy_denied",
                        code=policy_err.code.value,
                        reason=policy_err.message,
                    )
                    return Result.fail(policy_err)
                authorized_scopes = scopes_policy_res.unwrap()

            mutation_res = self._apply_mutations(token, command, authorized_scopes, bound_logger)
            if mutation_res.is_err:
                return mutation_res

            saved = await self.uow.api_token_repo.save(token)
            await self.uow.commit()

        bound_logger.info("api_token_update.completed", active=saved.active)
        return Result.ok(saved)
