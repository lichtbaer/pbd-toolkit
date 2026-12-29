"""Bound the wall time of stdlib regex operations, including time in the queue.

A thread executing re can hold the GIL throughout a search. Run the search
in a killable interpreter instead. Each slot has a single pipe I/O thread
so even a blocked write or a partially read response can be interrupted.
"""

from __future__ import annotations

import json
import queue
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path

_COMMAND = (
    sys.executable,
    "-I",
    "-S",
    str(Path(__file__).with_name("_regex_worker.py")),
)
_MAX_WORKERS = 4


class RegexWorkerError(Exception):
    """The worker could not complete its operation."""


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


class _Worker:
    """One exclusive slot. Start a fresh interpreter lazily after cancellation."""

    def __init__(self) -> None:
        self.process: subprocess.Popen[bytes] | None = None
        self.io: ThreadPoolExecutor | None = None

    @staticmethod
    def _exchange(
        child: subprocess.Popen[bytes],
        request: bytes,
        hits: list[tuple[int, ...]],
    ) -> None:
        assert child.stdin is not None and child.stdout is not None
        child.stdin.write(request)
        child.stdin.flush()
        for line in child.stdout:
            if line.rstrip(b"\r\n") == b"done":
                return
            if not line.endswith(b"\n"):
                break
            hits.append(tuple(map(int, line.split())))
        raise RegexWorkerError("Regex worker exited before completing the request")

    def run(self, request: bytes, hits: list[tuple[int, ...]], deadline: float) -> None:
        try:
            _remaining(deadline)
            if self.process is None:
                # The command is fixed. Patterns and text travel only over a
                # private pipe. Suppress tracebacks that may contain input.
                self.process = subprocess.Popen(
                    _COMMAND,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                self.io = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="pbd-regex"
                )
            assert self.io is not None
            future = self.io.submit(self._exchange, self.process, request, hits)
            future.result(timeout=_remaining(deadline))
        except BaseException:
            # Kill before waiting for I/O, including on KeyboardInterrupt.
            # Never reuse a pipe with a response still in flight.
            self.close()
            raise

    def close(self) -> None:
        child, self.process = self.process, None
        io, self.io = self.io, None
        if child is None:
            return
        try:
            child.kill()
            child.wait()
        finally:
            if io is not None:
                io.shutdown(wait=True)
            if child.stdin:
                # A cancelled write can leave a partial buffer after the kill.
                with suppress(OSError):
                    child.stdin.close()
            if child.stdout:
                child.stdout.close()


# Share the concurrency cap across simultaneous API and CLI scans. LIFO keeps
# a sequential scan on one warm worker. A standalone call owns a short session.
_slots: queue.LifoQueue[_Worker] = queue.LifoQueue(_MAX_WORKERS)
_workers = tuple(_Worker() for _ in range(_MAX_WORKERS))
for _worker in _workers:
    _slots.put(_worker)
_lock = threading.Lock()
_sessions = 0


@contextmanager
def regex_session() -> Iterator[None]:
    """Reuse workers until the last overlapping scan or operation finishes."""
    global _sessions
    with _lock:
        _sessions += 1
    try:
        yield
    finally:
        with _lock:
            _sessions -= 1
            if _sessions == 0:
                # Every operation holds its own session until it returns its slot.
                for worker in _workers:
                    worker.close()


@regex_session()
def evaluate_regex(
    pattern: re.Pattern[str],
    text: str,
    hits: list[tuple[int, ...]],
    *,
    search: bool,
    timeout: float,
    deadline: float | None = None,
) -> None:
    """Append completed hits, even if a later match exceeds the deadline."""
    end = time.monotonic() + timeout
    if deadline is not None:
        end = min(end, deadline)
    try:
        worker = _slots.get(timeout=_remaining(end))
        try:
            # Only active slots allocate a second copy of the input.
            _remaining(end)
            payload = (search, pattern.pattern, pattern.flags, text)
            request = json.dumps(payload).encode("ascii") + b"\n"
            worker.run(request, hits, end)
        finally:
            _slots.task_done()
            _slots.put_nowait(worker)
    except queue.Empty:
        raise TimeoutError from None
    except TimeoutError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise RegexWorkerError("Regex worker unavailable") from None
