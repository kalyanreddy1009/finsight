"""Has bank PDFs read by a separate, short-lived, limited process. The server never opens one itself.

Nothing here may import the PDF library, directly or indirectly.
"""

import logging
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import anyio

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pdf_protocol import (
    BadReplyError,
    ReadRequest,
    ReadResult,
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


def _child_environment() -> dict[str, str]:
    """An allowlist, so that no secret of the server reaches the process that reads the file."""
    names = ("SYSTEMROOT",) if sys.platform == "win32" else ()
    return {name: os.environ[name] for name in names if name in os.environ}


def _failed(reason: str, exit_code: int | None) -> StatementParseError:
    _log.warning("PDF reader failed: reason=%s exit_code=%s", reason, exit_code)
    if reason == "timeout":
        return StatementParseError(_TIMEOUT)
    return BadReplyError()


class PdfReader:
    def __init__(self, limits: ReaderLimits | None = None, worker_path: Path = WORKER_PATH) -> None:
        self._limits = limits or ReaderLimits()
        self._worker_path = worker_path
        self._slots = anyio.CapacityLimiter(self._limits.concurrent)
        self._pending = 0

    async def read(self, request: ReadRequest) -> ReadResult:
        # A native task.cancel() returns early; the thread and child run on until done or the wall limit.
        if self._pending >= self._limits.concurrent + self._limits.waiting:
            raise PdfReaderBusyError()
        self._pending += 1
        try:
            # A thread, not an asyncio subprocess: the --reload event loop on Windows cannot start one.
            run = partial(self._run, encode_request(request))
            return await anyio.to_thread.run_sync(run, limiter=self._slots)
        finally:
            self._pending -= 1

    def _command(self) -> list[str]:
        limits = [str(self._limits.memory_bytes), str(self._limits.cpu_seconds)]
        return [sys.executable, "-I", "-W", "ignore", str(self._worker_path), *limits]

    def _run(self, data: bytes) -> ReadResult:
        try:
            process = subprocess.Popen(  # noqa: S603 - fixed command, no shell
                self._command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=_child_environment(),
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except OSError:
            raise _failed("not_started", None) from None
        reply, expired = self._exchange(process, data)
        code = process.returncode
        if len(reply) > self._limits.max_reply_bytes:
            raise _failed("oversized_reply", code)
        if code != 0:
            raise _failed("timeout" if expired else "exit", code)
        if not reply:
            raise _failed("empty_reply", code)
        try:
            return decode_reply(reply)
        except BadReplyError:
            raise _failed("bad_reply", code) from None

    def _exchange(self, process: subprocess.Popen[bytes], data: bytes) -> tuple[bytes, bool]:
        """Sends the request and collects the reply; the process is gone when this returns.

        On Windows the venv's python.exe is a launcher whose child is the real interpreter; the
        launcher holds that child in a job, so killing the launcher ends it too.
        """
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(self._limits.wall_seconds, expire)
        try:
            timer.start()
            try:
                with process.stdin as stdin:
                    stdin.write(data)
            except OSError:  # the worker is already gone; its exit code says why
                _log.debug("PDF worker stopped reading early")
            reply = process.stdout.read(self._limits.max_reply_bytes + 1)
            if len(reply) > self._limits.max_reply_bytes:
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
