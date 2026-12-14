"""Bounded multi-hop ancestor resolution helpers for stage replay and delivery."""

from __future__ import annotations

from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.record_base import EdiRecordBase
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

MAX_STAGE_ANCESTOR_HOPS = 12

__all__ = [
    "MAX_STAGE_ANCESTOR_HOPS",
    "flush_anchor_trace_events",
    "resolve_stage_business_jsons",
    "resolve_stage_edi_jsons",
    "resolve_stage_edi_message",
]


async def flush_anchor_trace_events(uow: DataPlaneUnitOfWorkPort, anchor: EdiRecordBase) -> None:
    """Persist parent-side trace events using the repository matching `anchor`."""
    if isinstance(anchor, EdiMessage):
        await uow.edi_messages.flush_events(anchor)
    elif isinstance(anchor, EdiJson):
        await uow.edi_jsons.flush_events(anchor)
    elif isinstance(anchor, BusinessJson):
        await uow.business_jsons.flush_events(anchor)


async def _step_to_next_ancestor(
    uow: DataPlaneUnitOfWorkPort,
    cursor: str,
    *,
    tenant_id: str | None,
    own_message: EdiMessage | None = None,
) -> tuple[EdiRecordBase | None, str | None]:
    """Resolve an anchor record on `cursor` (if any) and the next `parent_trace_id` hop."""
    msg = (
        own_message
        if own_message is not None and own_message.trace_id == cursor
        else await uow.edi_messages.get_edi_message(cursor, tenant_id=tenant_id)
    )
    if msg is not None:
        return msg, msg.parent_trace_id or msg.original_trace_id

    edi_rows = await uow.edi_jsons.get_edi_jsons_by_trace_id(cursor, tenant_id=tenant_id)
    if edi_rows:
        return edi_rows[0], edi_rows[0].parent_trace_id or edi_rows[0].original_trace_id

    biz_rows = await uow.business_jsons.get_by_trace_id(cursor, tenant_id=tenant_id)
    if biz_rows:
        return biz_rows[0], biz_rows[0].parent_trace_id or biz_rows[0].original_trace_id

    return None, None


async def resolve_stage_edi_message(
    uow: DataPlaneUnitOfWorkPort,
    trace_id: str,
    *,
    tenant_id: str | None = None,
) -> tuple[EdiMessage | None, EdiRecordBase | None]:
    """Walk upstream lineage up to `MAX_STAGE_ANCESTOR_HOPS` to find an `EdiMessage` + clicked anchor."""
    anchor_on_clicked: EdiRecordBase | None = None
    visited: set[str] = set()
    cursor: str | None = trace_id

    for hop in range(MAX_STAGE_ANCESTOR_HOPS):
        if not cursor or cursor in visited:
            break
        visited.add(cursor)
        msg = await uow.edi_messages.get_edi_message(cursor, tenant_id=tenant_id)
        if msg is not None:
            if hop == 0:
                anchor_on_clicked = msg
            return msg, anchor_on_clicked
        record, next_cursor = await _step_to_next_ancestor(uow, cursor, tenant_id=tenant_id)
        if hop == 0:
            anchor_on_clicked = record
        cursor = next_cursor if next_cursor and next_cursor != cursor else None

    return None, anchor_on_clicked


async def resolve_stage_edi_jsons(
    uow: DataPlaneUnitOfWorkPort,
    trace_id: str,
    *,
    tenant_id: str | None = None,
) -> tuple[list[EdiJson], EdiRecordBase | None]:
    """Walk upstream lineage up to `MAX_STAGE_ANCESTOR_HOPS` to find `EdiJson` batch + clicked anchor."""
    anchor_on_clicked: EdiRecordBase | None = None
    visited: set[str] = set()
    cursor: str | None = trace_id

    for hop in range(MAX_STAGE_ANCESTOR_HOPS):
        if not cursor or cursor in visited:
            break
        visited.add(cursor)
        rows = await uow.edi_jsons.get_edi_jsons_by_trace_id(cursor, tenant_id=tenant_id)
        if rows:
            sorted_rows = sorted(rows, key=lambda r: (r.doc_index, r.created_at))
            if hop == 0:
                anchor_on_clicked = sorted_rows[0]
            return sorted_rows, anchor_on_clicked
        record, next_cursor = await _step_to_next_ancestor(uow, cursor, tenant_id=tenant_id)
        if hop == 0:
            anchor_on_clicked = record
        cursor = next_cursor if next_cursor and next_cursor != cursor else None

    return [], anchor_on_clicked


async def resolve_stage_business_jsons(
    uow: DataPlaneUnitOfWorkPort,
    trace_id: str,
    *,
    tenant_id: str | None = None,
) -> tuple[list[BusinessJson], EdiRecordBase | None]:
    """Walk upstream lineage up to `MAX_STAGE_ANCESTOR_HOPS` to find `BusinessJson` batch + clicked anchor."""
    anchor_on_clicked: EdiRecordBase | None = None
    visited: set[str] = set()
    cursor: str | None = trace_id

    for hop in range(MAX_STAGE_ANCESTOR_HOPS):
        if not cursor or cursor in visited:
            break
        visited.add(cursor)
        rows = await uow.business_jsons.get_by_trace_id(cursor, tenant_id=tenant_id)
        if rows:
            sorted_rows = sorted(rows, key=lambda r: (r.doc_index, r.created_at))
            if hop == 0:
                anchor_on_clicked = sorted_rows[0]
            return sorted_rows, anchor_on_clicked
        record, next_cursor = await _step_to_next_ancestor(uow, cursor, tenant_id=tenant_id)
        if hop == 0:
            anchor_on_clicked = record
        cursor = next_cursor if next_cursor and next_cursor != cursor else None

    return [], anchor_on_clicked
