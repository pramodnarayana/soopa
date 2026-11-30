from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from fastapi import Depends, Header, HTTPException, status
from seedwork.domain.exceptions import Result

from identity.application.authenticate_use_case import (
    AuthenticateCommand,
    authenticate_bearer_token,
)
from identity.domain.exceptions import IdentityError
from identity.domain.identity_context import IdentityContext
from identity.ports.outbound.token_verifier_port import TokenVerifierPort


@runtime_checkable
class _HeadersProtocol(Protocol):
    def get(self, key: str) -> str | None: ...


@runtime_checkable
class _IdentityStateProtocol(Protocol):
    identity: IdentityContext | None


@runtime_checkable
class _RequestLike(Protocol):
    """Structural protocol for the minimal request interface used by attach_identity_to_request.

    Using a Protocol instead of the concrete FastAPI Request type allows this
    function to be tested with lightweight fakes without coupling the domain
    adapter layer to the FastAPI framework.
    """

    headers: _HeadersProtocol
    state: _IdentityStateProtocol


def identity_dependency(
    token_verifier: TokenVerifierPort,
) -> Callable[[str | None], Awaitable[IdentityContext]]:
    async def dependency(authorization: str | None = Header(default=None)) -> IdentityContext:
        command = AuthenticateCommand(authorization_header=authorization)
        result = await authenticate_bearer_token(command, token_verifier)
        if result.is_err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=result.unwrap_err().message,
            )
        return result.unwrap()

    return dependency


def require_identity(token_verifier: TokenVerifierPort) -> object:
    return Depends(identity_dependency(token_verifier))


async def attach_identity_to_request(
    request: _RequestLike, token_verifier: TokenVerifierPort
) -> Result[IdentityContext, IdentityError]:
    """Attach an authenticated IdentityContext to request.state.identity on success.

    Accepts any object satisfying _RequestLike, including the real FastAPI
    Request and lightweight test fakes.
    """
    authorization = request.headers.get("authorization")
    command = AuthenticateCommand(authorization_header=authorization)
    result = await authenticate_bearer_token(command, token_verifier)
    if result.is_ok:
        request.state.identity = result.unwrap()
    return result
