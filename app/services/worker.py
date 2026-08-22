from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

from app.config import get_settings
from app.services.processing_service import process_job, shutdown_fast_ocr_pool

_executor = ThreadPoolExecutor(max_workers=get_settings().worker_threads, thread_name_prefix="voter-ocr")
_futures: dict[str, Future[None]] = {}
_lock = Lock()


def submit_job(job_id: str) -> bool:
    with _lock:
        current = _futures.get(job_id)
        if current and not current.done():
            return False
        future = _executor.submit(process_job, job_id)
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


def shutdown_worker() -> None:
    _executor.shutdown(wait=False, cancel_futures=False)
    shutdown_fast_ocr_pool()
