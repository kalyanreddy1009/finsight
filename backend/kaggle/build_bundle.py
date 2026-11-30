"""Builds the Kaggle upload folders for the pilot: the code bundle and the synthetic dataset.

Usage (from backend/):
    python kaggle/build_bundle.py bundle                  # code bundle -> kaggle_out/bundle
    python kaggle/build_bundle.py data                    # finetune_data/d1 -> kaggle_out/d1
    python kaggle/build_bundle.py data --allow-holdout    # sealed holdout, eval-only uploads

The data mode refuses any folder whose manifest.json is missing, not marked synthetic, or marked as a
holdout (unless --allow-holdout, which needs a holdout manifest), and any file outside the dataset
allow-list. Links (symlinks and junctions) and paths that resolve outside their source folder are refused
in both modes. Each folder is walked once; only that validated list is copied, and the copied data folder
is verified again before it is kept.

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
from collections.abc import Iterable
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
OUT_ROOT = BACKEND / "kaggle_out"
BUNDLE_DIR = OUT_ROOT / "bundle"
DATA_SRC = BACKEND / "finetune_data" / "d1"
DATA_DIR = OUT_ROOT / "d1"
VARIANTS_SRC = BACKEND / "finetune_data" / "v"
VARIANT_NAME_RE = re.compile(r"[a-z]+")
BUNDLE_SOURCES = ("app", "finetune", "scripts")
BUNDLE_SUFFIXES = (".py", ".sql")  # .sql: app/database/migrations is read at runtime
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

# (source file, path relative to the output folder)
Pair = tuple[Path, Path]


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


def _refuse_link(path: Path, root: Path) -> None:
    """Raise BundleError if path is a symlink or junction, or resolves outside root."""
    if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(root.resolve()):
        raise BundleError(f"link or path outside its source folder refused: {path}")


def _collect(root: Path, current: Path, pairs: list[Pair]) -> None:
    for entry in sorted(current.iterdir()):
        _refuse_link(entry, root)
        if entry.is_dir():
            _collect(root, entry, pairs)
        elif entry.is_file():
            pairs.append((entry, entry.relative_to(root)))


def _snapshot(root: Path) -> list[Pair]:
    """Walk root once, without following links. Every regular file is returned as (source, relative path).
    A link anywhere under root, or a path resolving outside it, raises BundleError."""
    _refuse_link(root, root.parent)
    pairs: list[Pair] = []
    _collect(root, root, pairs)
    return pairs


def _copy_pairs(pairs: Iterable[Pair], target_root: Path) -> None:
    for source, relative in pairs:
        target = target_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)


def _is_bundle_source(relative: Path) -> bool:
    """Allow-list for the code bundle: Python and SQL files outside excluded folders (lowercased names)."""
    return relative.name.lower().endswith(BUNDLE_SUFFIXES) and not _is_excluded_path(relative)


def _bundle_pairs() -> list[Pair]:
    pairs: list[Pair] = []
    for source in BUNDLE_SOURCES:
        root = BACKEND / source
        if not root.is_dir():
            raise BundleError(f"missing folder backend/{source}")
        for path, relative in _snapshot(root):
            if _is_bundle_source(relative):
                pairs.append((path, Path(source) / relative))
    for name in BUNDLE_FILES:
        path = BACKEND / name
        if path.is_symlink() or path.is_junction() or path.exists():
            _refuse_link(path, BACKEND)
        if path.is_file():
            pairs.append((path, Path(name)))
        elif name != ".python-version":
            raise BundleError(f"missing backend/{name}")
    return pairs


def _scan(files: Iterable[Path]) -> list[str]:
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


def _read_manifest(folder: Path) -> dict:
    manifest_path = folder / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BundleError(f"manifest.json cannot be read: {error}") from error
    if not isinstance(manifest, dict):
        raise BundleError("manifest.json is not a JSON object")
    return manifest


def _verify_dataset(folder: Path, relatives: list[Path], allow_holdout: bool) -> None:
    """Raise BundleError unless the listed files of a dataset folder may go to Kaggle. The manifest is read
    from the folder itself, so calling this again on a copy checks the copy."""
    names = sorted(relative.as_posix() for relative in relatives)
    if MANIFEST_NAME not in names:
        raise BundleError("missing manifest.json in finetune_data/d1; run finetune.build_dataset first")
    manifest = _read_manifest(folder)
    if manifest.get("synthetic") is not True:
        raise BundleError("manifest.json does not mark the data as synthetic; refusing to upload")
    if allow_holdout and manifest.get("holdout") is not True:
        raise BundleError("--allow-holdout is only for holdout datasets")
    if manifest.get("holdout") is not False and not allow_holdout:
        raise BundleError(
            "manifest.json marks the data as a sealed holdout; refusing to upload "
            "(use --allow-holdout only for eval-only uploads)"
        )
    if HOLDOUT_NOTE_FILE in names and not allow_holdout:
        raise BundleError(f"{HOLDOUT_NOTE_FILE} is present; refusing to upload a sealed holdout")
    stray = [
        name
        for name in names
        if Path(name).suffix.lower() in DATABASE_SUFFIXES and Path(name).parts[0] != LEDGERS_DIR
    ]
    if stray:
        raise BundleError("database files outside ledgers/; refusing to upload: " + ", ".join(stray))
    disallowed = [name for name in names if not _is_allowed_data_file(Path(name), allow_holdout)]
    if disallowed:
        raise BundleError(
            "files not allowed in the dataset upload; refusing to upload: " + ", ".join(disallowed)
        )


def build_bundle() -> Path:
    pairs = _bundle_pairs()
    hits = _scan(source for source, _ in pairs)
    if hits:
        raise BundleError("secret-like text found; remove it before bundling: " + ", ".join(hits))
    username = kaggle_username()
    _fresh_dir(BUNDLE_DIR)
    _copy_pairs(pairs, BUNDLE_DIR)
    _write_metadata(BUNDLE_DIR, "finsight-bundle", f"{username}/finsight-bundle")
    return BUNDLE_DIR


def _data_paths(variant: str | None) -> tuple[Path, Path, str]:
    """Source folder, output folder and Kaggle dataset name for d1 (default) or a named variant."""
    if variant is None:
        return DATA_SRC, DATA_DIR, "finsight-synth-d1"
    if not VARIANT_NAME_RE.fullmatch(variant):
        raise BundleError(f"invalid variant name {variant!r}; use lowercase letters only")
    return VARIANTS_SRC / variant, OUT_ROOT / variant, f"finsight-synth-{variant}"


def build_data(allow_holdout: bool = False, variant: str | None = None) -> Path:
    src, dest, name = _data_paths(variant)
    if not src.is_dir():
        raise BundleError(f"missing {src}; run finetune.build_dataset first")
    pairs = _snapshot(src)
    _verify_dataset(src, [relative for _, relative in pairs], allow_holdout)
    username = kaggle_username()
    _fresh_dir(dest)
    _copy_pairs(pairs, dest)
    try:
        copied = [relative for _, relative in _snapshot(dest)]
        _verify_dataset(dest, copied, allow_holdout)
    except BundleError:
        shutil.rmtree(dest)
        raise
    _write_metadata(dest, name, f"{username}/{name}")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Kaggle upload folders for the FinSight pilot.")
    parser.add_argument("mode", choices=("bundle", "data"))
    parser.add_argument(
        "--allow-holdout",
        action="store_true",
        help="data mode only: allow a sealed holdout, for eval-only uploads",
    )
    parser.add_argument("--variant", help="data mode only: upload finetune_data/v/<variant> instead of d1")
    args = parser.parse_args(argv)
    if args.allow_holdout and args.mode != "data":
        parser.error("--allow-holdout applies to the data mode only.")
    if args.variant and args.mode != "data":
        parser.error("--variant applies to the data mode only.")
    try:
        folder = (
            build_bundle()
            if args.mode == "bundle"
            else build_data(allow_holdout=args.allow_holdout, variant=args.variant)
        )
    except BundleError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {folder.relative_to(BACKEND)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
