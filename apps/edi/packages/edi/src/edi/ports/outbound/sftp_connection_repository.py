"""Repository Port for SftpConnection aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.partner.sftp.connection import SftpConnection

__all__ = ["SftpConnectionRepositoryPort"]


class SftpConnectionRepositoryPort(Protocol):
    async def save(self, connection: SftpConnection) -> None: ...

    async def get_by_id(self, tenant_id: str, connection_id: str) -> SftpConnection | None: ...

    async def list_connections(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[SftpConnection]: ...

    async def delete(self, connection: SftpConnection) -> None: ...

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool: ...
