import json
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from app.backup import BackupError, create_backup, latest_backup, restore_backup, service
from app.backup.lock import backup_lock
from app.database.session import connect
from tests.test_backup_helpers import (
    DOCUMENT_SHA,
    MASTER_KEY,
    NAME,
    NOW,
    add_entry,
    assert_no_staging,
    fake_decrypt,
    fake_encrypt,
    files_in,
    make_settings,
)


def run(settings, encryptor=fake_encrypt, moment=NOW):
    return create_backup(settings, encryptor, lambda: moment)


def refused(settings, code, encryptor=fake_encrypt):
    with pytest.raises(BackupError) as caught:
        run(settings, encryptor)
    assert caught.value.code == code
    assert not Path(settings.backup_dir).exists() or files_in(Path(settings.backup_dir)) == []
    assert_no_staging(settings)


def damage(settings, *statements):
    with closing(sqlite3.connect(settings.db_path, isolation_level=None)) as conn:
        for statement in statements:
            conn.execute(statement)


def test_backup_is_written_recorded_and_leaves_no_plaintext(tmp_path):
    settings = make_settings(tmp_path)

    result = run(settings)

    assert result.name == NAME
    assert files_in(tmp_path / "backups") == [NAME]
    assert_no_staging(settings)
    assert (result.documents.included, result.documents.missing, result.documents.unreadable) == (1, 0, 0)
    with closing(connect(settings.db_path)) as conn:
        row = conn.execute("SELECT * FROM audit_events WHERE event_type = 'BACKUP_CREATED'").fetchone()
    assert json.loads(row["metadata_json"])["sha256"] == result.sha256
    assert MASTER_KEY.hex() not in str(dict(row))
    assert str(tmp_path) not in row["metadata_json"]
    assert latest_backup(settings).name == NAME


def test_entries_still_in_the_wal_are_in_the_backup(tmp_path):
    settings = make_settings(tmp_path)
    with closing(connect(settings.db_path)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        add_entry(writer, "entry-in-wal")
        assert Path(settings.db_path + "-wal").stat().st_size > 0
        result = run(settings)

    restore_backup(tmp_path / "backups" / result.name, fake_decrypt, tmp_path / "out")

    with closing(sqlite3.connect(tmp_path / "out" / "finsight.db")) as conn:
        assert conn.execute("SELECT 1 FROM journal_entries WHERE id = 'entry-in-wal'").fetchone()


def test_unbalanced_posted_entry_blocks_the_backup(tmp_path):
    settings = make_settings(tmp_path)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        triggers = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")]
    damage(settings, *[f"DROP TRIGGER {name}" for name in triggers])
    damage(settings, "UPDATE journal_lines SET signed_amount_minor = 600 WHERE signed_amount_minor = 500")

    refused(settings, "LEDGER_UNBALANCED")


def test_foreign_key_fault_blocks_the_backup(tmp_path):
    settings = make_settings(tmp_path)
    damage(settings, "PRAGMA foreign_keys = OFF", "UPDATE statements SET account_id = 'nobody'")

    refused(settings, "FOREIGN_KEY_FAILED")


def test_corrupted_snapshot_blocks_the_backup(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    take = service.snapshot_database

    def corrupt(database, target):
        version = take(database, target)
        data = target.read_bytes()
        target.write_bytes(data[:4096] + b"\xff" * (len(data) - 4096))
        return version

    monkeypatch.setattr(service, "snapshot_database", corrupt)

    refused(settings, "INTEGRITY_FAILED")


@pytest.mark.parametrize("stage", ["snapshot_database", "copy_documents", "write_archive"])
def test_failure_at_any_stage_leaves_nothing_behind(tmp_path, monkeypatch, stage):
    settings = make_settings(tmp_path)

    def fail(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(service, stage, fail)

    refused(settings, "FILE_ERROR")


def test_failing_encryptor_leaves_no_partial_file(tmp_path):
    def broken(source, target):
        target.write_bytes(source.read_bytes()[:100])
        raise RuntimeError("secret detail")

    refused(make_settings(tmp_path), "ENCRYPTION_FAILED", broken)


def test_missing_and_damaged_documents_are_counted_not_fatal(tmp_path):
    settings = make_settings(tmp_path)
    document = tmp_path / "docs_store" / DOCUMENT_SHA[:2] / f"{DOCUMENT_SHA}.bin"
    document.write_bytes(b"x" * 200)
    assert run(settings).documents.unreadable == 1

    document.unlink()

    assert run(settings, moment=NOW + timedelta(seconds=1)).documents.missing == 1


def test_second_copy_is_made_and_its_failure_reported(tmp_path):
    (tmp_path / "disk2").mkdir()
    settings = make_settings(tmp_path, backup_copy_dir=str(tmp_path / "disk2"))
    result = run(settings)
    assert result.copy_error is None
    assert (tmp_path / "disk2" / NAME).read_bytes() == (tmp_path / "backups" / NAME).read_bytes()

    (tmp_path / "not-a-folder").write_text("x")
    broken = settings.model_copy(update={"backup_copy_dir": str(tmp_path / "not-a-folder")})
    later = run(broken, moment=NOW + timedelta(seconds=1))

    assert later.copy_error
    assert (tmp_path / "backups" / later.name).is_file()


def test_retention_keeps_the_newest_and_ignores_other_files(tmp_path):
    settings = make_settings(tmp_path, backup_keep=2)
    folder = tmp_path / "backups"
    others = ["notes.txt", "finsight-20000101T000000Z.tar.age.bak", "old.tar.age"]
    for name in others:
        (folder / name).write_text("keep me")

    for second in range(4):
        run(settings, moment=NOW + timedelta(seconds=second))

    kept = [f"finsight-20260102T03040{n}Z.tar.age" for n in (7, 8)]
    assert files_in(folder) == sorted([*others, *kept])


def test_second_backup_at_the_same_time_is_refused_and_a_leftover_lock_is_not(tmp_path):
    settings = make_settings(tmp_path)
    lock = Path(settings.db_path + ".backup.lock")
    with backup_lock(lock):
        refused(settings, "BACKUP_IN_PROGRESS")

    lock.write_text("left by a crashed run")
    leftover = lock.parent / ".live.db.backup-staging-crashed"
    leftover.mkdir()
    (leftover / "master.key").write_text("plain")

    assert run(settings).name == NAME
    assert_no_staging(settings)


def test_same_name_is_never_overwritten(tmp_path):
    settings = make_settings(tmp_path)
    run(settings)

    with pytest.raises(BackupError) as caught:
        run(settings)

    assert caught.value.code == "BACKUP_EXISTS"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"db_driver": "sqlcipher"}, "SQLCIPHER_NOT_SUPPORTED"),
        ({"backup_dir": None}, "BACKUP_DIR_MISSING"),
        ({"master_key": "not-hex"}, "MASTER_KEY_INVALID"),
    ],
)
def test_bad_settings_are_refused(tmp_path, changes, code):
    settings = make_settings(tmp_path, **changes)

    with pytest.raises(BackupError) as caught:
        run(settings)

    assert caught.value.code == code


def test_backup_folder_holding_the_database_is_refused(tmp_path):
    settings = make_settings(tmp_path, backup_dir=str(tmp_path))

    with pytest.raises(BackupError) as caught:
        run(settings)

    assert caught.value.code == "BACKUP_DIR_UNSAFE"
