import asyncio
import contextlib
import os
import signal
import sys

import structlog
from dotenv import find_dotenv, load_dotenv
from observability import ObservabilityProvider
from seedwork.infra.worker import LaunchableWorker
from unified_worker.registry import get_worker_instance

# Ensure root .env is loaded before bootstrapping any worker or security cipher
_dotenv_file = find_dotenv(usecwd=True)
if not _dotenv_file:
    _candidate = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../../.env"))
    if os.path.exists(_candidate):
        _dotenv_file = _candidate
if _dotenv_file:
    load_dotenv(_dotenv_file)

logger = structlog.get_logger(__name__)


async def _start_workers(workers: list[tuple[str, LaunchableWorker]]) -> list[LaunchableWorker]:
    started_workers: list[LaunchableWorker] = []
    start_tasks = [worker.start() for _, worker in workers]
    results = await asyncio.gather(*start_tasks, return_exceptions=True)
    first_error: BaseException | None = None
    for (name, worker), res in zip(workers, results, strict=True):
        if isinstance(res, BaseException):
            logger.error("worker_start_failed", worker=name, error=str(res), exc_info=res)
            if first_error is None:
                first_error = res
        else:
            started_workers.append(worker)
    if first_error is not None:
        await _stop_workers(started_workers)
        raise first_error
    return started_workers


async def _stop_workers(started_workers: list[LaunchableWorker]) -> None:
    if not started_workers:
        return
    stop_tasks = [worker.stop() for worker in started_workers]
    results = await asyncio.gather(*stop_tasks, return_exceptions=True)
    for worker, res in zip(started_workers, results, strict=True):
        if isinstance(res, BaseException):
            logger.error(
                "worker_stop_failed",
                worker=worker.__class__.__name__,
                error=str(res),
                exc_info=res,
            )


async def main(stop_event: asyncio.Event | None = None) -> None:
    ObservabilityProvider.auto_configure_from_env("unified-worker")
    logger.info("unified_worker_starting")

    worker_modules_env = os.environ.get("WORKER_MODULES", "")
    if not worker_modules_env:
        enabled_apps_raw = os.environ.get("ENABLED_APPS", "")
        tokens = {app.strip().lower() for app in enabled_apps_raw.split(",") if app.strip()}
        accumulated_modules: list[str] = []
        if "ip" in tokens:
            accumulated_modules.extend(
                [
                    "ip-orchestrator-worker",
                    "ip-delivery-worker",
                    "ip-dp-jobs-worker",
                    "ip-cp-jobs-worker",
                ]
            )
        if "edi" in tokens:
            accumulated_modules.extend(
                [
                    "edi-orchestrator-worker",
                    "edi-delivery-worker",
                    "edi-compute-worker",
                    "edi-dp-jobs-worker",
                    "edi-cp-jobs-worker",
                ]
            )
        if accumulated_modules:
            worker_modules_env = ",".join(accumulated_modules)
        else:
            logger.error("No WORKER_MODULES or valid ENABLED_APPS provided. Exiting with failure.")
            sys.exit(1)

    module_names = [name.strip() for name in worker_modules_env.split(",") if name.strip()]
    if not module_names:
        logger.error(
            "WORKER_MODULES environment variable is empty after parsing. Exiting with failure."
        )
        sys.exit(1)

    workers = []
    for name in module_names:
        worker_instance = get_worker_instance(name)
        workers.append((name, worker_instance))

    if stop_event is None:
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, stop_event.set)

    logger.info("starting_workers", count=len(workers), workers=module_names)

    started_workers = []
    try:
        started_workers = await _start_workers(workers)
        logger.info("all_workers_started_successfully")

        # Wait for termination signal
        await stop_event.wait()

        logger.info("unified_worker_shutting_down")
    finally:
        await _stop_workers(started_workers)

    logger.info("unified_worker_shutdown_complete")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
