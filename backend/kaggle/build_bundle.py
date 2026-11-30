"""Builds the Kaggle upload folders for the pilot: the code bundle and the synthetic dataset.

Usage (from backend/):
    python kaggle/build_bundle.py bundle                  # code bundle -> kaggle_out/bundle
    python kaggle/build_bundle.py data                    # finetune_data/d1 -> kaggle_out/d1
    python kaggle/build_bundle.py data --allow-holdout    # sealed holdout, eval-only uploads

The data mode refuses any folder whose manifest.json is missing, not marked synthetic, or marked as a
holdout (unless --allow-holdout), and any database file outside ledgers/. Symlinks are never copied.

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
EXCLUDED_PATTERNS = (
    "*.pyc",
    "*.db",
    "*.db-wal",
    "*.db-shm",
    ".env.*",
    "*.sqlite",
    "*.sqlite3",
    "*.pem",
    "*.key",
    "*.csv",
    "*.pdf",
    "*.xlsx",
)
DATABASE_SUFFIXES = (".db", ".sqlite")
LEDGERS_DIR = "ledgers"
MANIFEST_NAME = "manifest.json"
HOLDOUT_NOTE_FILE = "HOLDOUT_DO_NOT_TRAIN"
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


def _under_symlink(path: Path, root: Path) -> bool:
    """True when the path, or any folder between root and the path, is a symlink."""
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _walk_files(root: Path) -> list[Path]:
    """Every regular file under root, sorted. Symlinks and anything reached through one are skipped."""
    return [
        path
        for path in sorted(root.rglob("*"))
        if not _under_symlink(path, root) and path.is_file()
    ]


def _bundle_files() -> list[Path]:
    files: list[Path] = []
    for source in BUNDLE_SOURCES:
        root = BACKEND / source
        if not root.is_dir():
            raise BundleError(f"missing folder backend/{source}")
        for path in _walk_files(root):
            if not _is_excluded_path(path.relative_to(BACKEND)):
                files.append(path)
    for name in BUNDLE_FILES:
        path = BACKEND / name
        if path.is_file() and not path.is_symlink():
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


def _is_allowed_data_file(relative: Path, allow_holdout: bool) -> bool:
    """Allow-list for the dataset upload: manifest.json, root *.jsonl, ledgers/*.db, and the holdout note
    only when allow_holdout. Nothing else, and no folder other than ledgers/."""
    if len(relative.parts) == 1:
        name = relative.name
        if name == MANIFEST_NAME:
            return True
        if name == HOLDOUT_NOTE_FILE:
            return allow_holdout
        return relative.suffix == ".jsonl"
    if len(relative.parts) == 2 and relative.parts[0] == LEDGERS_DIR:
        return relative.suffix == ".db"
    return False


def _check_dataset(folder: Path, allow_holdout: bool) -> None:
    """Raise BundleError unless the folder is synthetic data that may go to Kaggle. Copies nothing."""
    manifest_path = folder / MANIFEST_NAME
    if not manifest_path.is_file():
        raise BundleError("missing manifest.json in finetune_data/d1; run finetune.build_dataset first")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BundleError(f"manifest.json cannot be read: {error}") from error
    if not isinstance(manifest, dict) or manifest.get("synthetic") is not True:
        raise BundleError("manifest.json does not mark the data as synthetic; refusing to upload")
    if manifest.get("holdout") is not False and not allow_holdout:
        raise BundleError(
            "manifest.json marks the data as a sealed holdout; refusing to upload "
            "(use --allow-holdout only for eval-only uploads)"
        )
    if (folder / HOLDOUT_NOTE_FILE).exists() and not allow_holdout:
        raise BundleError(f"{HOLDOUT_NOTE_FILE} is present; refusing to upload a sealed holdout")
    stray = [
        path.relative_to(folder).as_posix()
        for path in _walk_files(folder)
        if path.suffix.lower() in DATABASE_SUFFIXES and path.relative_to(folder).parts[0] != LEDGERS_DIR
    ]
    if stray:
        raise BundleError("database files outside ledgers/; refusing to upload: " + ", ".join(stray))
    disallowed = [
        path.relative_to(folder).as_posix()
        for path in _walk_files(folder)
        if not _is_allowed_data_file(path.relative_to(folder), allow_holdout)
    ]
    if disallowed:
        raise BundleError(
            "files not allowed in the dataset upload; refusing to upload: " + ", ".join(disallowed)
        )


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


def build_data(allow_holdout: bool = False) -> Path:
    if not DATA_SRC.is_dir():
        raise BundleError("missing backend/finetune_data/d1; run finetune.build_dataset first")
    _check_dataset(DATA_SRC, allow_holdout)
    username = kaggle_username()
    _fresh_dir(DATA_DIR)
    for path in _walk_files(DATA_SRC):
        target = DATA_DIR / path.relative_to(DATA_SRC)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    _write_metadata(DATA_DIR, "finsight-synth-d1", f"{username}/finsight-synth-d1")
    return DATA_DIR


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Kaggle upload folders for the FinSight pilot.")
    parser.add_argument("mode", choices=("bundle", "data"))
    parser.add_argument(
        "--allow-holdout",
        action="store_true",
        help="data mode only: allow a sealed holdout, for eval-only uploads",
    )
    args = parser.parse_args(argv)
    if args.allow_holdout and args.mode != "data":
        parser.error("--allow-holdout applies to the data mode only.")
    try:
        folder = build_bundle() if args.mode == "bundle" else build_data(allow_holdout=args.allow_holdout)
    except BundleError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {folder.relative_to(BACKEND)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
