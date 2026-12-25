"""The limits a PDF worker puts on itself. They cannot be undone, so each case runs in its own process."""

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from app.ingestion.pdf_protocol import ReadRequest, encode_request
from app.ingestion.pdf_reader import WORKER_PATH
from tests.statement_pdfs import (
    StatementSpec,
    make_statement_pdf,
    sample_rows,
)

BACKEND = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
# RLIMIT_AS counts reserved address space, so POSIX needs more room than a Windows commit limit.
LIMIT = (256 if sys.platform == "win32" else 1024) * MIB

PRELUDE = f"""
import sys
sys.path.insert(0, {str(BACKEND)!r})
from app.ingestion.pdf_limits import apply_limits, peak_memory_bytes
"""


def _run(body: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-I", "-c", PRELUDE + body]
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)


def test_memory_beyond_the_limit_cannot_be_allocated() -> None:
    result = _run(
        f"""
apply_limits({LIMIT}, 30)
try:
    bytearray({LIMIT * 2})
except MemoryError:
    print("refused")
print(peak_memory_bytes() > 0)
"""
    )

    assert result.stdout.split() == ["refused", "True"], result.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows only")
def test_a_limited_process_cannot_start_another_on_windows() -> None:
    result = _run(
        f"""
import subprocess
apply_limits({LIMIT}, 30)
try:
    subprocess.run([sys.executable, "-c", "pass"])
except OSError:
    print("refused")
"""
    )

    assert result.stdout.split() == ["refused"], result.stderr


def test_using_up_the_cpu_time_ends_the_process() -> None:
    result = _run(f"apply_limits({LIMIT}, 1)\nwhile True:\n    pass\n")

    assert result.returncode != 0


def test_limits_that_cannot_be_applied_raise() -> None:
    result = _run(
        """
try:
    apply_limits(-1, -1)
except (OSError, ValueError, OverflowError):
    print("raised")
"""
    )

    assert result.stdout.split() == ["raised"], result.stderr


def test_the_module_needs_neither_the_pdf_library_nor_the_app() -> None:
    result = _run(
        'print(sorted(m for m in sys.modules if m.startswith(("fitz", "pymupdf"))))\n'
        'print(sorted(m for m in sys.modules if m.startswith("app.")))\n'
    )

    assert result.stdout.splitlines() == ["[]", "['app.ingestion', 'app.ingestion.pdf_limits']"]


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows only")


@windows_only
def test_a_refused_allocation_is_reported_although_the_peak_stays_low() -> None:
    # Repeated, so that a message arriving late would show as a False.
    result = _run(
        f"""
from app.ingestion.pdf_limits import memory_limit_was_hit
apply_limits({LIMIT}, 30)
print(memory_limit_was_hit())
try:
    bytearray(400 * {MIB})
except MemoryError:
    print(memory_limit_was_hit())
print(peak_memory_bytes() < {LIMIT} // 2, memory_limit_was_hit())
"""
    )

    assert result.stdout.split() == ["False", "True", "True", "True"], result.stderr


def test_reading_a_normal_statement_does_not_hit_the_limit(tmp_path: Path) -> None:
    path = tmp_path / "statement.pdf"
    path.write_bytes(_statement())
    result = _run(
        f"""
from app.ingestion.pdf_limits import memory_limit_was_hit
apply_limits({LIMIT}, 30)
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.pdf_text import ran_out_of_memory, take_warnings
content = open({str(path)!r}, "rb").read()
parser = next(p for p in BANK_PDF_PARSERS if p.can_parse(content, "s.pdf"))
parser.parse(content, "s.pdf")
take_warnings()
print(memory_limit_was_hit(), ran_out_of_memory())
"""
    )

    assert result.stdout.split() == ["False", "False"], result.stderr


def _statement() -> bytes:
    rows = sample_rows(6, date(2026, 1, 1), seed=3)
    spec = StatementSpec(
        bank="HDFC", rows=rows, opening_minor=1_000_000, start=date(2026, 1, 1), end=date(2026, 1, 31)
    )
    return make_statement_pdf(spec)


# Each makes one step of applying the limits fail, inside the limited process.
if sys.platform == "win32":
    _SET = "original = pdf_limits._kernel32.SetInformationJobObject\n" + (
        "pdf_limits._kernel32.SetInformationJobObject = "
        "lambda job, kind, *rest: 0 if kind == {kind} else original(job, kind, *rest)"
    )
    FAILURES = {
        "job": "pdf_limits._kernel32.CreateJobObjectW = lambda *_: None",
        "limits": _SET.format(kind=9),
        "port": "pdf_limits._kernel32.CreateIoCompletionPort = lambda *_: None",
        "port association": _SET.format(kind=7),
        "assignment": "pdf_limits._kernel32.AssignProcessToJobObject = lambda *_: 0",
    }
else:
    FAILURES = {
        "setrlimit": "def refuse(*_):\n    raise OSError('refused')\npdf_limits.resource.setrlimit = refuse"
    }


@pytest.mark.parametrize("sabotage", FAILURES.values(), ids=FAILURES.keys())
def test_a_step_that_fails_raises(sabotage: str) -> None:
    result = _run(
        f"""
from app.ingestion import pdf_limits
{sabotage}
try:
    apply_limits({LIMIT}, 30)
except OSError:
    print("raised")
"""
    )

    assert result.stdout.split() == ["raised"], result.stderr


@pytest.mark.parametrize("sabotage", [None, *FAILURES.values()], ids=["control", *FAILURES.keys()])
def test_a_worker_without_limits_gives_up_before_loading_the_pdf_library(
    tmp_path: Path, sabotage: str | None
) -> None:
    marker = tmp_path / "loaded"
    script = tmp_path / "sabotaged_worker.py"
    script.write_text(
        f"""
import runpy, sys
from pathlib import Path
sys.path.insert(0, {str(BACKEND)!r})
from app.ingestion import pdf_limits

class Watch:
    def find_spec(self, name, path=None, target=None):
        if name in ("fitz", "pymupdf"):
            Path({str(marker)!r}).touch()

sys.meta_path.insert(0, Watch())
{sabotage or ""}
runpy.run_path({str(WORKER_PATH)!r}, run_name="__main__")
""",
        encoding="utf-8",
    )
    request = encode_request(ReadRequest(_statement(), "s.pdf", None, False))

    result = subprocess.run(
        [sys.executable, "-I", "-W", "ignore", str(script), str(LIMIT), "30", "text"],
        input=request,
        capture_output=True,
        timeout=60,
        check=False,
    )

    if sabotage is None:  # proves the watch sees a normal run load the library
        assert (result.returncode, marker.exists()) == (0, True), result.stderr
    else:
        assert result.returncode != 0
        assert result.stdout == b""
        assert not marker.exists()
