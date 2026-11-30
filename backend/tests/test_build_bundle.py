"""Tests for the Kaggle upload builder: data folders are refused unless synthetic and not a holdout, links
and escaping paths fail closed, and only an allow-listed set of files reaches either upload."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BUILD_BUNDLE_PATH = Path(__file__).resolve().parents[1] / "kaggle" / "build_bundle.py"
_spec = importlib.util.spec_from_file_location("build_bundle", BUILD_BUNDLE_PATH)
bb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bb)

CLEAN_MANIFEST = {"synthetic": True, "holdout": False, "variant": "base"}


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    """A synthetic dataset folder with a ledger, redirected into tmp_path for both source and output."""
    src = tmp_path / "d1"
    (src / "ledgers").mkdir(parents=True)
    (src / "manifest.json").write_text(json.dumps(CLEAN_MANIFEST), encoding="utf-8")
    (src / "train.jsonl").write_text('{"question": "q"}\n', encoding="utf-8")
    (src / "ledgers" / "ledger_0.db").write_bytes(b"sqlite-ish")
    out = tmp_path / "out" / "d1"
    monkeypatch.setattr(bb, "BACKEND", tmp_path)
    monkeypatch.setattr(bb, "DATA_SRC", src)
    monkeypatch.setattr(bb, "DATA_DIR", out)
    monkeypatch.setattr(bb, "kaggle_username", lambda: "tester")
    return src, out


def _write_manifest(src: Path, manifest: dict) -> None:
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _make_junction(link: Path, target: Path) -> None:
    """Create a Windows junction (no admin needed). Skips the test if it cannot be created."""
    if sys.platform != "win32":
        pytest.skip("junctions are a Windows feature")
    try:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("junction creation is not permitted on this machine")


def test_clean_synthetic_dataset_is_copied_with_its_ledgers(dataset):
    _, out = dataset
    assert bb.build_data() == out
    assert (out / "train.jsonl").read_text(encoding="utf-8") == '{"question": "q"}\n'
    assert (out / "ledgers" / "ledger_0.db").exists()
    metadata = json.loads((out / "dataset-metadata.json").read_text(encoding="utf-8"))
    assert metadata["id"] == "tester/finsight-synth-d1"


def test_missing_manifest_is_refused_and_nothing_is_copied(dataset):
    src, out = dataset
    (src / "manifest.json").unlink()
    with pytest.raises(bb.BundleError, match="missing manifest.json"):
        bb.build_data()
    assert not out.exists()


def test_unreadable_manifest_is_refused_and_nothing_is_copied(dataset):
    src, out = dataset
    (src / "manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(bb.BundleError, match="cannot be read"):
        bb.build_data()
    assert not out.exists()


@pytest.mark.parametrize("manifest", [{"synthetic": False, "holdout": False}, {"holdout": False}])
def test_manifest_not_marked_synthetic_is_refused(dataset, manifest):
    src, out = dataset
    _write_manifest(src, manifest)
    with pytest.raises(bb.BundleError, match="not mark the data as synthetic"):
        bb.build_data()
    assert not out.exists()


def test_holdout_manifest_is_refused_without_the_allow_flag(dataset):
    src, out = dataset
    _write_manifest(src, {"synthetic": True, "holdout": True})
    with pytest.raises(bb.BundleError, match="sealed holdout"):
        bb.build_data()
    assert not out.exists()


def test_manifest_without_a_holdout_value_is_refused(dataset):
    src, out = dataset
    _write_manifest(src, {"synthetic": True})
    with pytest.raises(bb.BundleError, match="sealed holdout"):
        bb.build_data()
    assert not out.exists()


def test_holdout_manifest_is_uploaded_with_the_allow_flag(dataset):
    src, out = dataset
    _write_manifest(src, {"synthetic": True, "holdout": True})
    assert bb.build_data(allow_holdout=True) == out
    assert (out / "manifest.json").exists()


def test_allow_holdout_is_refused_for_a_non_holdout_dataset(dataset):
    _, out = dataset
    with pytest.raises(bb.BundleError, match="only for holdout datasets"):
        bb.build_data(allow_holdout=True)
    assert not out.exists()


def test_holdout_do_not_train_note_is_refused_without_the_allow_flag(dataset):
    src, out = dataset
    (src / bb.HOLDOUT_NOTE_FILE).write_text("Sealed holdout.\n", encoding="utf-8")
    with pytest.raises(bb.BundleError, match="HOLDOUT_DO_NOT_TRAIN"):
        bb.build_data()
    assert not out.exists()


def test_holdout_do_not_train_note_is_uploaded_with_the_allow_flag(dataset):
    src, out = dataset
    _write_manifest(src, {"synthetic": True, "holdout": True})
    (src / bb.HOLDOUT_NOTE_FILE).write_text("Sealed holdout.\n", encoding="utf-8")
    bb.build_data(allow_holdout=True)
    assert (out / bb.HOLDOUT_NOTE_FILE).exists()


@pytest.mark.parametrize("relative", ["stray.db", "notes/old.sqlite", "ledgers_old/ledger_9.db"])
def test_database_outside_ledgers_is_refused_and_nothing_is_copied(dataset, relative):
    src, out = dataset
    stray = src / relative
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"real data")
    with pytest.raises(bb.BundleError, match="outside ledgers"):
        bb.build_data()
    assert not out.exists()


def test_database_outside_ledgers_is_refused_even_with_the_allow_flag(dataset):
    src, out = dataset
    _write_manifest(src, {"synthetic": True, "holdout": True})
    (src / "stray.db").write_bytes(b"real data")
    with pytest.raises(bb.BundleError, match="outside ledgers"):
        bb.build_data(allow_holdout=True)
    assert not out.exists()


@pytest.mark.parametrize(
    "relative",
    [
        ".env",
        "server.pem",
        "table.csv",
        "notes.txt",
        "ledgers/notes.txt",
        "ledgers/sub/x.db",
        "reports/a.jsonl",
    ],
)
def test_file_outside_the_allow_list_is_refused_and_nothing_is_copied(dataset, relative):
    src, out = dataset
    extra = src / relative
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("not for upload", encoding="utf-8")
    with pytest.raises(bb.BundleError, match="not allowed") as error:
        bb.build_data()
    assert relative in str(error.value)
    assert not out.exists()


def test_nested_folder_other_than_ledgers_is_refused(dataset):
    src, out = dataset
    (src / "scratch" / "deeper").mkdir(parents=True)
    (src / "scratch" / "deeper" / "part.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(bb.BundleError, match="scratch/deeper/part.jsonl"):
        bb.build_data()
    assert not out.exists()


def test_built_layout_with_every_split_and_ledgers_is_accepted(dataset):
    src, out = dataset
    for name in ("val.jsonl", "test.jsonl", "test_quick.jsonl"):
        (src / name).write_text("{}\n", encoding="utf-8")
    (src / "ledgers" / "ledger_1.db").write_bytes(b"sqlite-ish")
    bb.build_data()
    copied = sorted(path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file())
    assert copied == [
        "dataset-metadata.json",
        "ledgers/ledger_0.db",
        "ledgers/ledger_1.db",
        "manifest.json",
        "test.jsonl",
        "test_quick.jsonl",
        "train.jsonl",
        "val.jsonl",
    ]


def test_manifest_changed_during_the_copy_is_caught_and_the_output_removed(dataset, monkeypatch):
    src, out = dataset
    real_copy2 = shutil.copy2

    def tamper_with_manifest(source, target, **kwargs):
        real_copy2(source, target, **kwargs)
        if Path(target).name == bb.MANIFEST_NAME:
            _write_manifest(Path(target).parent, {"synthetic": True, "holdout": True})

    monkeypatch.setattr(bb.shutil, "copy2", tamper_with_manifest)
    with pytest.raises(bb.BundleError, match="sealed holdout"):
        bb.build_data()
    assert not out.exists()


def test_symlinked_file_fails_closed_and_nothing_is_copied(dataset, tmp_path):
    src, out = dataset
    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}\n", encoding="utf-8")
    try:
        (src / "link.jsonl").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is not permitted on this machine")
    with pytest.raises(bb.BundleError, match="link or path outside"):
        bb.build_data()
    assert not out.exists()


def test_symlinked_folder_fails_closed_and_nothing_is_copied(dataset, tmp_path):
    src, out = dataset
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "secret.txt").write_text("not part of the dataset", encoding="utf-8")
    try:
        (src / "linked").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is not permitted on this machine")
    with pytest.raises(bb.BundleError, match="linked"):
        bb.build_data()
    assert not out.exists()


def test_junction_in_the_dataset_fails_closed_and_nothing_is_copied(dataset, tmp_path):
    src, out = dataset
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "secret.txt").write_text("not part of the dataset", encoding="utf-8")
    _make_junction(src / "linked", elsewhere)
    with pytest.raises(bb.BundleError, match="linked"):
        bb.build_data()
    assert not out.exists()


def test_main_prints_the_refusal_and_returns_one(dataset, capsys):
    src, out = dataset
    _write_manifest(src, {"synthetic": True, "holdout": True})
    assert bb.main(["data"]) == 1
    assert "sealed holdout" in capsys.readouterr().err
    assert not out.exists()


def test_main_uploads_a_holdout_with_the_allow_flag(dataset):
    src, out = dataset
    _write_manifest(src, {"synthetic": True, "holdout": True})
    assert bb.main(["data", "--allow-holdout"]) == 0
    assert out.exists()


def test_allow_holdout_is_rejected_for_the_bundle_mode(capsys):
    with pytest.raises(SystemExit) as exit_info:
        bb.main(["bundle", "--allow-holdout"])
    assert exit_info.value.code == 2
    assert "data mode only" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name",
    [".env.local", "a.sqlite", "a.sqlite3", "a.pem", "a.key", "a.csv", "a.pdf", "a.xlsx", "a.db", "a.pyc"],
)
def test_data_and_secret_files_are_excluded_from_the_bundle(name):
    assert bb._is_excluded_path(Path("app") / name)


def test_ordinary_source_files_are_not_excluded_from_the_bundle():
    assert not bb._is_excluded_path(Path("app") / "main.py")


def _backend_with_bundle_files(root: Path) -> Path:
    """A fake backend with one .py and one .json file in each source folder, plus the top-level files."""
    for source in bb.BUNDLE_SOURCES:
        (root / source).mkdir(parents=True)
        (root / source / "keep.py").write_text("print('ok')\n", encoding="utf-8")
        (root / source / "data.json").write_text("{}\n", encoding="utf-8")
    (root / "app" / "database" / "migrations").mkdir(parents=True)
    migration = root / "app" / "database" / "migrations" / "0001_initial.sql"
    migration.write_text("select 1;\n", encoding="utf-8")
    (root / "app" / "tests").mkdir()
    (root / "app" / "tests" / "test_x.py").write_text("print('t')\n", encoding="utf-8")
    for name in ("pyproject.toml", "uv.lock", ".python-version"):
        (root / name).write_text("x\n", encoding="utf-8")
    return root


def test_bundle_allow_list_takes_python_and_sql_only(tmp_path, monkeypatch):
    backend = _backend_with_bundle_files(tmp_path / "backend")
    monkeypatch.setattr(bb, "BACKEND", backend)
    names = {relative.as_posix() for _, relative in bb._bundle_pairs()}
    assert names == {
        "app/keep.py",
        "app/database/migrations/0001_initial.sql",
        "finetune/keep.py",
        "scripts/keep.py",
        "pyproject.toml",
        "uv.lock",
        ".python-version",
    }


def test_bundle_symlink_fails_closed(tmp_path, monkeypatch):
    backend = _backend_with_bundle_files(tmp_path / "backend")
    outside = tmp_path / "outside.py"
    outside.write_text("print('outside')\n", encoding="utf-8")
    try:
        (backend / "app" / "linked.py").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is not permitted on this machine")
    monkeypatch.setattr(bb, "BACKEND", backend)
    with pytest.raises(bb.BundleError, match="linked.py"):
        bb._bundle_pairs()


def test_bundle_junction_fails_closed(tmp_path, monkeypatch):
    backend = _backend_with_bundle_files(tmp_path / "backend")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "outside.py").write_text("print('outside')\n", encoding="utf-8")
    _make_junction(backend / "app" / "linked_dir", elsewhere)
    monkeypatch.setattr(bb, "BACKEND", backend)
    with pytest.raises(bb.BundleError, match="linked_dir"):
        bb._bundle_pairs()


def test_data_paths_for_a_variant_use_the_variant_folder_and_dataset_name():
    src, dest, name = bb._data_paths("edge")
    assert (src.parent.name, src.name) == ("v", "edge")
    assert dest == bb.OUT_ROOT / "edge"
    assert name == "finsight-synth-edge"


@pytest.mark.parametrize("bad", ["../d1", "Edge", "edge/x", ""])
def test_data_paths_refuse_unsafe_variant_names(bad):
    with pytest.raises(bb.BundleError):
        bb._data_paths(bad)
