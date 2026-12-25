"""Reading bank PDFs in a separate process. Every test here starts real processes."""

import logging
import os
import subprocess
import sys
import textwrap
import threading
from datetime import date
from functools import cache
from pathlib import Path

import anyio
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.pdf_protocol import ReadRequest, ReadResult
from app.ingestion.pdf_reader import (
    SCAN_LIMITS,
    WORKER_PATH,
    PdfReader,
    PdfReaderBusyError,
    ReaderLimits,
)
from app.ingestion.pdf_unlock import StatementUnlocker
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows

BACKEND = Path(__file__).resolve().parents[1]
START, END = date(2026, 1, 1), date(2026, 1, 31)
PASSWORD = "Statement-Pass 2026"
BANKS = ("SBI", "HDFC", "ICICI", "AXIS")
MIB = 1024 * 1024


@cache
def _pdf(bank: str = "HDFC", password: str | None = None, rows: int = 6) -> bytes:
    spec = StatementSpec(
        bank=bank,
        rows=sample_rows(rows, START, seed=3),
        opening_minor=1_000_000,
        start=START,
        end=END,
        password=password,
    )
    return make_statement_pdf(spec)


def _request(content: bytes, password: str | None = None, saved: bool = False) -> ReadRequest:
    return ReadRequest(content, "statement.pdf", password, saved)


def _read(request: ReadRequest, reader: PdfReader | None = None) -> ReadResult:
    return anyio.run((reader or PdfReader()).read, request)


def _in_process(content: bytes, password: str | None = None) -> object:
    readable = StatementUnlocker(password, False)(content)
    parser = next(p for p in BANK_PDF_PARSERS if p.can_parse(readable, "statement.pdf"))
    return parser.parse(readable, "statement.pdf")


def fake_worker(folder: Path, body: str) -> Path:
    """A stand-in worker script that first records its own process id next to itself."""
    script = folder / "fake_worker.py"
    prelude = (
        "import os, runpy, sys, time\nfrom pathlib import Path\n"
        "here = Path(__file__).parent\n(here / 'pid').write_text(str(os.getpid()))\n"
    )
    script.write_text(prelude + textwrap.dedent(body), encoding="utf-8")
    return script


def gated_worker(folder: Path) -> Path:
    """Runs the real worker once the file 'release' appears next to it."""
    body = f"""
    while not (here / "release").exists():
        time.sleep(0.02)
    runpy.run_path({str(WORKER_PATH)!r}, run_name="__main__")
    """
    return fake_worker(folder, body)


def _is_gone(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return True
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 5000) == 0
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


@pytest.mark.parametrize("bank", BANKS)
def test_worker_result_equals_the_in_process_parse(bank: str) -> None:
    result = _read(_request(_pdf(bank)))

    assert result.parsed == _in_process(_pdf(bank))
    assert result.was_locked is False


@pytest.mark.parametrize("saved", [False, True])
def test_locked_file_opens_with_the_password(saved: bool) -> None:
    result = _read(_request(_pdf(password=PASSWORD), PASSWORD, saved))

    assert result.parsed == _in_process(_pdf())
    assert result.was_locked is True


@pytest.mark.parametrize(
    ("content", "password", "saved", "code"),
    [
        (_pdf(password=PASSWORD), None, False, "PDF_PASSWORD_REQUIRED"),
        (_pdf(password=PASSWORD), "wrong", False, "PDF_PASSWORD_WRONG"),
        (_pdf(password=PASSWORD), "wrong", True, "PDF_SAVED_PASSWORD_WRONG"),
        (_pdf(password=PASSWORD), None, True, "PDF_SAVED_PASSWORD_WRONG"),
        (b"%PDF-1.7\nnot really a pdf", None, False, "PDF_UNREADABLE"),
        (b"date,description\n", None, False, "NO_PARSER"),
    ],
)
def test_refusals_pass_through(content: bytes, password: str | None, saved: bool, code: str) -> None:
    with pytest.raises(StatementParseError) as refused:
        _read(_request(content, password, saved))

    assert str(refused.value).startswith(f"{code}: ")


def test_child_gets_no_secret_in_its_environment_or_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FINSIGHT_MASTER_KEY", "ab" * 32)
    monkeypatch.setenv("FINSIGHT_DB_KEY", "db-secret")
    script = fake_worker(
        tmp_path,
        f"""
        (here / "seen").write_text(repr((sys.argv, dict(os.environ))), encoding="utf-8")
        runpy.run_path({str(WORKER_PATH)!r}, run_name="__main__")
        """,
    )

    result = _read(_request(_pdf(password=PASSWORD), PASSWORD), PdfReader(worker_path=script))

    seen = (tmp_path / "seen").read_text(encoding="utf-8")
    assert result.was_locked is True
    assert "FINSIGHT_" not in seen
    assert PASSWORD not in seen


