from __future__ import annotations

from datetime import UTC, datetime
import logging
import os
from pathlib import Path
import signal
import threading

import psutil

from app.config import get_settings

logger = logging.getLogger(__name__)
_process = psutil.Process(os.getpid())
_peak_rss_mb = 0.0
_peak_lock = threading.Lock()
_shutdown_marker: Path | None = None
_signals_installed = False


def _available_memory_mb() -> float:
    available = psutil.virtual_memory().available / 1024 / 1024
    # psutil can report host memory from inside a Linux cgroup. Render uses
    # cgroups, so prefer the smaller container allowance when exposed.
    try:
        limit_text = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        current_text = Path("/sys/fs/cgroup/memory.current").read_text().strip()
        if limit_text != "max":
            available = min(available, max(0, int(limit_text) - int(current_text)) / 1024 / 1024)
    except (OSError, ValueError):
        pass
    return available


class ResourceLimitError(RuntimeError):
    """Raised before a costly stage when the configured memory budget is unsafe."""

    def __init__(self, stage: str, rss_mb: float, limit_mb: int) -> None:
        self.stage = stage
        self.rss_mb = rss_mb
        self.limit_mb = limit_mb
        super().__init__(
            "This deployment does not have enough memory to run the configured "
            f"OCR model safely (stage={stage}, rss={rss_mb:.1f}MB, limit={limit_mb}MB)."
        )


def memory_snapshot() -> dict[str, float | int | str]:
    global _peak_rss_mb
    rss_mb = _process.memory_info().rss / 1024 / 1024
    with _peak_lock:
        _peak_rss_mb = max(_peak_rss_mb, rss_mb)
        peak = _peak_rss_mb
    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "pid": os.getpid(),
        "threads": _process.num_threads(),
        "rss_mb": round(rss_mb, 1),
        "available_mb": round(_available_memory_mb(), 1),
        "peak_rss_mb": round(peak, 1),
    }


def log_memory(stage: str, *, job_id: str | None = None) -> dict[str, float | int | str]:
    values = memory_snapshot()
    logger.info(
        "[MEM] %s rss=%.1fMB available=%.1fMB pid=%d threads=%d timestamp=%s%s",
        stage,
        values["rss_mb"],
        values["available_mb"],
        values["pid"],
        values["threads"],
        values["timestamp"],
        f" job={job_id}" if job_id else "",
    )
    return values


def enforce_memory_limit(stage: str, *, reserve_mb: int = 0, job_id: str | None = None) -> dict[str, float | int | str]:
    values = log_memory(stage, job_id=job_id)
    settings = get_settings()
    projected = float(values["rss_mb"]) + max(0, reserve_mb)
    if settings.memory_safety_limit_mb and projected >= settings.memory_safety_limit_mb:
        raise ResourceLimitError(stage, projected, settings.memory_safety_limit_mb)
    if settings.memory_min_available_mb and float(values["available_mb"]) < settings.memory_min_available_mb:
        raise ResourceLimitError(stage, projected, settings.memory_safety_limit_mb or settings.memory_min_available_mb)
    return values


def start_shutdown_detection() -> bool:
    """Create an unclean-shutdown marker and report whether one already existed."""
    global _shutdown_marker
    marker = get_settings().data_dir / ".runtime-active"
    previous_unclean = marker.exists()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"pid={os.getpid()} started={datetime.now(UTC).isoformat()}\n", encoding="utf-8")
    _shutdown_marker = marker
    if previous_unclean:
        logger.error("Previous application process ended without graceful shutdown (possible SIGKILL/OOM)")
    return previous_unclean


def finish_shutdown_detection() -> None:
    if _shutdown_marker is not None:
        _shutdown_marker.unlink(missing_ok=True)


def install_signal_logging() -> None:
    global _signals_installed
    if threading.current_thread() is not threading.main_thread():
        return
    if _signals_installed:
        return
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous = signal.getsignal(signum)

        def handler(received: int, frame, *, prior=previous) -> None:  # noqa: ANN001
            log_memory(f"signal_{signal.Signals(received).name.lower()}")
            logger.warning("Received termination signal %s", signal.Signals(received).name)
            if callable(prior):
                prior(received, frame)

        signal.signal(signum, handler)
    _signals_installed = True
