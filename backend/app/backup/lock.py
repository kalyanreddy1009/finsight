"""One backup at a time, using an operating system file lock.

The lock belongs to the open file handle, not to the file's existence. The system releases it when
the process ends for any reason, so a crashed run can never leave a lock that blocks later backups.
No process ids or timeouts are needed. The empty lock file itself stays on disk.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.backup.errors import BackupError

if os.name == "nt":
    import msvcrt

    def _acquire(descriptor: int) -> None:
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _acquire(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def backup_lock(path: Path) -> Iterator[None]:
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            _acquire(descriptor)
        except OSError as exc:
            raise BackupError(
                "BACKUP_IN_PROGRESS", "Another backup is running. Try again when it has finished."
            ) from exc
        yield
    finally:
        os.close(descriptor)  # closing releases the lock
