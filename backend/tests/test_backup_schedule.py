"""The due rule and the scheduler, with a fake clock and a fake backup."""

import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path

import pytest
from pyrage import x25519

from app.backup.documents import DocumentCounts
from app.backup.errors import BackupError
from app.backup.folder import backup_name
from app.backup.schedule import BackupScheduler, is_due
from app.backup.service import BackupResult
from app.core.config import Settings
from tests.api_helpers import IST, FakeClock

RECIPIENT = str(x25519.Identity.generate().to_public())


class NewYork2026(tzinfo):
    """US Eastern rules for 2026, so the test needs no time zone database (Windows has none)."""

    def utcoffset(self, moment):
        return timedelta(hours=-5) + self.dst(moment)

    def dst(self, moment):
        wall = moment.replace(tzinfo=None)
        summer = datetime(2026, 3, 8, 3) <= wall < datetime(2026, 11, 1, 1)
        return timedelta(hours=1 if summer else 0)

    def fromutc(self, moment):
        utc = moment.replace(tzinfo=None)
        summer = datetime(2026, 3, 8, 7) <= utc < datetime(2026, 11, 1, 6)
        return moment + timedelta(hours=-4 if summer else -5)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=IST)


@pytest.mark.parametrize(
    ("newest", "now", "due"),
    [
        (None, "2026-03-10T10:00", True),
        ("2026-03-10T02:05", "2026-03-10T10:00", False),
        ("2026-03-08T02:05", "2026-03-10T10:00", True),
        ("2026-03-09T02:05", "2026-03-10T01:59", False),
        ("2026-03-09T02:05", "2026-03-10T02:00", True),
        ("2026-03-09T01:59", "2026-03-10T01:00", True),
        ("2026-03-10T02:00", "2026-03-10T02:01", False),
        ("2027-01-01T00:00", "2026-03-10T10:00", True),
        ("2026-03-10T10:02", "2026-03-10T10:00", False),
        ("2026-02-28T02:05", "2026-03-01T01:00", False),
        ("2026-02-28T01:00", "2026-03-01T01:00", True),
        ("2026-12-31T02:05", "2027-01-01T01:00", False),
        ("2026-12-31T02:05", "2027-01-01T02:00", True),
    ],
)
def test_due_rule(newest, now, due):
    assert is_due(at(newest) if newest else None, at(now), 2, IST) is due


@pytest.mark.parametrize(
    ("newest", "now", "due"),
    [
        # Spring forward on 8 March: 02:00 does not exist, so the run is due at 03:00 (07:00 UTC).
        ("2026-03-07T07:05", "2026-03-08T06:59", False),
        ("2026-03-07T07:05", "2026-03-08T07:00", True),
        # The day after, 02:00 is 06:00 UTC.
        ("2026-03-08T07:05", "2026-03-09T06:00", True),
        # Autumn: 02:00 on 1 November is 07:00 UTC, an hour later than the day before.
        ("2026-10-31T06:05", "2026-11-01T06:59", False),
        ("2026-10-31T06:05", "2026-11-01T07:00", True),
    ],
)
def test_due_rule_across_daylight_saving(newest, now, due):
    zone = NewYork2026()
    newest_utc = datetime.fromisoformat(newest).replace(tzinfo=UTC)
    now_utc = datetime.fromisoformat(now).replace(tzinfo=UTC)

    assert is_due(newest_utc, now_utc.astimezone(zone), 2, zone) is due


def result(copy_error: str | None = None) -> BackupResult:
    return BackupResult("n", 3, "d", 1, DocumentCounts(1, 3, 2, 0, True), False, copy_error)


class FakeBackup:
    """Writes a named file like the real one; can fail or wait."""

    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def __call__(self, settings, clock) -> BackupResult:
        self.calls += 1
        self.started.set()
        assert self.release.wait(5)
        if self.error:
            raise self.error
        folder = Path(settings.backup_dir)
        folder.mkdir(exist_ok=True)
        (folder / backup_name(clock())).write_bytes(b"abc")
        return result()


def settings_for(tmp_path: Path, **changes) -> Settings:
    values = {"backup_dir": str(tmp_path / "backups"), "backup_recipient": RECIPIENT, **changes}
    return Settings(**values)


