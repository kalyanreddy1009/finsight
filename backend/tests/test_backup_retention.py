"""Good backups must not be lost: future stamps, degraded backups, missing folders and leftovers."""

import os
import shutil
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from app.backup import BackupError, create_backup, latest_backup, service
from app.backup.retention import deletable
from tests.test_backup_helpers import (
    DOCUMENT_SHA,
    NAME,
    NOW,
    add_entry,
    assert_no_staging,
    fake_encrypt,
    files_in,
    make_settings,
)

FUTURE = ["finsight-20270101T000000Z.tar.age", "finsight-20270102T000000Z.tar.age"]


def run(settings, second=0, encryptor=fake_encrypt):
    return create_backup(settings, encryptor, lambda: NOW + timedelta(seconds=second))


def name_at(second: int) -> str:
    return f"finsight-20260102T0304{5 + second:02d}Z.tar.age"


def sql(settings, *statements):
    with closing(sqlite3.connect(settings.db_path, isolation_level=None)) as conn:
        triggers = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")]
        for statement in [*(f"DROP TRIGGER {name}" for name in triggers), *statements]:
            conn.execute(statement)


def test_future_stamped_files_never_push_out_real_backups(tmp_path):
    settings = make_settings(tmp_path, backup_keep=2)
    folder = tmp_path / "backups"
    for name in FUTURE:
        (folder / name).write_text("from a wrong clock")

    results = [run(settings, second) for second in range(3)]

    assert files_in(folder) == sorted([name_at(1), name_at(2), *FUTURE])
    assert any(FUTURE[0] in problem for problem in results[-1].retention_errors)


def test_latest_backup_ignores_stamps_well_after_now(tmp_path):
    settings = make_settings(tmp_path)
    run(settings)
    (tmp_path / "backups" / FUTURE[0]).write_text("x")

    assert latest_backup(settings, NOW).name == NAME
    assert latest_backup(settings, NOW - timedelta(minutes=4)).name == NAME
    assert latest_backup(settings, NOW - timedelta(minutes=6)) is None
    assert latest_backup(settings) is not None


def test_the_new_backup_is_never_a_deletion_candidate(tmp_path):
    (tmp_path / NAME).write_text("x")

    assert deletable(tmp_path, 0, NAME) == []


def lose_master_key(settings, tmp_path):
    return settings.model_copy(update={"master_key": None})


def lose_document(settings, tmp_path):
    (tmp_path / "docs_store" / DOCUMENT_SHA[:2] / f"{DOCUMENT_SHA}.bin").unlink()
    return settings


def damage_document(settings, tmp_path):
    (tmp_path / "docs_store" / DOCUMENT_SHA[:2] / f"{DOCUMENT_SHA}.bin").write_bytes(b"x" * 200)
    return settings


def lose_entries(settings, tmp_path):
    sql(settings, "DELETE FROM journal_lines", "DELETE FROM journal_entries")
    return settings


@pytest.mark.parametrize("degrade", [lose_master_key, lose_document, damage_document, lose_entries])
def test_a_worse_backup_is_saved_but_nothing_is_pruned_on_any_later_night(tmp_path, degrade):
    settings = make_settings(tmp_path, backup_keep=1)
    run(settings)
    degraded = degrade(settings, tmp_path)

    for second in (1, 2):
        assert run(degraded, second).retention_errors

    assert files_in(tmp_path / "backups") == [NAME, name_at(1), name_at(2)]


def test_an_equal_backup_prunes_recorded_older_ones(tmp_path):
    settings = make_settings(tmp_path, backup_keep=1)
    run(settings)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.row_factory = sqlite3.Row
        add_entry(conn, "entry-2")

    assert run(settings, 1).retention_errors == ()
    assert files_in(tmp_path / "backups") == [name_at(1)]


def test_backups_this_database_did_not_record_are_never_deleted(tmp_path):
    (tmp_path / "old").mkdir()
    (tmp_path / "new").mkdir()
    old = make_settings(tmp_path / "old", backup_keep=1)
    run(old)
    new = make_settings(tmp_path / "new", backup_keep=1, backup_dir=old.backup_dir)

    result = run(new, 1)

    assert result.retention_errors
    assert files_in(Path(old.backup_dir)) == [NAME, name_at(1)]


def test_an_older_audit_row_without_the_key_field_does_not_block(tmp_path):
    settings = make_settings(tmp_path, backup_keep=1)
    run(settings)
    value = "json_remove(metadata_json, '$.master_key_included')"
    remove_field = f"UPDATE audit_events SET metadata_json = {value}"
    sql(settings, f"{remove_field} WHERE event_type = 'BACKUP_CREATED'")

    assert run(settings.model_copy(update={"master_key": None}), 1).retention_errors == ()
    assert files_in(tmp_path / "backups") == [name_at(1)]


