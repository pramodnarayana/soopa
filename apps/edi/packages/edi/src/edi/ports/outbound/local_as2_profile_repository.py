"""Repository Port for tenant-owned LocalAs2Profile aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment

__all__ = ["LocalAs2ProfileRepositoryPort"]


class LocalAs2ProfileRepositoryPort(Protocol):
    async def save(self, profile: LocalAs2Profile) -> None: ...

    async def get_by_id(self, tenant_id: str, profile_id: str) -> LocalAs2Profile | None: ...

    async def get_by_as2_id(self, tenant_id: str, as2_id: str) -> LocalAs2Profile | None: ...

    async def get_default(
        self,
        tenant_id: str,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
    ) -> LocalAs2Profile | None: ...

    async def list_profiles(self, tenant_id: str) -> Sequence[LocalAs2Profile]: ...

    async def delete(self, profile: LocalAs2Profile) -> None: ...

    async def is_referenced_by_connections(self, tenant_id: str, profile_id: str) -> bool: ...
