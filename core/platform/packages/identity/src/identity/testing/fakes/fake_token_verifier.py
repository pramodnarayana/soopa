from seedwork.domain.exceptions import Result

from identity.domain.exceptions import IdentityError, IdentityErrorCode
from identity.domain.identity_context import TokenClaims
from identity.ports.outbound.token_verifier_port import TokenVerifierPort


class FakeTokenVerifier(TokenVerifierPort):
    """In-Memory fake for TokenVerifierPort."""

    def __init__(self) -> None:
        self.tokens: dict[str, TokenClaims] = {}
        self.should_return_format_error: bool = False
        self.verified_calls: list[str] = []

    def given_valid_token(self, token: str, claims: TokenClaims) -> None:
        """Pre-configure the fake with a valid token."""
        self.tokens[token] = claims

    def given_invalid_format_error(self) -> None:
        """Configure the fake to return an INVALID_TOKEN Result for testing bad signatures."""
        self.should_return_format_error = True

    async def verify(self, token: str) -> Result[TokenClaims, IdentityError]:
        self.verified_calls.append(token)

        if self.should_return_format_error:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.INVALID_TOKEN,
                    message="Invalid token format or signature",
                )
            )

        if token not in self.tokens:
            return Result.fail(
                IdentityError(
                    code=IdentityErrorCode.INVALID_TOKEN,
                    message="Signature has expired or token is invalid",
                )
            )

        return Result.ok(self.tokens[token])
