"""Immutable lineage lookup index and batch loader for EDI replay chains."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

MAX_ANCESTOR_HOPS = 10
MAX_LINEAGE_ATTEMPTS = 100


@dataclass(frozen=True, kw_only=True)
class EdiLineageIndex:
    """Truly immutable in-memory index of EDI stage records grouped by trace_id."""

    messages_by_trace: Mapping[str, EdiMessage]
    jsons_by_trace: Mapping[str, tuple[EdiJson, ...]]
    business_jsons_by_trace: Mapping[str, tuple[BusinessJson, ...]]

    @classmethod
    def build(
        cls,
        *,
        messages: Sequence[EdiMessage],
        jsons: Sequence[EdiJson],
        business_jsons: Sequence[BusinessJson] = (),
        direction: EdiDirection | None = None,
    ) -> EdiLineageIndex:
        messages_by_trace: dict[str, EdiMessage] = {}
        for msg in messages:
            if direction is not None and msg.direction != direction:
                continue
            messages_by_trace[msg.trace_id] = msg

        grouped_jsons: dict[str, list[EdiJson]] = {}
        seen_json_ids: set[str] = set()
        for record in jsons:
            if direction is not None and record.direction != direction:
                continue
            if record.id in seen_json_ids:
                continue
            seen_json_ids.add(record.id)
            grouped_jsons.setdefault(record.trace_id, []).append(record)

        grouped_business_jsons: dict[str, list[BusinessJson]] = {}
        seen_business_ids: set[str] = set()
        for biz_record in business_jsons:
            if direction is not None and biz_record.direction != direction:
                continue
            if biz_record.id in seen_business_ids:
                continue
            seen_business_ids.add(biz_record.id)
            grouped_business_jsons.setdefault(biz_record.trace_id, []).append(biz_record)

        return cls(
            messages_by_trace=MappingProxyType(messages_by_trace),
            jsons_by_trace=MappingProxyType(
                {tid: tuple(items) for tid, items in grouped_jsons.items()}
            ),
            business_jsons_by_trace=MappingProxyType(
                {tid: tuple(items) for tid, items in grouped_business_jsons.items()}
            ),
        )

    def message_for(self, trace_id: str) -> EdiMessage | None:
        return self.messages_by_trace.get(trace_id)

    def jsons_for(self, trace_id: str) -> tuple[EdiJson, ...]:
        return self.jsons_by_trace.get(trace_id, ())

    def business_jsons_for(self, trace_id: str) -> tuple[BusinessJson, ...]:
        return self.business_jsons_by_trace.get(trace_id, ())

    def resolve_upstream_message(
        self,
        *,
        own_msg: EdiMessage | None,
        own_jsons: Sequence[EdiJson],
        own_business_jsons: Sequence[BusinessJson] = (),
        orig_trace_id: str | None,
    ) -> EdiMessage | None:
        if own_msg is not None:
            return own_msg
        if not own_jsons and not own_business_jsons:
            return None
        direction = own_jsons[0].direction if own_jsons else own_business_jsons[0].direction
        if direction != EdiDirection.INBOUND:
            return None

        cursor = (
            own_jsons[0].parent_trace_id if own_jsons else own_business_jsons[0].parent_trace_id
        )
        visited: set[str] = set()
        for _ in range(MAX_ANCESTOR_HOPS):
            if not cursor or cursor in visited:
                break
            visited.add(cursor)
            parent_msg = self.messages_by_trace.get(cursor)
            if parent_msg is not None:
                return parent_msg
            parent_jsons = self.jsons_by_trace.get(cursor, ())
            if parent_jsons:
                cursor = parent_jsons[0].parent_trace_id
                continue
            parent_biz = self.business_jsons_by_trace.get(cursor, ())
            cursor = parent_biz[0].parent_trace_id if parent_biz else None

        return self.messages_by_trace.get(orig_trace_id) if orig_trace_id else None

    def resolve_upstream_jsons(
        self,
        *,
        own_msg: EdiMessage | None,
        own_jsons: Sequence[EdiJson],
        orig_trace_id: str | None,
    ) -> tuple[EdiJson, ...]:
        if own_jsons:
            return tuple(own_jsons)
        if own_msg is None:
            return ()

        cursor = own_msg.parent_trace_id
        visited: set[str] = set()
        for _ in range(MAX_ANCESTOR_HOPS):
            if not cursor or cursor in visited:
                break
            visited.add(cursor)
            parent_jsons = self.jsons_by_trace.get(cursor, ())
            if parent_jsons:
                return parent_jsons
            parent_msg = self.messages_by_trace.get(cursor)
            cursor = parent_msg.parent_trace_id if parent_msg else None

        return self.jsons_by_trace.get(orig_trace_id, ()) if orig_trace_id else ()

    def resolve_upstream_business_jsons(
        self,
        *,
        own_msg: EdiMessage | None,
        own_business_jsons: Sequence[BusinessJson],
        orig_trace_id: str | None,
    ) -> tuple[BusinessJson, ...]:
        if own_business_jsons:
            return tuple(own_business_jsons)
        if own_msg is None:
            return ()

        cursor = own_msg.parent_trace_id
        visited: set[str] = set()
        for _ in range(MAX_ANCESTOR_HOPS):
            if not cursor or cursor in visited:
                break
            visited.add(cursor)
            parent_biz = self.business_jsons_by_trace.get(cursor, ())
            if parent_biz:
                return parent_biz
            parent_msg = self.messages_by_trace.get(cursor)
            cursor = parent_msg.parent_trace_id if parent_msg else None

        return self.business_jsons_by_trace.get(orig_trace_id, ()) if orig_trace_id else ()


@dataclass(frozen=True, kw_only=True)
class EdiLineageLoadResult:
    """Batch-loaded lineage index with explicit truncation signal."""

    index: EdiLineageIndex
    limit_reached: bool


async def load_edi_lineage_index(
    uow: DataPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    original_trace_id: str,
    direction: EdiDirection,
    limit: int = MAX_LINEAGE_ATTEMPTS,
) -> EdiLineageLoadResult:
    """Batch-loads all metadata-only stage records in a lineage chain (including root)."""
    lineage_msgs = await uow.edi_messages.list_by_original_trace_id(
        tenant_id, original_trace_id, direction, limit=limit
    )
    lineage_jsons = await uow.edi_jsons.list_by_original_trace_id(
        tenant_id, original_trace_id, direction, limit=limit
    )
    lineage_business_jsons = await uow.business_jsons.list_by_original_trace_id(
        tenant_id, original_trace_id, direction, limit=limit
    )
    limit_reached = (
        len(lineage_msgs) >= limit
        or len(lineage_jsons) >= limit
        or len(lineage_business_jsons) >= limit
    )

    return EdiLineageLoadResult(
        index=EdiLineageIndex.build(
            messages=lineage_msgs,
            jsons=lineage_jsons,
            business_jsons=lineage_business_jsons,
            direction=direction,
        ),
        limit_reached=limit_reached,
    )


__all__ = [
    "MAX_ANCESTOR_HOPS",
    "MAX_LINEAGE_ATTEMPTS",
    "EdiLineageIndex",
    "EdiLineageLoadResult",
    "load_edi_lineage_index",
]