ABNORMAL = {
    "crash": ("sys.exit(3)", "PDF_READER_FAILED"),
    "empty reply": ("sys.stdin.buffer.read()", "PDF_READER_FAILED"),
    "garbage": ("sys.stdin.buffer.read()\nprint('hello')", "PDF_READER_FAILED"),
    "oversized": (
        "sys.stdin.buffer.read()\nsys.stdout.write('x' * 5000)\nsys.stdout.flush()\ntime.sleep(60)",
        "PDF_READER_FAILED",
    ),
    "timeout": ("sys.stdin.buffer.read()\ntime.sleep(60)", "PDF_READ_TIMEOUT"),
    "never reads": ("time.sleep(60)", "PDF_READ_TIMEOUT"),
}


@pytest.mark.parametrize(("body", "code"), ABNORMAL.values(), ids=ABNORMAL.keys())
def test_abnormal_end_is_refused_logged_and_leaves_no_process(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, body: str, code: str
) -> None:
    limits = ReaderLimits(wall_seconds=4, max_reply_bytes=1000)
    reader = PdfReader(limits, worker_path=fake_worker(tmp_path, body))
    content = b"%PDF-" + b"secret-content " * 200_000

    with (
        caplog.at_level(logging.WARNING, "finsight.ingestion"),
        pytest.raises(StatementParseError) as refused,
    ):
        _read(_request(content, "secret-password"), reader)

    assert str(refused.value).startswith(f"{code}: ")
    assert _is_gone(int((tmp_path / "pid").read_text()))
    assert len([r for r in caplog.records if r.name == "finsight.ingestion"]) == 1
    assert "secret" not in caplog.text + str(refused.value)
    assert "statement.pdf" not in caplog.text


def test_reaching_the_memory_limit_is_refused() -> None:
    reader = PdfReader(ReaderLimits(memory_bytes=56 * MIB))

    with pytest.raises(StatementParseError, match="^(PDF_TOO_COMPLEX|PDF_READER_FAILED): "):
        _read(_request(_pdf(rows=1000)), reader)


def test_under_memory_pressure_the_result_is_identical_or_refused() -> None:
    content = _pdf(rows=1000)
    correct = _in_process(content)
    outcomes = []

    for megabytes in (40, 56, 64, 72, 96, 128, 200, 1024):
        try:
            result = _read(_request(content), PdfReader(ReaderLimits(memory_bytes=megabytes * MIB)))
        except StatementParseError as refused:
            assert str(refused).startswith(("PDF_TOO_COMPLEX: ", "PDF_READER_FAILED: ")), str(refused)
            outcomes.append("refused")
        else:
            assert result.parsed == correct
            outcomes.append("identical")

    assert {"identical", "refused"} <= set(outcomes)


def test_more_than_the_waiting_requests_are_turned_away(tmp_path: Path) -> None:
    reader = PdfReader(ReaderLimits(concurrent=1, waiting=1), worker_path=gated_worker(tmp_path))
    done: list[ReadResult] = []

    async def read() -> None:
        done.append(await reader.read(_request(_pdf())))

    async def scenario() -> None:
        async with anyio.create_task_group() as group:
            group.start_soon(read)
            group.start_soon(read)
            await anyio.sleep(0.1)
            with pytest.raises(PdfReaderBusyError):
                await reader.read(_request(_pdf()))
            (tmp_path / "release").touch()

    anyio.run(scenario)

    assert len(done) == 2


def test_the_server_never_loads_the_pdf_library(tmp_path: Path) -> None:
    code = (
        "import sys\nfrom pathlib import Path\n"
        "from app.main import create_app\nfrom tests.api_helpers import make_settings\n"
        "create_app(make_settings(Path(sys.argv[1])))\n"
        "heavy = ('fitz', 'pymupdf', 'rapidocr', 'cv2', 'onnxruntime')\n"
        "print([m for m in heavy if m in sys.modules])\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.stdout.strip() == "[]", result.stderr


def _patched_worker(folder: Path, patch: str) -> Path:
    """The real worker, with something that happens right after its limits are applied."""
    body = f"""
    sys.path.insert(0, {str(BACKEND)!r})
    from app.ingestion import pdf_limits

    apply = pdf_limits.apply_limits

    def apply_then_patch(memory_bytes, cpu_seconds):
        apply(memory_bytes, cpu_seconds)
        {patch}

    pdf_limits.apply_limits = apply_then_patch
    runpy.run_path({str(WORKER_PATH)!r}, run_name="__main__")
    """
    return fake_worker(folder, body)


REFUSED_ALLOCATION = """
        try:
            bytearray(2 * memory_bytes)
        except MemoryError:
            pass
"""
ALLOCATION_WARNING = """
        import fitz
        fitz.mupdf.fz_warn("calloc (64 x 8 bytes) failed")
"""


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param(
            REFUSED_ALLOCATION,
            marks=pytest.mark.skipif(sys.platform != "win32", reason="POSIX gives no such signal"),
            id="refused allocation",
        ),
        pytest.param(ALLOCATION_WARNING, id="library warning"),
    ],
)
def test_an_otherwise_successful_parse_is_refused_after_memory_ran_short(tmp_path: Path, patch: str) -> None:
    reader = PdfReader(worker_path=_patched_worker(tmp_path, patch.strip()))

    with pytest.raises(StatementParseError, match="^PDF_TOO_COMPLEX: "):
        _read(_request(_pdf()), reader)


