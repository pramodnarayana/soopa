"""Background scheduled pull-sync poller and stale-run watchdog loop for `ip-dp-jobs-worker`."""

from __future__ import annotations

import asyncio
import contextlib

import structlog
from ip.engine.application.use_cases.ingestion.dispatch_due_scheduled_syncs_use_case import (
    DispatchDueScheduledSyncsCommand,
    DispatchDueScheduledSyncsUseCase,
)

logger = structlog.get_logger(__name__)


class IpScheduledSyncLoop:
    """Periodic background loop invoking `DispatchDueScheduledSyncsUseCase` across all tenants."""

    def __init__(
        self,
        *,
        use_case: DispatchDueScheduledSyncsUseCase,
        poll_interval_seconds: float = 10.0,
        pending_timeout_seconds: int = 300,
        running_timeout_seconds: int = 900,
    ) -> None:
        self._use_case = use_case
        self._poll_interval_seconds = max(1.0, poll_interval_seconds)
        self._pending_timeout_seconds = max(30, pending_timeout_seconds)
        self._running_timeout_seconds = max(60, running_timeout_seconds)
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[object] | None = None

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="ip-scheduled-sync-poller")
        logger.info(
            "ip_scheduled_sync_loop_started",
            poll_interval_seconds=self._poll_interval_seconds,
        )

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except TimeoutError:
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("ip_scheduled_sync_loop_stopped")

    def background_tasks(self) -> list[asyncio.Task[object]]:
        return [self._task] if self._task is not None else []

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                summary = await self._use_case.execute(
                    DispatchDueScheduledSyncsCommand(
                        pending_timeout_seconds=self._pending_timeout_seconds,
                        running_timeout_seconds=self._running_timeout_seconds,
                    )
                )
                if summary.dispatched_count > 0 or summary.timed_out_count > 0:
                    logger.info(
                        "ip_scheduled_sync_poll_completed",
                        tenants_scanned=summary.tenants_scanned,
                        dispatched_count=summary.dispatched_count,
                        timed_out_count=summary.timed_out_count,
                        skipped_active_count=summary.skipped_active_count,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception(
                    "ip_scheduled_sync_poll_failed",
                    error=str(exc),
                )

            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self._poll_interval_seconds,
                )


__all__ = ["IpScheduledSyncLoop"]
