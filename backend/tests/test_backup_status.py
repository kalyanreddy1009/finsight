"""What the status knows from the audit log, and a second folder on a broken disk."""

import errno
import os
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from app.backup import BackupError, create_backup, service
from app.backup.schedule import BackupScheduler
from app.database.session import connect
from tests.test_backup_helpers import NOW, add_entry, fake_encrypt, make_settings
from tests.test_backup_schedule import RECIPIENT


def setup(tmp_path: Path, **changes):
    (tmp_path / "copy").mkdir()
    values = {"backup_recipient": RECIPIENT, "backup_copy_dir": str(tmp_path / "copy"), **changes}
    return make_settings(tmp_path, **values)


def backup(settings, days: int = 0):
    return create_backup(settings, fake_encrypt, lambda: NOW + timedelta(days=days))


def status_of(settings, runner=None) -> dict:
    clock = lambda: NOW + timedelta(days=5)  # noqa: E731
    return BackupScheduler(settings, clock, *([runner] if runner else [])).status()


def rows(settings) -> list[tuple[str, str]]:
    with closing(connect(settings.db_path)) as conn:
        query = "SELECT target_object_type, target_object_id FROM audit_events ORDER BY rowid"
        return [tuple(row) for row in conn.execute(query)]


def break_disk(monkeypatch, broken: Path) -> None:
    """Every stat or resolve inside `broken` fails as on a dead disk."""

    def guard(original):
        def wrapper(self, *args, **kwargs):
            if os.path.abspath(self).startswith(str(broken)):
                raise OSError(errno.EIO, "Input/output error", str(self))
            return original(self, *args, **kwargs)

        return wrapper

    monkeypatch.setattr(Path, "stat", guard(Path.stat))
    monkeypatch.setattr(Path, "resolve", guard(Path.resolve))


def test_broken_second_disk_does_not_stop_or_prune(tmp_path, monkeypatch):
    settings = setup(tmp_path, backup_keep=1)
    first = backup(settings)
    with monkeypatch.context() as patch:
        break_disk(patch, tmp_path / "copy")
        second = backup(settings, days=1)

    assert (tmp_path / "backups" / second.name).is_file()
    assert second.copy_error
    assert (tmp_path / "copy" / first.name).is_file()


def test_broken_primary_folder_is_reported_as_not_found(tmp_path, monkeypatch):
    settings = setup(tmp_path)
    break_disk(monkeypatch, tmp_path / "backups")

    with pytest.raises(BackupError) as caught:
        backup(settings)

    assert caught.value.code == "BACKUP_DIR_NOT_FOUND"


def test_status_after_a_restart_reads_the_last_run_and_its_notes(tmp_path):
    settings = setup(tmp_path, backup_copy_dir=str(tmp_path / "gone"), backup_keep=1)
    backup(settings)
    with closing(connect(settings.db_path)) as conn:
        add_entry(conn, "entry-2")
    later = backup(settings, days=-1)  # dated before the first, so a note about the clock
    notes = list(later.warnings + later.retention_errors)

    status = status_of(settings)

    assert notes
    assert status["warnings"] == notes
    assert status["second_copy"] == "FAILED" and status["missing_documents"] == 0
    assert ("backup_notes", later.name) in rows(settings)


def test_no_notes_row_without_notes(tmp_path):
    settings = setup(tmp_path)
    result = backup(settings)

    assert rows(settings) == [("backup", result.name)]
    assert status_of(settings)["second_copy"] == "OK"


def test_a_later_command_line_backup_replaces_the_result_in_memory(tmp_path):
    settings = setup(tmp_path)
    scheduler = BackupScheduler(settings, lambda: NOW, lambda s, c: create_backup(s, fake_encrypt, c))
    scheduler.run_if_due()
    assert scheduler.status()["second_copy"] == "OK"

    (tmp_path / "copy").rename(tmp_path / "unplugged")
    backup(settings, days=1)

    assert scheduler.status()["second_copy"] == "FAILED"


def test_failing_to_store_notes_does_not_fail_the_backup(tmp_path, monkeypatch, caplog):
    settings = setup(tmp_path, backup_copy_dir=None)
    monkeypatch.setattr(service, "apply_retention", lambda *args: ("old backups kept",))
    with closing(connect(settings.db_path)) as conn:
        conn.execute(
            "CREATE TRIGGER no_notes BEFORE INSERT ON audit_events "
            "WHEN NEW.target_object_type = 'backup_notes' BEGIN SELECT RAISE(ABORT, 'no'); END"
        )

    result = backup(settings)

    assert result.retention_errors == ("old backups kept",)
    assert any("could not be recorded" in warning for warning in result.warnings)
    assert "could not be recorded" in caplog.text


def test_notes_rows_are_not_taken_for_backups(tmp_path, monkeypatch):
    settings = setup(tmp_path, backup_keep=1)
    with monkeypatch.context() as patch:
        patch.setattr(service, "apply_retention", lambda *args: ("a note",))
        first = backup(settings)

    second = backup(settings, days=1)

    assert second.retention_errors == ()
    assert not (tmp_path / "backups" / first.name).exists()


def test_unreadable_database_gives_unknown(tmp_path, monkeypatch):
    settings = setup(tmp_path)
    backup(settings)

    def refuse(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(service, "connect", refuse)
    status = status_of(settings)

    assert status["second_copy"] == "UNKNOWN" and status["missing_documents"] is None
    assert status["warnings"] == []


def test_worse_backup_note_says_how_to_clear_it(tmp_path):
    settings = setup(tmp_path, backup_copy_dir=None)
    with closing(connect(settings.db_path)) as conn:
        add_entry(conn, "entry-2")
    backup(settings)
    weaker = settings.model_copy(update={"master_key": None})

    notes = backup(weaker, days=1).retention_errors

    assert any(
        note.endswith("Once you have checked, move the older backups to another folder.") for note in notes
    )
