"""Pure unit tests for EdiLineageIndex immutability, deduplication, and ancestor resolution."""

from __future__ import annotations

from datetime import UTC, datetime
from types import MappingProxyType

from edi.application.use_cases.trace._lineage_index import EdiLineageIndex
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus


def _make_msg(
    *,
    msg_id: str,
    trace_id: str,
    direction: EdiDirection = EdiDirection.INBOUND,
    parent_trace_id: str | None = None,
    original_trace_id: str | None = None,
) -> EdiMessage:
    now = datetime.now(UTC)
    return EdiMessage(
        id=msg_id,
        tenant_id="ten_1",
        trace_id=trace_id,
        parent_trace_id=parent_trace_id,
        original_trace_id=original_trace_id or trace_id,
        direction=direction,
        status=MessageStatus.TRANSFORMED,
        created_at=now,
        updated_at=now,
    )


def _make_json(
    *,
    json_id: str,
    trace_id: str,
    direction: EdiDirection = EdiDirection.INBOUND,
    parent_trace_id: str | None = None,
    original_trace_id: str | None = None,
) -> EdiJson:
    now = datetime.now(UTC)
    return EdiJson(
        id=json_id,
        tenant_id="ten_1",
        trace_id=trace_id,
        parent_trace_id=parent_trace_id,
        original_trace_id=original_trace_id or trace_id,
        direction=direction,
        status=MessageStatus.PENDING_DELIVERY,
        payload={"po": "100"},
        created_at=now,
        updated_at=now,
    )


def test_lineage_index_exposes_read_only_mapping_proxies() -> None:
    msg = _make_msg(msg_id="msg_1", trace_id="trc_1")
    doc = _make_json(json_id="jsn_1", trace_id="trc_1")
    index = EdiLineageIndex.build(messages=[msg], jsons=[doc])

    assert isinstance(index.messages_by_trace, MappingProxyType)
    assert isinstance(index.jsons_by_trace, MappingProxyType)


def test_lineage_index_deduplicates_jsons_by_id() -> None:
    doc_a = _make_json(json_id="jsn_1", trace_id="trc_1")
    doc_dup = _make_json(json_id="jsn_1", trace_id="trc_1")

    index = EdiLineageIndex.build(messages=[], jsons=[doc_a, doc_dup])

    assert index.jsons_for("trc_1") == (doc_a,)


def test_lineage_index_filters_records_by_direction() -> None:
    in_msg = _make_msg(msg_id="msg_in", trace_id="trc_1", direction=EdiDirection.INBOUND)
    out_msg = _make_msg(msg_id="msg_out", trace_id="trc_2", direction=EdiDirection.OUTBOUND)
    in_doc = _make_json(json_id="jsn_1", trace_id="trc_1", direction=EdiDirection.INBOUND)
    out_doc = _make_json(json_id="jsn_2", trace_id="trc_2", direction=EdiDirection.OUTBOUND)

    index = EdiLineageIndex.build(
        messages=[in_msg, out_msg],
        jsons=[in_doc, out_doc],
        direction=EdiDirection.INBOUND,
    )

    assert index.message_for("trc_1") is in_msg
    assert index.message_for("trc_2") is None
    assert index.jsons_for("trc_1") == (in_doc,)
    assert index.jsons_for("trc_2") == ()


def test_resolve_upstream_message_walks_multi_hop_parents_to_root() -> None:
    root_msg = _make_msg(msg_id="msg_root", trace_id="trc_root", original_trace_id="trc_root")
    hop1_json = _make_json(
        json_id="jsn_hop1",
        trace_id="trc_hop1",
        parent_trace_id="trc_root",
        original_trace_id="trc_root",
    )
    hop2_json = _make_json(
        json_id="jsn_hop2",
        trace_id="trc_hop2",
        parent_trace_id="trc_hop1",
        original_trace_id="trc_root",
    )
    index = EdiLineageIndex.build(messages=[root_msg], jsons=[hop1_json, hop2_json])

    resolved = index.resolve_upstream_message(
        own_msg=None,
        own_jsons=[hop2_json],
        orig_trace_id="trc_root",
    )
    assert resolved is root_msg


def test_resolve_upstream_jsons_terminates_safely_on_parent_cycle() -> None:
    msg_a = _make_msg(
        msg_id="msg_a",
        trace_id="trc_a",
        direction=EdiDirection.OUTBOUND,
        parent_trace_id="trc_b",
        original_trace_id="trc_root",
    )
    msg_b = _make_msg(
        msg_id="msg_b",
        trace_id="trc_b",
        direction=EdiDirection.OUTBOUND,
        parent_trace_id="trc_a",
        original_trace_id="trc_root",
    )
    root_json = _make_json(
        json_id="jsn_root",
        trace_id="trc_root",
        direction=EdiDirection.OUTBOUND,
        original_trace_id="trc_root",
    )
    index = EdiLineageIndex.build(messages=[msg_a, msg_b], jsons=[root_json])

    resolved = index.resolve_upstream_jsons(
        own_msg=msg_a,
        own_jsons=(),
        orig_trace_id="trc_root",
    )
    assert resolved == (root_json,)
