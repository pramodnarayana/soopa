"""Repository Port for bilateral As2Connection aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile

__all__ = ["As2ConnectionRepositoryPort"]


class As2ConnectionRepositoryPort(Protocol):
    async def save(self, connection: As2Connection) -> None: ...

    async def get_by_id(self, tenant_id: str, connection_id: str) -> As2Connection | None: ...

    async def get_by_as2_headers(
        self,
        *,
        tenant_id: str,
        local_as2_id: str,
        remote_as2_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None: ...

    async def get_with_local_profile(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None: ...

    async def list_connections(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[As2Connection]: ...

    async def delete(self, connection: As2Connection) -> None: ...

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool: ...