def make(tmp_path: Path, **changes):
    clock, backup = FakeClock(), FakeBackup()
    scheduler = BackupScheduler(settings_for(tmp_path, **changes), clock, backup, tz=IST)
    return scheduler, clock, backup


def test_missed_night_is_caught_up_once(tmp_path):
    scheduler, clock, backup = make(tmp_path)
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / backup_name(clock.now - timedelta(days=3))).write_bytes(b"old")

    scheduler.run_if_due()
    clock.advance(minutes=10)
    scheduler.run_if_due()

    assert backup.calls == 1


def test_thread_catches_up_after_start_and_stops_promptly(tmp_path):
    backup = FakeBackup()
    scheduler = BackupScheduler(settings_for(tmp_path), FakeClock(), backup, tz=IST, first_check_seconds=0.01)

    scheduler.start()
    assert backup.started.wait(2)
    scheduler.stop(timeout=2)

    assert backup.calls == 1
    assert not scheduler._nightly.is_alive()


def test_stop_waits_only_a_bounded_time_for_a_running_backup(tmp_path):
    scheduler, _, backup = make(tmp_path)
    backup.release.clear()
    scheduler.start_manual()
    assert backup.started.wait(2)

    scheduler.stop(timeout=0.05)
    assert scheduler.status()["running"] is True

    backup.release.set()
    scheduler.stop(timeout=2)
    assert scheduler.status()["running"] is False


def test_failure_is_retried_only_after_an_hour_and_success_clears_it(tmp_path):
    scheduler, clock, backup = make(tmp_path)
    backup.error = BackupError("FILE_ERROR", "A file operation failed: disk full")
    scheduler.run_if_due()
    clock.advance(minutes=59)
    scheduler.run_if_due()
    status = scheduler.status()

    assert backup.calls == 1
    assert status["last_error"]["code"] == "FILE_ERROR" and status["is_late"] is True

    backup.error = None
    clock.advance(minutes=1)
    scheduler.run_if_due()
    status = scheduler.status()

    assert backup.calls == 2
    assert status["last_error"] is None and status["is_late"] is False


def test_unexpected_error_is_recorded_without_its_text(tmp_path, caplog):
    scheduler, _, backup = make(tmp_path)
    backup.error = RuntimeError(f"secret at {tmp_path}")

    scheduler.run_if_due()

    assert scheduler.status()["last_error"]["code"] == "BACKUP_FAILED"
    assert str(tmp_path) not in caplog.text and "secret at" not in caplog.text


def test_future_dated_file_does_not_block_or_repeat_backups(tmp_path):
    scheduler, clock, backup = make(tmp_path)
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / backup_name(clock.now + timedelta(days=400))).write_bytes(b"future")

    scheduler.run_if_due()
    clock.advance(minutes=10)
    scheduler.run_if_due()

    assert backup.calls == 1


def test_late_after_48_hours(tmp_path):
    scheduler, clock, _ = make(tmp_path)
    scheduler.run_if_due()
    clock.advance(hours=48)
    assert scheduler.status()["is_late"] is False

    clock.advance(seconds=1)
    assert scheduler.status()["is_late"] is True


@pytest.mark.parametrize(("error", "expected"), [(None, "OK"), ("disk full", "FAILED")])
def test_second_copy_outcome(tmp_path, error, expected):
    scheduler = BackupScheduler(
        settings_for(tmp_path, backup_copy_dir=str(tmp_path / "copy")),
        FakeClock(),
        lambda settings, clock: result(error),
        tz=IST,
    )
    assert scheduler.status()["second_copy"] == "UNKNOWN"

    scheduler.run_if_due()

    assert scheduler.status()["second_copy"] == expected
    assert scheduler.status()["missing_documents"] == 2


def test_off_state_does_nothing(tmp_path, caplog):
    scheduler, _, backup = make(tmp_path, backup_dir=None, backup_recipient=None)

    scheduler.start()
    scheduler.run_if_due()
    status = scheduler.status()

    assert scheduler._nightly is None and backup.calls == 0
    assert status["enabled"] is False and status["is_late"] is False
    assert status["last_error"] is None and caplog.records == []


