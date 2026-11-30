from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from identity.domain.authentication_strategy import AuthenticationStrategyPort
from identity.domain.exceptions import IdentityError
from identity.domain.identity_context import M2M_API_KEY_PREFIX, IdentityContext
from identity.ports.outbound.api_token_repository_port import ApiTokenRepositoryPort
from seedwork.domain.exceptions import Result

from ucp.application.use_cases.api_key_authenticator import authenticate_api_key


class ApiKeyStrategy(AuthenticationStrategyPort):
    """
    Authentication strategy for Machine-to-Machine (M2M) API Keys.
    """

    def __init__(
        self, token_repo_factory: Callable[[], AbstractAsyncContextManager[ApiTokenRepositoryPort]]
    ):
        self.token_repo_factory = token_repo_factory

    def can_handle(self, token: str) -> bool:
        return token.startswith(M2M_API_KEY_PREFIX)

    async def authenticate(self, token: str) -> Result[IdentityContext, IdentityError]:
        async with self.token_repo_factory() as token_repo:
            return await authenticate_api_key(token, token_repo)