def test_a_child_is_never_left_without_a_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[subprocess.Popen] = []
    popen = subprocess.Popen

    def record(*args: object, **kwargs: object) -> subprocess.Popen:
        started.append(popen(*args, **kwargs))
        return started[-1]

    def no_thread(_: object) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(subprocess, "Popen", record)
    monkeypatch.setattr(threading.Timer, "start", no_thread)

    with pytest.raises(RuntimeError):
        _read(_request(_pdf()))

    assert [process.poll() is not None for process in started] == [True]


def _scan_worker(folder: Path, text_reply: str, scan_body: str = "") -> Path:
    """Answers the text mode with ``text_reply``; the scan mode runs ``scan_body``, then refuses."""
    body = f"""
    import json
    mode = sys.argv[3]
    (here / ("argv-" + mode)).write_text(repr(sys.argv[1:]), encoding="utf-8")
    sys.stdin.buffer.read()
    if mode == "text":
        reply = {{"error": {text_reply!r}}}
    else:
{textwrap.indent(textwrap.dedent(scan_body), " " * 8)}
        reply = {{"error": "PDF_UNREADABLE: stopped by the test"}}
    sys.stdout.buffer.write(json.dumps(reply).encode("ascii"))
    """
    return fake_worker(folder, body)


SCANNED = "PDF_SCANNED: page 1 is an image without selectable text"


def test_a_scanned_pdf_is_read_again_in_scan_mode_with_the_scan_limits(tmp_path: Path) -> None:
    reader = PdfReader(worker_path=_scan_worker(tmp_path, SCANNED))

    with pytest.raises(StatementParseError, match="^PDF_UNREADABLE: "):
        _read(_request(_pdf()), reader)

    assert (tmp_path / "argv-text").read_text() == repr(
        [str(reader._text.limits.memory_bytes), str(reader._text.limits.cpu_seconds), "text"]
    )
    assert (tmp_path / "argv-scan").read_text() == repr(
        [str(SCAN_LIMITS.memory_bytes), str(SCAN_LIMITS.cpu_seconds), "scan"]
    )


@pytest.mark.parametrize("text_reply", ["PDF_PASSWORD_REQUIRED: needs one", "PDF_UNREADABLE: damaged"])
def test_other_refusals_are_not_read_again_in_scan_mode(tmp_path: Path, text_reply: str) -> None:
    reader = PdfReader(worker_path=_scan_worker(tmp_path, text_reply))

    with pytest.raises(StatementParseError):
        _read(_request(_pdf()), reader)

    assert (tmp_path / "argv-text").exists()
    assert not (tmp_path / "argv-scan").exists()


def test_a_second_scan_while_one_runs_is_turned_away(tmp_path: Path) -> None:
    body = """
    (here / "scan-started").touch()
    while not (here / "release").exists():
        time.sleep(0.02)
    """
    reader = PdfReader(worker_path=_scan_worker(tmp_path, SCANNED, body))

    async def first() -> None:
        with pytest.raises(StatementParseError, match="^PDF_UNREADABLE: "):
            await reader.read(_request(_pdf()))

    async def scenario() -> None:
        async with anyio.create_task_group() as group:
            group.start_soon(first)
            with anyio.fail_after(30):
                while not (tmp_path / "scan-started").exists():
                    await anyio.sleep(0.02)
            with pytest.raises(PdfReaderBusyError):
                await reader.read(_request(_pdf()))
            (tmp_path / "release").touch()

    anyio.run(scenario)


def test_an_ordinary_pdf_is_read_while_a_scan_runs(tmp_path: Path) -> None:
    body = """
    (here / "scan-started").touch()
    while not (here / "release").exists():
        time.sleep(0.02)
    """
    scan_routed = f"""
    import io, json, types
    data = sys.stdin.buffer.read()
    if json.loads(data.partition(b"\\n")[0])["filename"] == "scan.pdf":
        mode = sys.argv[3]
        if mode == "scan":
{textwrap.indent(textwrap.dedent(body), " " * 12)}
        sys.stdout.buffer.write(json.dumps({{"error": {SCANNED!r}}}).encode("ascii"))
    else:
        sys.stdin = types.SimpleNamespace(buffer=io.BytesIO(data))
        runpy.run_path({str(WORKER_PATH)!r}, run_name="__main__")
    """
    reader = PdfReader(worker_path=fake_worker(tmp_path, scan_routed))
    ordinary = _request(_pdf(rows=4))
    scanned = ReadRequest(_pdf(rows=4), "scan.pdf", None, False)

    async def scan() -> None:
        with pytest.raises(StatementParseError, match="^PDF_SCANNED: |^PDF_READER_FAILED: "):
            await reader.read(scanned)

    async def scenario() -> ReadResult:
        async with anyio.create_task_group() as group:
            group.start_soon(scan)
            with anyio.fail_after(30):
                while not (tmp_path / "scan-started").exists():
                    await anyio.sleep(0.02)
            result = await reader.read(ordinary)
            (tmp_path / "release").touch()
        return result

    result = anyio.run(scenario)

    assert result.parsed == _in_process(_pdf(rows=4))
