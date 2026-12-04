"""Multi-shard Layer-4 Stitch worker tick loop for IP."""

from __future__ import annotations

import asyncio
import contextlib
import socket

import structlog
from ip.engine.application.worker_ports import (
    ExecuteStitchWorkerTickCommand,
    IpStitchWorkerTickExecutorPort,
    StitchWorkerTickResultDTO,
)
from seedwork.utils import generate_id

logger = structlog.get_logger(__name__)


def _default_worker_id() -> str:
    return f"ip-orchestrator-{socket.gethostname()}-{generate_id('wrk')}"


class IpMultiShardStitchTickLoop:
    """Background loop continuously executing IP Stitch ticks, lease reaping, and instant event wakeups."""

    def __init__(
        self,
        *,
        tick_executor: IpStitchWorkerTickExecutorPort,
        worker_id: str | None = None,
        free_slots: int = 20,
        interval_seconds: float = 2.0,
    ) -> None:
        self._tick_executor = tick_executor
        self._worker_id = (
            worker_id.strip() if worker_id and worker_id.strip() else _default_worker_id()
        )
        self._free_slots = max(1, free_slots)
        self._interval_seconds = max(0.05, interval_seconds)
        self.is_running: bool = False
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[object] | None = None

    @property
    def worker_id(self) -> str:
        return self._worker_id

    def wake(self) -> None:
        """Signals the background tick loop to run immediately without blocking the caller."""
        self._wake_event.set()

    def background_tasks(self) -> list[asyncio.Task[object]]:
        """Returns active background tasks for supervisor monitoring."""
        return [self._task] if self._task is not None else []

    def start(self) -> None:
        """Starts the asynchronous Stitch tick loop."""
        if not self.is_running:
            self.is_running = True
            self._stop_event.clear()
            self._wake_event.clear()
            self._task = asyncio.create_task(self._run_loop())
            logger.info(
                "ip_stitch_tick_loop_started",
                worker_id=self._worker_id,
                free_slots=self._free_slots,
                interval_seconds=self._interval_seconds,
            )

    async def stop(self) -> None:
        """Gracefully stops the Stitch tick loop."""
        self.is_running = False
        self._stop_event.set()
        self._wake_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        logger.info("ip_stitch_tick_loop_stopped", worker_id=self._worker_id)

    async def run_single_tick(self) -> StitchWorkerTickResultDTO | None:
        """Executes one Stitch worker tick across all active shards."""
        res = await self._tick_executor.execute(
            ExecuteStitchWorkerTickCommand(
                worker_id=self._worker_id,
                free_slots=self._free_slots,
            )
        )
        if res.is_err:
            logger.error(
                "ip_stitch_tick_failed",
                worker_id=self._worker_id,
                error=res.unwrap_err().message,
            )
            return None
        return res.unwrap()

    async def _wait_for_next_tick(self) -> None:
        stop_waiter = asyncio.create_task(self._stop_event.wait())
        wake_waiter = asyncio.create_task(self._wake_event.wait())
        try:
            done, pending = await asyncio.wait(
                (stop_waiter, wake_waiter),
                timeout=self._interval_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            if wake_waiter in done:
                self._wake_event.clear()
        except asyncio.CancelledError:
            stop_waiter.cancel()
            wake_waiter.cancel()
            raise

    async def _run_loop(self) -> object:
        while self.is_running:
            self._wake_event.clear()
            try:
                dto = await self.run_single_tick()
                has_more = dto is not None and bool(
                    dto.completed_step_ids
                    or dto.woken_timer_step_ids
                    or dto.requeued_step_ids
                    or dto.reaped_step_ids
                )
                if has_more and self.is_running:
                    await asyncio.sleep(0)
                    continue
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "ip_stitch_tick_loop_unhandled_error",
                    worker_id=self._worker_id,
                )

            if self.is_running:
                await self._wait_for_next_tick()
        return None


__all__ = ["IpMultiShardStitchTickLoop"]
