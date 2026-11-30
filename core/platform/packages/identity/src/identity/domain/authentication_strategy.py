from abc import ABC, abstractmethod

from seedwork.domain.exceptions import Result

from identity.domain.exceptions import IdentityError
from identity.domain.identity_context import IdentityContext


class AuthenticationStrategyPort(ABC):
    """
    Interface for handling token authentication strategies in the perimeter middleware.
    Follows the Strategy Pattern (Open/Closed Principle) to allow supporting multiple
    token formats (JWT, M2M API Keys, etc.) without modifying the middleware.
    """

    @abstractmethod
    def can_handle(self, token: str) -> bool:
        """
        Evaluates whether this strategy can process the given token string.
        """

    @abstractmethod
    async def authenticate(self, token: str) -> Result[IdentityContext, IdentityError]:
        """
        Validates the token and returns a first-class Result containing either
        the normalized IdentityContext or a structured IdentityError.
        """
