"""Builds the Kaggle upload folders for the pilot: the code bundle and the synthetic dataset.

Usage (from backend/):
    python kaggle/build_bundle.py bundle   # code bundle -> kaggle_out/bundle
    python kaggle/build_bundle.py data     # finetune_data/d1 -> kaggle_out/d1

Uses only the standard library. The Kaggle username is read from the username line of
`kaggle config view`; the output is never printed.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
OUT_ROOT = BACKEND / "kaggle_out"
BUNDLE_DIR = OUT_ROOT / "bundle"
DATA_SRC = BACKEND / "finetune_data" / "d1"
DATA_DIR = OUT_ROOT / "d1"
BUNDLE_SOURCES = ("app", "finetune", "scripts")
BUNDLE_FILES = ("pyproject.toml", "uv.lock", ".python-version")
EXCLUDED_NAMES = {"__pycache__", "docs_store", "tests", ".env"}
EXCLUDED_PATTERNS = ("*.pyc", "*.db", "*.db-wal", "*.db-shm")
SECRET_PATTERNS = (
    re.compile(r"""(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['"][^'"]{12,}"""),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"hf_[A-Za-z0-9]{30,}"),
    re.compile(r"KGAT_[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY"),
)


class BundleError(Exception):
    """A bundle cannot be built. The message says what to fix."""


def kaggle_username() -> str:
    exe = shutil.which("kaggle")
    if exe is None:
        raise BundleError("kaggle CLI not found on PATH")
    result = subprocess.run([exe, "config", "view"], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise BundleError("`kaggle config view` failed; check the Kaggle CLI login")
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("- username:"):
            name = stripped.split(":", 1)[1].strip()
            if name:
                return name
    raise BundleError("no username line in `kaggle config view`")


def _is_excluded_path(relative: Path) -> bool:
    """True when any folder or the file name is excluded (checked at every depth)."""
    if any(part in EXCLUDED_NAMES for part in relative.parts):
        return True
    return any(fnmatch.fnmatch(relative.name, pattern) for pattern in EXCLUDED_PATTERNS)


def _bundle_files() -> list[Path]:
    files: list[Path] = []
    for source in BUNDLE_SOURCES:
        root = BACKEND / source
        if not root.is_dir():
            raise BundleError(f"missing folder backend/{source}")
        for path in sorted(root.rglob("*")):
            if path.is_file() and not _is_excluded_path(path.relative_to(BACKEND)):
                files.append(path)
    for name in BUNDLE_FILES:
        path = BACKEND / name
        if path.is_file():
            files.append(path)
        elif name != ".python-version":
            raise BundleError(f"missing backend/{name}")
    return files


def _scan(files: list[Path]) -> list[str]:
    """Returns file:line locations of secret-looking text. Matched text is never returned."""
    hits: list[str] = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(lines, start=1):
            if any(pattern.search(line) for pattern in SECRET_PATTERNS):
                hits.append(f"{path.relative_to(BACKEND)}:{number}")
    return hits


def _fresh_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)


def _write_metadata(folder: Path, title: str, dataset_id: str) -> None:
    metadata = {"title": title, "id": dataset_id, "licenses": [{"name": "other"}]}
    (folder / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def build_bundle() -> Path:
    files = _bundle_files()
    hits = _scan(files)
    if hits:
        raise BundleError("secret-like text found; remove it before bundling: " + ", ".join(hits))
    username = kaggle_username()
    _fresh_dir(BUNDLE_DIR)
    for path in files:
        target = BUNDLE_DIR / path.relative_to(BACKEND)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    _write_metadata(BUNDLE_DIR, "finsight-bundle", f"{username}/finsight-bundle")
    return BUNDLE_DIR


def build_data() -> Path:
    if not DATA_SRC.is_dir():
        raise BundleError("missing backend/finetune_data/d1; run finetune.build_dataset first")
    username = kaggle_username()
    _fresh_dir(DATA_DIR)
    for path in sorted(DATA_SRC.iterdir()):
        if path.is_dir():
            shutil.copytree(path, DATA_DIR / path.name)
        else:
            shutil.copy2(path, DATA_DIR / path.name)
    _write_metadata(DATA_DIR, "finsight-synth-d1", f"{username}/finsight-synth-d1")
    return DATA_DIR


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Kaggle upload folders for the FinSight pilot.")
    parser.add_argument("mode", choices=("bundle", "data"))
    args = parser.parse_args(argv)
    try:
        folder = build_bundle() if args.mode == "bundle" else build_data()
    except BundleError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {folder.relative_to(BACKEND)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
