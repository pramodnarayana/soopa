from dataclasses import dataclass

from seedwork.domain.exceptions import Result

from identity.domain.exceptions import IdentityError, IdentityErrorCode
from identity.domain.identity_context import (
    IdentityContext,
    identity_context_from_claims,
)
from identity.ports.outbound.token_verifier_port import TokenVerifierPort


@dataclass(frozen=True)
class AuthenticateCommand:
    """Command to authenticate a user via bearer token."""

    authorization_header: str | None


async def authenticate_bearer_token(
    command: AuthenticateCommand,
    token_verifier: TokenVerifierPort,
) -> Result[IdentityContext, IdentityError]:
    """First-class Result-returning bearer token authentication (no exceptions for expected denials)."""
    if command.authorization_header is None:
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.MISSING_TOKEN,
                message="Missing bearer token.",
            )
        )

    parts = command.authorization_header.split(maxsplit=1)
    if not parts or parts[0].lower() != "bearer":
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.MISSING_TOKEN,
                message="Missing bearer token.",
            )
        )

    if len(parts) == 1 or not parts[1].strip():
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.MISSING_TOKEN,
                message="Empty bearer token.",
            )
        )

    token = parts[1].strip()
    verify_res = await token_verifier.verify(token)
    if verify_res.is_err:
        err = verify_res.unwrap_err()
        return Result.fail(
            IdentityError(
                code=err.code,
                message=f"Authentication failed: {err.message}",
                details=err.details,
            )
        )
    return Result.ok(identity_context_from_claims(verify_res.unwrap()))