def test_missing_documents_folder_with_statements_is_refused(tmp_path):
    settings = make_settings(tmp_path, docs_dir=str(tmp_path / "wrong"))

    with pytest.raises(BackupError) as caught:
        run(settings)

    assert caught.value.code == "DOCS_DIR_MISSING"
    assert files_in(tmp_path / "backups") == []


def test_missing_backup_folder_is_refused_and_not_created(tmp_path):
    settings = make_settings(tmp_path, backup_dir=str(tmp_path / "unplugged"))

    with pytest.raises(BackupError) as caught:
        run(settings)

    assert caught.value.code == "BACKUP_DIR_NOT_FOUND"
    assert not (tmp_path / "unplugged").exists()


def test_missing_copy_folder_is_reported_and_not_created(tmp_path):
    settings = make_settings(tmp_path, backup_copy_dir=str(tmp_path / "unplugged"))

    result = run(settings)

    assert "does not exist" in result.copy_error
    assert not (tmp_path / "unplugged").exists()
    assert files_in(tmp_path / "backups") == [NAME]


def test_a_failed_copy_leaves_the_copy_folder_unpruned(tmp_path, monkeypatch):
    (tmp_path / "disk2").mkdir()
    settings = make_settings(tmp_path, backup_copy_dir=str(tmp_path / "disk2"), backup_keep=2)
    run(settings)
    run(settings, 1)

    def fail(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(service, "copy_verified", fail)
    result = run(settings.model_copy(update={"backup_keep": 1}), 2)

    assert result.copy_error
    assert files_in(tmp_path / "disk2") == [NAME, name_at(1)]
    assert files_in(tmp_path / "backups") == [name_at(2)]


def test_staging_is_never_inside_a_backup_folder(tmp_path):
    (tmp_path / "disk2").mkdir()
    settings = make_settings(tmp_path, backup_copy_dir=str(tmp_path / "disk2"))
    seen = []

    def watching(source, target):
        seen.append(source.resolve())
        for folder in ("backups", "disk2"):
            assert not source.resolve().is_relative_to((tmp_path / folder).resolve())
            assert files_in(tmp_path / folder) == []
        fake_encrypt(source, target)

    run(settings, encryptor=watching)

    assert seen[0].is_relative_to((tmp_path / "data").resolve())


@pytest.fixture
def stuck_folders(monkeypatch):
    def fail(path, *args, **kwargs):
        raise PermissionError(13, "Access is denied", str(path))

    monkeypatch.setattr(shutil, "rmtree", fail)


def test_staging_that_cannot_be_removed_is_a_warning(tmp_path, stuck_folders):
    settings = make_settings(tmp_path)

    first = run(settings)
    second = run(settings, 1)  # the leftover from the first run does not block

    for result in (first, second):
        assert any("unencrypted" in warning for warning in result.warnings)
        assert str(tmp_path) not in " ".join(result.warnings)
    assert len(files_in(tmp_path / "backups")) == 2


def test_staging_that_cannot_be_removed_does_not_hide_the_real_error(tmp_path, stuck_folders, caplog):
    def broken(source, target):
        raise RuntimeError("no")

    with pytest.raises(BackupError) as caught:
        run(make_settings(tmp_path), encryptor=broken)

    assert caught.value.code == "ENCRYPTION_FAILED"
    assert "unencrypted" in caplog.text and str(tmp_path) not in caplog.text


def test_only_old_partial_files_with_our_exact_name_are_removed(tmp_path):
    (tmp_path / "disk2").mkdir()
    settings = make_settings(tmp_path, backup_copy_dir=str(tmp_path / "disk2"))
    stale = f".{NAME}.{'a' * 32}.partial"
    fresh = f".{NAME}.{'b' * 32}.partial"
    others = [f".{NAME}.abc.partial", f"{NAME}.{'a' * 32}.partial", "video.partial"]
    for folder in (tmp_path / "backups", tmp_path / "disk2"):
        for name, age in [(stale, 2), (fresh, 0), *((other, 2) for other in others)]:
            (folder / name).write_text("x")
            stamp = (NOW - timedelta(days=age, hours=1)).timestamp()
            os.utime(folder / name, (stamp, stamp))

    run(settings)

    for folder in (tmp_path / "backups", tmp_path / "disk2"):
        assert files_in(folder) == sorted([NAME, fresh, *others])
    assert_no_staging(settings)