@pytest.mark.parametrize(
    ("missing", "code", "setting"),
    [
        ("backup_dir", "BACKUP_DIR_MISSING", "FINSIGHT_BACKUP_DIR"),
        ("backup_recipient", "RECIPIENT_MISSING", "FINSIGHT_BACKUP_RECIPIENT"),
    ],
)
def test_half_set_up_is_off_but_says_what_is_missing(tmp_path, caplog, missing, code, setting):
    scheduler, _, backup = make(tmp_path, **{missing: None})

    scheduler.start()
    scheduler.run_if_due()
    scheduler.status()
    status = scheduler.status()

    assert scheduler._nightly is None and backup.calls == 0
    assert status["enabled"] is False and status["is_late"] is False
    assert status["last_error"]["code"] == code and setting in status["last_error"]["message"]
    assert [record.levelname for record in caplog.records] == ["ERROR"]


def test_lock_held_by_another_process_is_not_a_failure(tmp_path):
    scheduler, clock, backup = make(tmp_path)
    backup.error = BackupError("BACKUP_IN_PROGRESS", "Another backup is running.")

    scheduler.run_if_due()
    assert scheduler.status()["last_error"] is None

    backup.error = None
    clock.advance(minutes=10)
    scheduler.run_if_due()
    assert backup.calls == 2


def locked_out() -> BackupError:
    return BackupError("BACKUP_IN_PROGRESS", "Another backup is running.")


def run_manually(scheduler: BackupScheduler) -> None:
    scheduler.start_manual()
    scheduler.stop(timeout=2)


def test_manual_run_that_never_ran_is_an_error_but_does_not_delay_the_night_check(tmp_path):
    scheduler, _, backup = make(tmp_path)
    backup.error = locked_out()

    run_manually(scheduler)
    error = scheduler.status()["last_error"]
    backup.error = None
    scheduler.run_if_due()

    assert error is not None and error["code"] == "BACKUP_IN_PROGRESS"
    assert error["message"] == "Another backup is running."
    assert backup.calls == 2


@pytest.mark.parametrize(("minutes", "shown"), [(-60, True), (1, False)])
def test_error_is_left_out_once_a_newer_backup_exists(tmp_path, minutes, shown):
    scheduler, clock, backup = make(tmp_path)
    backup.error = BackupError("FILE_ERROR", "A file operation failed: disk full")
    run_manually(scheduler)
    folder = tmp_path / "backups"
    folder.mkdir()

    (folder / backup_name(clock.now + timedelta(minutes=minutes))).write_bytes(b"from the command line")
    clock.advance(minutes=2)

    assert (scheduler.status()["last_error"] is not None) is shown


def test_folder_read_error_is_shown_instead_of_an_older_run_error(tmp_path, monkeypatch):
    scheduler, _, backup = make(tmp_path)
    backup.error = locked_out()
    run_manually(scheduler)
    (tmp_path / "backups").mkdir()

    def refuse(self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "iterdir", refuse)

    assert scheduler.status()["last_error"]["code"] == "FOLDER_UNREADABLE"


def test_night_check_does_nothing_while_a_manual_run_holds_the_claim(tmp_path):
    scheduler, _, backup = make(tmp_path)
    backup.release.clear()
    scheduler.start_manual()
    assert backup.started.wait(2)

    scheduler.run_if_due()
    backup.release.set()
    scheduler.stop(timeout=2)

    assert backup.calls == 1


def test_clock_offset_does_not_change_the_answer():
    utc_now = at("2026-03-10T02:00").astimezone(UTC)

    assert is_due(at("2026-03-09T02:05"), utc_now, 2, IST) is True


@pytest.mark.parametrize("hour", [-1, 24])
def test_backup_hour_is_limited(hour):
    with pytest.raises(ValueError):
        Settings(backup_hour=hour)


def test_status_passes_on_warnings_and_kept_backup_notes():
    noted = replace(result(), warnings=("staging left",), retention_errors=("old backups kept",))
    settings = Settings(backup_dir="unused", backup_recipient=RECIPIENT)
    scheduler = BackupScheduler(settings, FakeClock(), lambda _settings, _clock: noted, tz=IST)
    assert scheduler.status()["warnings"] == []

    scheduler.run_if_due()

    assert scheduler.status()["warnings"] == ["staging left", "old backups kept"]
