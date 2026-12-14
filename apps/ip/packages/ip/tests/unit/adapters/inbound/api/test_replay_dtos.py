"""Pure zero-mock unit tests for IP Replay HTTP DTO mappers."""

from __future__ import annotations

from ip.engine.adapters.inbound.api.dtos.replay_dtos import (
    map_bulk_replay_result_to_http,
    map_replay_result_to_http,
)
from ip.engine.application.use_cases.replay.bulk_replay_stage_use_case import (
    BulkReplayFailureItemDTO,
    BulkReplayStageResultDTO,
)
from ip.engine.application.use_cases.replay.replay_stage_use_case import (
    ReplayStage,
    ReplayStageResultDTO,
)
from ip.engine.domain.exceptions import IpErrorCode


def test_map_replay_result_to_http() -> None:
    replay_res = ReplayStageResultDTO(
        original_trace_id="ip_trc_root",
        parent_trace_id="ip_trc_root",
        new_trace_id="ip_trc_child",
        stage=ReplayStage.RETRY_INGEST,
        replay_count=1,
        correlation_id="ORD-100",
    )
    http_replay = map_replay_result_to_http(replay_res)
    assert http_replay.status == "ACCEPTED"
    assert http_replay.new_trace_id == "ip_trc_child"
    assert http_replay.stage == "RETRY_INGEST"


def test_map_bulk_replay_result_to_http() -> None:
    bulk_res = BulkReplayStageResultDTO(
        stage=ReplayStage.RETRY_INGEST,
        replayed_count=1,
        succeeded_trace_ids=("ip_trc_root",),
        new_trace_ids=("ip_trc_child",),
        failed_items=(
            BulkReplayFailureItemDTO(
                trace_id="ip_trc_missing",
                error_code=IpErrorCode.TRACE_NOT_FOUND,
                message="Trace not found",
            ),
        ),
    )
    http_bulk = map_bulk_replay_result_to_http(bulk_res)
    assert http_bulk.replayed_count == 1
    assert http_bulk.succeeded_trace_ids == ["ip_trc_root"]
    assert len(http_bulk.failed_items) == 1
    assert http_bulk.failed_items[0].error_code == "TRACE_NOT_FOUND"
