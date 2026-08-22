from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock, Semaphore

from app.config import get_settings
from app.services.processing_service import process_job, shutdown_fast_ocr_pool

_max_jobs = max(1, get_settings().max_concurrent_ocr_jobs)
_executor: ThreadPoolExecutor | None = None
OCR_JOB_SEMAPHORE = Semaphore(_max_jobs)
_futures: dict[str, Future[None]] = {}
_lock = Lock()
_active_jobs = 0


def _run_controlled(job_id: str) -> None:
    global _active_jobs
    with OCR_JOB_SEMAPHORE:
        with _lock:
            _active_jobs += 1
        try:
            process_job(job_id)
        finally:
            with _lock:
                _active_jobs -= 1


def submit_job(job_id: str) -> bool:
    global _executor
    with _lock:
        current = _futures.get(job_id)
        if current and not current.done():
            return False
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=_max_jobs, thread_name_prefix="voter-ocr")
        future = _executor.submit(_run_controlled, job_id)
        _futures[job_id] = future
    future.add_done_callback(lambda _done: _remove(job_id))
    return True


def _remove(job_id: str) -> None:
    with _lock:
        _futures.pop(job_id, None)


def is_running(job_id: str) -> bool:
    with _lock:
        future = _futures.get(job_id)
        return bool(future and not future.done())


def worker_diagnostics() -> dict[str, int]:
    with _lock:
        pending = sum(not future.done() for future in _futures.values())
        return {"active_ocr_jobs": _active_jobs, "queued_jobs": max(0, pending - _active_jobs)}


def shutdown_worker() -> None:
    global _executor
    with _lock:
        executor, _executor = _executor, None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=False)
    shutdown_fast_ocr_pool()
