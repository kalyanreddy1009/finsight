"""Has bank and CAS PDFs read by a separate, short-lived, limited process. The server never opens one itself.

Nothing here may import the PDF library, directly or indirectly.
"""

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import anyio

from app.ingestion.base_parser import StatementParseError
from app.ingestion.cas.models import CasStatement
from app.ingestion.pdf_protocol import (
    BadReplyError,
    ReadRequest,
    ReadResult,
    decode_cas_reply,
    decode_picture_reply,
    decode_reply,
    encode_request,
)

WORKER_PATH = Path(__file__).with_name("pdf_worker.py")
_MIB = 1024 * 1024
# RLIMIT_AS counts reserved address space, which is far more than what is really used.
_DEFAULT_MEMORY = (512 if sys.platform == "win32" else 1024) * _MIB
_TIMEOUT = "PDF_READ_TIMEOUT: the file took too long to read"

_log = logging.getLogger("finsight.ingestion")


class PdfReaderBusyError(Exception):
    """Too many PDFs are already waiting to be read."""


@dataclass(frozen=True)
class ReaderLimits:
    wall_seconds: int = 60
    cpu_seconds: int = 60
    memory_bytes: int = _DEFAULT_MEMORY
    max_reply_bytes: int = 32 * _MIB
    concurrent: int = 2
    waiting: int = 4


# A scan is slow, and a browser gives up on a request after 300 s, so the wall limit stays under that.
SCAN_LIMITS = ReaderLimits(
    wall_seconds=280,
    cpu_seconds=900,
    memory_bytes=(1536 if sys.platform == "win32" else 4096) * _MIB,
    concurrent=1,
    waiting=0,
)


# Pictures of rows have their own queue, so asking for several never keeps a statement from being read.
PICTURE_LIMITS = ReaderLimits(concurrent=1, waiting=2)


def _child_environment() -> dict[str, str]:
    """An allowlist, so that no secret of the server reaches the process that reads the file."""
    names = ("SYSTEMROOT",) if sys.platform == "win32" else ()
    return {name: os.environ[name] for name in names if name in os.environ}


def _failed(reason: str, exit_code: int | None) -> StatementParseError:
    _log.warning("PDF reader failed: reason=%s exit_code=%s", reason, exit_code)
    if reason == "timeout":
        return StatementParseError(_TIMEOUT)
    return BadReplyError()


class _Lane:
    """One kind of read: its limits, how many run at once, and how many are waiting or running."""

    def __init__(self, limits: ReaderLimits, mode: str) -> None:
        self.limits = limits
        self.mode = mode
        self.slots = anyio.CapacityLimiter(limits.concurrent)
        self.pending = 0


class PdfReader:
    def __init__(
        self,
        limits: ReaderLimits | None = None,
        worker_path: Path = WORKER_PATH,
        scan_limits: ReaderLimits | None = None,
    ) -> None:
        self._worker_path = worker_path
        self._text = _Lane(limits or ReaderLimits(), "text")
        self._scan = _Lane(scan_limits or SCAN_LIMITS, "scan")
        self._picture = _Lane(PICTURE_LIMITS, "picture")

    async def read(self, request: ReadRequest) -> ReadResult:
        try:
            return await self._read(self._text, self._text.mode, request, decode_reply)
        except StatementParseError as refused:
            if not str(refused).startswith("PDF_SCANNED:"):
                raise
        # The text slot is free again, so ordinary PDFs are read while this scan runs.
        return await self._read(self._scan, self._scan.mode, request, decode_reply)

    async def read_cas(self, request: ReadRequest) -> CasStatement:
        """A CAS is read under the limits of a text PDF, and counts towards the same queue."""
        return await self._read(self._text, "cas", request, decode_cas_reply)

    async def draw_row(self, request: ReadRequest) -> bytes:
        """The PNG of the printed row named by request.row, drawn by the worker in a queue of its own."""
        return await self._read(self._picture, self._picture.mode, request, decode_picture_reply)

    async def _read(
        self, lane: _Lane, mode: str, request: ReadRequest, decode: Callable[[bytes], Any]
    ) -> Any:
        # A native task.cancel() returns early; the thread and child run on until done or the wall limit.
        if lane.pending >= lane.limits.concurrent + lane.limits.waiting:
            raise PdfReaderBusyError()
        lane.pending += 1
        try:
            # A thread, not an asyncio subprocess: the --reload event loop on Windows cannot start one.
            run = partial(self._run, lane.limits, mode, encode_request(request), decode)
            return await anyio.to_thread.run_sync(run, limiter=lane.slots)
        finally:
            lane.pending -= 1

    def _command(self, limits: ReaderLimits, mode: str) -> list[str]:
        sizes = [str(limits.memory_bytes), str(limits.cpu_seconds)]
        return [sys.executable, "-I", "-W", "ignore", str(self._worker_path), *sizes, mode]

    def _run(self, limits: ReaderLimits, mode: str, data: bytes, decode: Callable[[bytes], Any]) -> Any:
        try:
            process = subprocess.Popen(  # noqa: S603 - fixed command, no shell
                self._command(limits, mode),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=_child_environment(),
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except OSError:
            raise _failed("not_started", None) from None
        reply, expired = self._exchange(process, data, limits)
        code = process.returncode
        if len(reply) > limits.max_reply_bytes:
            raise _failed("oversized_reply", code)
        if code != 0:
            raise _failed("timeout" if expired else "exit", code)
        if not reply:
            raise _failed("empty_reply", code)
        try:
            return decode(reply)
        except BadReplyError:
            raise _failed("bad_reply", code) from None

    def _exchange(
        self, process: subprocess.Popen[bytes], data: bytes, limits: ReaderLimits
    ) -> tuple[bytes, bool]:
        """Sends the request and collects the reply; the process is gone when this returns.

        On Windows the venv's python.exe is a launcher whose child is the real interpreter; the
        launcher holds that child in a job, so killing the launcher ends it too.
        """
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(limits.wall_seconds, expire)
        try:
            timer.start()
            try:
                with process.stdin as stdin:
                    stdin.write(data)
            except OSError:  # the worker is already gone; its exit code says why
                _log.debug("PDF worker stopped reading early")
            reply = process.stdout.read(limits.max_reply_bytes + 1)
            if len(reply) > limits.max_reply_bytes:
                process.kill()
            process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdin.close()
            process.stdout.close()
        return reply, expired.is_set()
