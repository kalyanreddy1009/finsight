"""The limits a PDF worker puts on itself. They cannot be undone, so each case runs in its own process."""

import subprocess
import sys
from pathlib import Path

import pytest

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
