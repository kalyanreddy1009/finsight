"""Nightly backups inside the API process: the due rule, one worker thread and the status it reports.

Log lines and status carry only a BackupError's code and message, which hold no paths or keys.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from datetime import time as wall_time
from typing import Any

from app.backup.encryption import age_encryption
from app.backup.errors import BackupError
from app.backup.folder import CLOCK_TOLERANCE, BackupInfo, latest_backup
from app.backup.service import (
    BackupResult,
    Clock,
    RecordedRun,
    backup_dir_missing,
    create_backup,
    last_recorded_run,
)
from app.core.config import Settings

logger = logging.getLogger("finsight.backup")

FIRST_CHECK_SECONDS = 60.0
CHECK_INTERVAL_SECONDS = 600.0
STOP_WAIT_SECONDS = 30.0
RETRY_AFTER_FAILURE = timedelta(hours=1)
LATE_AFTER = timedelta(hours=48)

BackupRunner = Callable[[Settings, Clock], BackupResult]


@dataclass(frozen=True)
class RunError:
    code: str
    message: str
    at: datetime


def _scheduled_time(local_now: datetime, hour: int, tz: tzinfo | None, days_back: int) -> datetime:
    """backup_hour on a local date, in UTC, with the offset in force on that date (tz None: system)."""
    day = local_now.date() - timedelta(days=days_back)
    moment = datetime.combine(day, wall_time(hour), tzinfo=tz)
    return moment.astimezone(UTC)


def is_due(newest: datetime | None, now: datetime, hour: int, tz: tzinfo | None = None) -> bool:
    """True when `newest` is older than the latest local `hour`, is missing, or is in the future."""
    if newest is None or newest - now > CLOCK_TOLERANCE:
        return True
    local_now = now.astimezone(tz)
    latest = _scheduled_time(local_now, hour, tz, 0)
    if latest > now.astimezone(UTC):
        latest = _scheduled_time(local_now, hour, tz, 1)
    return newest.astimezone(UTC) < latest


def run_encrypted_backup(settings: Settings, clock: Clock) -> BackupResult:
    encryptor = age_encryption(settings.backup_recipient, None).encrypt
    return create_backup(settings, encryptor, clock)


class BackupScheduler:
    """At most one backup at a time, whether it was started by the night check or by hand."""

    def __init__(
        self,
        settings: Settings,
        clock: Clock,
        backup: BackupRunner = run_encrypted_backup,
        *,
        tz: tzinfo | None = None,
        first_check_seconds: float = FIRST_CHECK_SECONDS,
        interval_seconds: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._backup = backup
        self._tz = tz
        self._first_check = first_check_seconds
        self._interval = interval_seconds
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._running = False
        self._nightly: threading.Thread | None = None
        self._manual: threading.Thread | None = None
        self._result: BackupResult | None = None
        self._error: RunError | None = None
        self._failed_at: datetime | None = None
        self._check_setup()

    @property
    def enabled(self) -> bool:
        return bool(self._settings.backup_dir and self._settings.backup_recipient)

    def _check_setup(self) -> None:
        """Show a half or bad set-up straight away, not only when the first backup is due."""
        if not (self._settings.backup_dir or self._settings.backup_recipient):
            return
        try:
            if not self._settings.backup_dir:
                raise backup_dir_missing()
            age_encryption(self._settings.backup_recipient, None)
        except BackupError as exc:
            self._error = RunError(exc.code, exc.message, self._clock().astimezone(UTC))
            logger.error("Backups cannot run: %s: %s", exc.code, exc.message)

    def start(self) -> None:
        if not self.enabled or (self._nightly is not None and self._nightly.is_alive()):
            return
        self._stop.clear()
        self._nightly = threading.Thread(target=self._loop, name="finsight-backup", daemon=True)
        self._nightly.start()

    def stop(self, timeout: float = STOP_WAIT_SECONDS) -> None:
        """Stop checking, and give a running backup up to `timeout` seconds to finish."""
        self._stop.set()
        deadline = time.monotonic() + timeout
        for thread in (self._nightly, self._manual):
            if thread is None:
                continue
            thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                logger.warning("A backup was still running when the server stopped.")

    def _loop(self) -> None:
        delay = self._first_check
        while not self._stop.wait(delay):
            self.run_if_due()
            delay = self._interval

    def run_if_due(self) -> None:
        """One night check. Runs the backup on the calling thread; never raises."""
        try:
            now = self._clock()
            if not self.enabled or self._waiting_after_failure(now):
                return
            newest = latest_backup(self._settings, now)
            created = newest.created_at if newest else None
            if is_due(created, now, self._settings.backup_hour, self._tz) and self._claim():
                self._execute()
        except Exception as exc:  # the thread must outlive any failure
            self._record_failure(exc)

    def start_manual(self) -> dict[str, Any]:
        """Start a backup in the background; returns the status with running true."""
        if not self.enabled:
            raise BackupError("BACKUPS_OFF", "Backups are not set up.")
        if not self._claim():
            raise BackupError("BACKUP_IN_PROGRESS", "A backup is already running.")
        try:
            # Read before the thread starts, so a quick run cannot report running false.
            status = self.status()
            thread = threading.Thread(
                target=self._execute, kwargs={"manual": True}, name="finsight-backup-now", daemon=True
            )
            thread.start()
            self._manual = thread  # only a started thread may be joined by stop()
        except BaseException:
            self._release()
            raise
        return status

    def _claim(self) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True
            return True

    def _release(self) -> None:
        with self._lock:
            self._running = False

    def _execute(self, manual: bool = False) -> None:
        """Run the backup for a caller that holds the claim, and record the outcome."""
        try:
            self._record_success(self._backup(self._settings, self._clock))
        except Exception as exc:  # the thread must outlive any failure
            self._record_failure(exc, manual)
        finally:
            self._release()

    def _record_success(self, result: BackupResult) -> None:
        with self._lock:
            self._result = result
            self._error = None
            self._failed_at = None
        if result.copy_error is not None:
            logger.warning("The backup was saved, but the second copy failed.")
        if result.retention_errors:
            logger.warning("%d note(s) about old backups.", len(result.retention_errors))

    def _record_failure(self, exc: Exception, manual: bool = False) -> None:
        # Another process holding the lock is not a failure: the next check decides again. A run
        # asked for by hand is still reported, or it would look as if it had saved a backup.
        locked_out = isinstance(exc, BackupError) and exc.code == "BACKUP_IN_PROGRESS"
        if locked_out and not manual:
            logger.info("Another process is running a backup.")
            return
        if isinstance(exc, BackupError):
            code, message = exc.code, exc.message
            logger.error("Backup failed: %s: %s", code, message)
        else:
            code, message = "BACKUP_FAILED", "The backup failed unexpectedly."
            # Type only: the text or traceback of an unknown error could quote a path or a key.
            logger.error("Backup failed with %s", type(exc).__name__)
        now = self._clock()
        with self._lock:
            self._error = RunError(code, message, now.astimezone(UTC))
            if not locked_out:  # a run that never started must not delay the night check
                self._failed_at = now

    def _waiting_after_failure(self, now: datetime) -> bool:
        with self._lock:
            failed_at = self._failed_at
        # The lower bound keeps a clock that was set back from postponing the retry.
        return failed_at is not None and timedelta(0) <= now - failed_at < RETRY_AFTER_FAILURE

    def _read_folder(self, now: datetime) -> tuple[BackupInfo | None, RunError | None]:
        if not self._settings.backup_dir:
            return None, None
        try:
            return latest_backup(self._settings, now), None
        except BackupError as exc:
            return None, RunError(exc.code, exc.message, now.astimezone(UTC))

    def _last_run(self, result: BackupResult | None) -> RecordedRun | None:
        """The newer of this process's result and the audit log, which also sees the command line."""
        recorded = last_recorded_run(self._settings)
        if result is None or (recorded is not None and recorded.name != result.name):
            return recorded
        return RecordedRun(
            result.name,
            result.copy_error is not None,
            result.documents.missing,
            (*result.warnings, *result.retention_errors),
        )

    def _second_copy(self, run: RecordedRun | None) -> str:
        if not self._settings.backup_copy_dir:
            return "OFF"
        if run is None:
            return "UNKNOWN"
        return "FAILED" if run.second_copy_failed else "OK"

    def status(self) -> dict[str, Any]:
        """Reads the folder and the database, so async callers run it on a thread."""
        now = self._clock()
        with self._lock:
            running, result, error = self._running, self._result, self._error
        latest, read_error = self._read_folder(now)
        if error and latest and latest.created_at > error.at:
            error = None  # another process has backed up since
        # While off, the only possible error is a half set-up.
        if self.enabled:
            error = read_error or error
        late = now - latest.created_at > LATE_AFTER if latest else error is not None
        run = self._last_run(result)
        return {
            "enabled": self.enabled,
            "running": running,
            "last_backup": None
            if latest is None
            else {"created_at": latest.created_at.isoformat(), "size_bytes": latest.size_bytes},
            "is_late": self.enabled and late,
            "second_copy": self._second_copy(run),
            "missing_documents": None if run is None else run.missing_documents,
            "last_error": None
            if error is None
            else {"code": error.code, "message": error.message, "at": error.at.isoformat()},
            "warnings": [] if run is None else list(run.notes),
            "keep": self._settings.backup_keep,
        }
