import contextvars
import os
import subprocess
import threading

current_run_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_run_id", default=None)

_lock = threading.Lock()
_events: dict[str, threading.Event] = {}
_processes: dict[str, set[subprocess.Popen]] = {}


class PipelineCancelled(Exception):
    """Raised when the user stops an active pipeline run."""


def register_run(run_id: str) -> None:
    with _lock:
        if run_id not in _events:
            _events[run_id] = threading.Event()
        _processes.setdefault(run_id, set())


def is_run_active(run_id: str) -> bool:
    with _lock:
        return run_id in _processes


def unregister_run(run_id: str) -> None:
    with _lock:
        _events.pop(run_id, None)
        _processes.pop(run_id, None)


def is_cancelled(run_id: str | None = None) -> bool:
    rid = run_id or current_run_id.get()
    if not rid:
        return False
    with _lock:
        ev = _events.get(rid)
        return ev.is_set() if ev is not None else False


def check_cancelled(run_id: str | None = None) -> None:
    if is_cancelled(run_id):
        raise PipelineCancelled("Pipeline stopped by user.")


def register_process(proc: subprocess.Popen, run_id: str | None = None) -> None:
    rid = run_id or current_run_id.get()
    if not rid:
        return
    kill_now = False
    with _lock:
        ev = _events.get(rid)
        if ev is not None and ev.is_set():
            kill_now = True
        else:
            _processes.setdefault(rid, set()).add(proc)
    if kill_now:
        _kill_process_tree(proc)


def unregister_process(proc: subprocess.Popen, run_id: str | None = None) -> None:
    rid = run_id or current_run_id.get()
    if not rid:
        return
    with _lock:
        procs = _processes.get(rid)
        if procs:
            procs.discard(proc)


def _kill_process_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
            )
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def request_cancel(run_id: str) -> bool:
    with _lock:
        ev = _events.get(run_id)
        if ev is None:
            ev = threading.Event()
            _events[run_id] = ev
        ev.set()
        procs = list(_processes.get(run_id, ()))
    for proc in procs:
        _kill_process_tree(proc)
    return True
