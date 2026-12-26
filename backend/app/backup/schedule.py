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
from pathlib import Path
from typing import Any

from app.backup.encryption import age_encryption
from app.backup.errors import BackupError, os_reason
from app.backup.folder import NAME_RE, BackupInfo
from app.backup.service import BackupResult, Clock, create_backup
from app.core.config import Settings

logger = logging.getLogger("finsight.backup")

FIRST_CHECK_SECONDS = 60.0
CHECK_INTERVAL_SECONDS = 600.0
STOP_WAIT_SECONDS = 30.0
RETRY_AFTER_FAILURE = timedelta(hours=1)
LATE_AFTER = timedelta(hours=48)
# A file dated further ahead than this was made while the clock was wrong, so it does not count.
FUTURE_TOLERANCE = timedelta(minutes=5)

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
    if newest is None or newest - now > FUTURE_TOLERANCE:
        return True
    local_now = now.astimezone(tz)
    latest = _scheduled_time(local_now, hour, tz, 0)
    if latest > now.astimezone(UTC):
        latest = _scheduled_time(local_now, hour, tz, 1)
    return newest.astimezone(UTC) < latest


def _backup_info(path: Path) -> BackupInfo | None:
    match = NAME_RE.fullmatch(path.name)
    if match is None or path.is_symlink() or not path.is_file():
        return None
    try:
        created = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except ValueError:  # digits that are not a real date
        return None
    return BackupInfo(path.name, created, path.stat().st_size)


def newest_backup(folder: Path, now: datetime) -> BackupInfo | None:
    """The newest backup that is not dated in the future. Raises BackupError if unreadable."""
    try:
        if not folder.is_dir():
            return None
        for path in sorted(folder.iterdir(), key=lambda item: item.name, reverse=True):
            info = _backup_info(path)
            if info is not None and info.created_at - now <= FUTURE_TOLERANCE:
                return info
    except OSError as exc:
        reason = os_reason(exc)
        raise BackupError("FOLDER_UNREADABLE", f"The backup folder cannot be read: {reason}") from exc
    return None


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
        self._check_recipient()

    @property
    def enabled(self) -> bool:
        return bool(self._settings.backup_dir and self._settings.backup_recipient)

    def _check_recipient(self) -> None:
        """Show a bad recipient straight away, not only when the first backup is due."""
        if not self.enabled:
            return
        try:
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
            newest = newest_backup(Path(self._settings.backup_dir), now)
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
            self._manual = threading.Thread(target=self._execute, name="finsight-backup-now", daemon=True)
            self._manual.start()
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

    def _execute(self) -> None:
        """Run the backup for a caller that holds the claim, and record the outcome."""
        try:
            self._record_success(self._backup(self._settings, self._clock))
        except Exception as exc:  # the thread must outlive any failure
            self._record_failure(exc)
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
            logger.warning("%d old backup cleanup problem(s).", len(result.retention_errors))

    def _record_failure(self, exc: Exception) -> None:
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
            return newest_backup(Path(self._settings.backup_dir), now), None
        except BackupError as exc:
            return None, RunError(exc.code, exc.message, now.astimezone(UTC))

    def _second_copy(self, result: BackupResult | None) -> str:
        if not self._settings.backup_copy_dir:
            return "OFF"
        if result is None:
            return "UNKNOWN"
        return "OK" if result.copy_error is None else "FAILED"

    def status(self) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            running, result, error = self._running, self._result, self._error
        latest, read_error = self._read_folder(now)
        error = (read_error or error) if self.enabled else None
        late = now - latest.created_at > LATE_AFTER if latest else error is not None
        return {
            "enabled": self.enabled,
            "running": running,
            "last_backup": None
            if latest is None
            else {"created_at": latest.created_at.isoformat(), "size_bytes": latest.size_bytes},
            "is_late": self.enabled and late,
            "second_copy": self._second_copy(result),
            "missing_documents": None if result is None else result.documents.missing,
            "last_error": None
            if error is None
            else {"code": error.code, "message": error.message, "at": error.at.isoformat()},
            "keep": self._settings.backup_keep,
        }
