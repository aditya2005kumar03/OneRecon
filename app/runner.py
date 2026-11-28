"""Background execution of reconciliation runs (thread pool, in-process)."""
from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="recon")
_futures: dict[int, Future] = {}
SYNC = False  # tests set this to run inline


def submit(run_id: int) -> None:
    from app.services.pipeline import execute_run
    if SYNC:
        execute_run(run_id)
        return
    fut = _pool.submit(execute_run, run_id)
    _futures[run_id] = fut
    fut.add_done_callback(lambda f: f.exception() and log.error("Run %s crashed: %s", run_id, f.exception()))
