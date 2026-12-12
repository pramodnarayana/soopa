"""Unit tests for IpScheduledSyncLoop lifecycle and scheduled failure backoff math."""

from __future__ import annotations

import asyncio
from typing import cast

import pytest
from ip.engine.adapters.inbound.workers.ip_scheduled_sync_loop import IpScheduledSyncLoop
from ip.engine.application.use_cases.ingestion.dispatch_due_scheduled_syncs_use_case import (
    DispatchDueScheduledSyncsCommand,
    DispatchDueScheduledSyncsResultDTO,
    DispatchDueScheduledSyncsUseCase,
    compute_effective_interval_seconds,
)


class _StubDispatchUseCase:
    def __init__(self, *, fail_first: bool = False) -> None:
        self.calls: list[DispatchDueScheduledSyncsCommand] = []
        self._fail_first = fail_first
        self.called_event = asyncio.Event()

    async def execute(
        self, command: DispatchDueScheduledSyncsCommand
    ) -> DispatchDueScheduledSyncsResultDTO:
        self.calls.append(command)
        self.called_event.set()
        if self._fail_first and len(self.calls) == 1:
            raise RuntimeError("transient poll failure")
        return DispatchDueScheduledSyncsResultDTO(tenants_scanned=1, dispatched_count=1)


def test_compute_effective_interval_seconds_never_clamps_daily_schedule_down() -> None:
    daily_seconds = 86_400
    assert compute_effective_interval_seconds(daily_seconds, 0) == daily_seconds
    assert compute_effective_interval_seconds(daily_seconds, 1) == daily_seconds * 2
    assert compute_effective_interval_seconds(daily_seconds, 5) == daily_seconds * 4


@pytest.mark.asyncio
async def test_ip_scheduled_sync_loop_starts_executes_stops_cleanly() -> None:
    stub = _StubDispatchUseCase()
    loop = IpScheduledSyncLoop(
        use_case=cast(DispatchDueScheduledSyncsUseCase, stub),
        poll_interval_seconds=1.0,
    )
    loop.start()
    assert len(loop.background_tasks()) == 1
    await asyncio.wait_for(stub.called_event.wait(), timeout=2.0)
    await loop.stop()

    assert len(stub.calls) >= 1
    assert loop.background_tasks() == []


@pytest.mark.asyncio
async def test_ip_scheduled_sync_loop_survives_use_case_exception() -> None:
    stub = _StubDispatchUseCase(fail_first=True)
    loop = IpScheduledSyncLoop(
        use_case=cast(DispatchDueScheduledSyncsUseCase, stub),
        poll_interval_seconds=1.0,
    )
    loop.start()
    await asyncio.wait_for(stub.called_event.wait(), timeout=2.0)
    await loop.stop()

    assert len(stub.calls) >= 1
    assert loop.background_tasks() == []
