from typing import Protocol

from seedwork.domain.exceptions import Result

from identity.domain.exceptions import IdentityError
from identity.domain.identity_context import TokenClaims


class TokenVerifierPort(Protocol):
    async def verify(self, token: str) -> Result[TokenClaims, IdentityError]:
        raise NotImplementedError


__all__ = ["TokenVerifierPort"]
